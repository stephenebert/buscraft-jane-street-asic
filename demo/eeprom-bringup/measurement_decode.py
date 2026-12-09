#!/usr/bin/env python3
"""Offline framing validation and descriptive analysis of measurement-v1 exports.

Acceptance means a complete, internally consistent acquisition file. It never
means board acceptance, absolute clock calibration, or valid I2C electrical timing.
"""
from __future__ import annotations
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import struct
import zlib

PRESCAN_LIMIT = 65536
HEADER_LIMIT = 8192
MAX_EXPORT = PRESCAN_LIMIT + HEADER_LIMIT + 160000 + 64
MARKER = re.compile(rb'\{\s*"format"\s*:\s*"eeprom-measurement-v1"')
PROFILES = {
    "recorder8": {"words": 40000, "samples": 160000, "bytes": 160000,
                  "sample_bits": 8, "sample_base_gpio": 0, "trigger_gpio": 2,
                  "pio_divider": 6, "sample_hz": 10000000, "nominal_duration_us": 16000},
    "host-probe": {"words": 1000, "samples": 32000, "bytes": 4000,
                   "sample_bits": 1, "sample_base_gpio": 28, "trigger_gpio": 20,
                   "pio_divider": 3, "sample_hz": 20000000, "nominal_duration_us": 1600},
}
CHANNELS = {"sda": 0, "scl": 1, "trigger": 2, "probe": 3,
            "done": 4, "request": 5, "ack": 6, "reset_n": 7}


class MeasurementError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def require(condition, code, message):
    if not condition:
        raise MeasurementError(code, message)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate_json_key", "Duplicate key: " + key)
        result[key] = value
    return result


def invalid_constant(value):
    raise MeasurementError("invalid_json", "Non-JSON number: " + value)


def parse_export(raw, report):
    match = MARKER.search(raw[:PRESCAN_LIMIT + HEADER_LIMIT])
    start = match.start() if match else min(len(raw), PRESCAN_LIMIT)
    prefix = raw[:min(start, PRESCAN_LIMIT)]
    report["operator_log"] = {"bytes": len(prefix), "base64": base64.b64encode(prefix).decode(),
                              "text_utf8_replacement": prefix.decode("utf-8", errors="replace")}
    require(match is not None, "missing_header", "No measurement header within capped prescan")
    require(start <= PRESCAN_LIMIT, "prescan_limit", "Preamble exceeds 65536 bytes")
    end = raw.find(b"\n", start, start + HEADER_LIMIT + 1)
    require(end >= 0, "header_length", "Missing header newline or header exceeds 8192 bytes")
    try:
        h = json.loads(raw[start:end].decode("utf-8"), object_pairs_hook=unique_object,
                       parse_constant=invalid_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise MeasurementError("invalid_json", str(exc)) from exc
    report["header"] = h
    require(type(h) is dict and type(h.get("profile")) is str and h["profile"] in PROFILES,
            "profile_mismatch", "Unknown measurement profile")
    expected = dict(PROFILES[h["profile"]], sys_hz=120000000, instructions_per_sample=2, input_sync_stages=2)
    for key, value in expected.items():
        require(type(h.get(key)) is int and h[key] == value, "profile_mismatch", "%s must equal %s" % (key, value))
    for key in ("complete", "overflow", "clock_measured", "trigger_edge_recorded"):
        require(type(h.get(key)) is bool, "field_type", key + " must be boolean")
    require(h.get("packing") == "u32le-lsb-first", "profile_mismatch", "Unknown sample packing")
    require(h.get("status") == "complete" and h["complete"], "incomplete_capture", "Capture did not complete")
    require(type(h.get("loss_flags")) is int and h["loss_flags"] == 0 and not h["overflow"],
            "capture_loss", "Capture has loss or overflow")
    require(not h["clock_measured"] and not h["trigger_edge_recorded"], "profile_mismatch",
            "This firmware cannot certify a measured clock or record the pretrigger edge")
    for key in ("cleanup_gpio_levels", "cleanup_gpio_oe"):
        require(type(h.get(key)) is int and 0 <= h[key] <= 0xffffffff, "field_type", key + " must be uint32")
    require(type(h.get("crc32")) is str and re.fullmatch(r"[0-9a-fA-F]{8}", h["crc32"]),
            "crc_format", "CRC32 must be eight hexadecimal digits")
    ratio = h.get("probe_ratio")
    ratio_keys = {"period_count", "period_sum_samples", "min_period_samples", "max_period_samples",
                  "nominal_hz_numerator", "nominal_hz_denominator"}
    require(type(ratio) is dict and set(ratio) == ratio_keys and
            all(type(v) is int and v >= 0 for v in ratio.values()), "field_type", "Invalid integer probe ratio")
    body, size = end + 1, h["bytes"]
    require(len(raw) >= body + size, "truncated_payload", "Payload shorter than declared byte count")
    payload, trailer = raw[body:body + size], raw[body + size:]
    require(not MARKER.search(trailer), "duplicate_header", "More than one measurement export")
    require(trailer in (b"\nEND eeprom-measurement-v1\n", b"\r\nEND eeprom-measurement-v1\r\n"),
            "trailer_mismatch", "Missing END marker or excess bytes")
    crc = "%08x" % (zlib.crc32(payload) & 0xffffffff)
    report["payload"] = {"bytes": len(payload), "crc32": crc, "sha256": hashlib.sha256(payload).hexdigest()}
    require(crc == h["crc32"].lower(), "crc_mismatch", "Payload CRC differs from header")
    return h, payload


def _load(path, report):
    path = Path(path)
    size = path.stat().st_size
    report["input_path"], report["input_bytes"] = str(path.resolve()), size
    require(size <= MAX_EXPORT, "export_too_large", "Export exceeds bounded input size")
    with path.open("rb") as stream:
        raw = stream.read(MAX_EXPORT + 1)
    require(len(raw) == size, "input_changed", "Input changed size while reading")
    report["input_sha256"] = hashlib.sha256(raw).hexdigest()
    return parse_export(raw, report)


def read_capture(path):
    """Return validated (header, payload), or raise MeasurementError/OSError.

    recorder8: every payload byte is one chronological channel sample.
    host-probe: little-endian words, chronological one-bit samples at LSB first.
    No I2C or physical acceptance decision is made by this function.
    """
    return _load(path, {})


def unpack_samples(header, payload):
    if header["sample_bits"] == 8:
        return payload
    return bytes((word >> bit) & 1 for (word,) in struct.iter_unpack("<I", payload) for bit in range(32))


def decode_i2c(samples, period_ns):
    events, segments, errors = [], [], []
    active, bits, transaction = None, [], 0

    def event(kind, index, **fields):
        value = {"kind": kind, "sample": index, "nominal_time_ns": index * period_ns}
        value.update(fields)
        events.append(value)
        return value

    def finish(kind, index):
        nonlocal active, bits
        if bits:
            expected = 0 if kind == "STOP" else 1
            if len(bits) == 1 and bits[0][0] == expected:
                active["boundary_setup_sample"] = bits[0][1]
            else:
                errors.append({"code": "partial_byte", "sample": index, "bits": bits})
        active.update(termination=kind, end_sample=index, end_nominal_time_ns=index * period_ns)
        if not active["bytes"]:
            errors.append({"code": "empty_segment", "sample": index})
        segments.append(active)
        active, bits = None, []

    previous = samples[0] & 3
    if previous != 3:
        errors.append({"code": "initial_bus_not_idle", "sample": 0, "pads": previous})
    for index in range(1, len(samples)):
        pads = samples[index] & 3
        if pads == previous:
            continue
        sda, scl, old_sda, old_scl = pads & 1, pads >> 1, previous & 1, previous >> 1
        if sda != old_sda and scl != old_scl:
            errors.append({"code": "ambiguous_edges", "sample": index})
        if scl and old_scl and sda != old_sda:
            if not sda:
                kind = "REPEATED_START" if active is not None else "START"
                if active is not None:
                    finish(kind, index)
                event(kind, index, transaction=transaction)
                active = {"transaction": transaction, "start_kind": kind, "start_sample": index,
                          "start_nominal_time_ns": index * period_ns, "bytes": []}
            elif active is not None:
                event("STOP", index, transaction=transaction)
                finish("STOP", index)
                transaction += 1
            else:
                errors.append({"code": "orphan_stop", "sample": index})
        elif scl and not old_scl:
            if active is None:
                errors.append({"code": "clock_without_start", "sample": index})
            else:
                bits.append((sda, index))
                if len(bits) == 9:
                    value = sum(bit << (7 - n) for n, (bit, _) in enumerate(bits[:8]))
                    address = not active["bytes"]
                    if address:
                        active.update(address_7bit=value >> 1, direction="read" if value & 1 else "write")
                    item = event("BYTE", bits[0][1], value=value, hex="%02x" % value,
                                 role="address" if address else "data", direction=active["direction"],
                                 transaction=transaction, data_samples=[i for _, i in bits[:8]],
                                 ack_bit=bits[8][0], ack=bits[8][0] == 0, ack_sample=bits[8][1],
                                 ack_nominal_time_ns=bits[8][1] * period_ns,
                                 ack_by="target" if address or active["direction"] == "write" else "controller")
                    active["bytes"].append(item)
                    bits = []
        previous = pads
    if active is not None:
        errors.append({"code": "unterminated_transaction", "sample": len(samples) - 1})
        active.update(termination="CAPTURE_END", end_sample=len(samples) - 1, partial_bits=bits)
        segments.append(active)
    if previous != 3:
        errors.append({"code": "final_bus_not_idle", "sample": len(samples) - 1, "pads": previous})
    return {"valid": not errors, "errors": errors, "transactions": transaction,
            "segments": segments, "events": events}


def probe_statistics(rises, sample_hz):
    periods = [b - a for a, b in zip(rises, rises[1:])]
    count, total = len(periods), sum(periods)
    result = {"periods_samples": periods, "period_count": count, "period_sum_samples": total,
              "min_period_samples": min(periods) if count else 0,
              "max_period_samples": max(periods) if count else 0,
              "mean_period_samples": total / count if count else None,
              "nominal_hz": sample_hz * count / total if total else None,
              "nominal_hz_numerator": sample_hz * count, "nominal_hz_denominator": total}
    # Descriptive grouping only; preserve every long period above, never hide it.
    threshold = 4 * (sample_hz // 1000000)
    windows, group = [], []
    for rise in rises:
        if group and rise - group[-1] > threshold:
            windows.append(group)
            group = []
        group.append(rise)
    if group:
        windows.append(group)
    result["active_window_gap_threshold_samples"] = threshold
    result["active_windows"] = [{"first_rise_sample": w[0], "last_rise_sample": w[-1],
                                 "rising_edge_count": len(w), "period_count": len(w) - 1,
                                 "period_sum_samples": w[-1] - w[0],
                                 "min_period_samples": min((b-a for a,b in zip(w,w[1:])), default=0),
                                 "max_period_samples": max((b-a for a,b in zip(w,w[1:])), default=0)} for w in windows]
    return result


def decode_samples(h, payload):
    samples = unpack_samples(h, payload)
    period = 1000000000 // h["sample_hz"]
    channels = CHANNELS if h["profile"] == "recorder8" else {"probe": 0}
    signals = {}
    for name, bit in channels.items():
        edges, rises, falls = [], [], []
        previous = (samples[0] >> bit) & 1
        for index in range(1, len(samples)):
            level = (samples[index] >> bit) & 1
            if level != previous:
                edges.append({"sample": index, "level": level, "nominal_time_ns": index * period})
                (rises if level else falls).append(index)
                previous = level
        signals[name] = {"bit": bit, "gpio": h["sample_base_gpio"] + bit,
                         "initial": (samples[0] >> bit) & 1, "edges": edges,
                         "rising_samples": rises, "falling_samples": falls}
    probe = probe_statistics(signals["probe"]["rising_samples"], h["sample_hz"])
    probe["firmware_ratio_matches"] = all(probe[k] == v for k, v in h["probe_ratio"].items())
    timings = {"trigger_edge_recorded": False, "trigger_to_sample_zero_ns": None,
               "trigger_to_done_ns": None,
               "reason": "PIO waits for trigger high before IN; the pretrigger transition is not recorded"}
    i2c = {"valid": True, "errors": [], "segments": [], "events": [], "transactions": 0}
    if h["profile"] == "recorder8":
        i2c = decode_i2c(samples, period)
        requests, acknowledgements = signals["request"]["edges"], signals["ack"]["edges"]
        pairs, used = [], set()
        for n, request in enumerate(requests):
            end = requests[n + 1]["sample"] if n + 1 < len(requests) else len(samples)
            match = next((a for a in acknowledgements if request["sample"] <= a["sample"] < end and
                          a["level"] == request["level"]), None)
            pairs.append({"request_sample": request["sample"], "level": request["level"],
                          "ack_sample": match["sample"] if match else None,
                          "latency_samples": match["sample"] - request["sample"] if match else None,
                          "latency_nominal_ns": (match["sample"] - request["sample"]) * period if match else None,
                          "same_sample": bool(match and match["sample"] == request["sample"])})
            if match:
                used.add(match["sample"])
        timings.update(request_ack=pairs, unmatched_ack=[a for a in acknowledgements if a["sample"] not in used],
                       sample_zero_to_done_ns=[s * period for s in signals["done"]["rising_samples"]],
                       reset_assert_samples=signals["reset_n"]["falling_samples"],
                       reset_release_samples=signals["reset_n"]["rising_samples"],
                       trigger_initial=signals["trigger"]["initial"],
                       recorded_trigger_edges=signals["trigger"]["edges"])
    return {"sample_count": len(samples), "sample_period_nominal_ns": period,
            "nominal_window_ns": len(samples) * period, "signals": signals, "i2c": i2c,
            "probe": probe, "timings": timings, "physical_acceptance": "not evaluated",
            "time_origin": "First recorded IN sample; no captured pretrigger epoch or absolute time calibration"}


def audit_file(path):
    report = {"schema": "eeprom-measurement-decode-v1", "status": "rejected",
              "physical_acquisition_verified": False,
              "decoder_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    try:
        h, payload = _load(path, report)
        report["decoded"] = decode_samples(h, payload)
        require(report["decoded"]["probe"]["firmware_ratio_matches"], "probe_ratio_mismatch",
                "Firmware probe summary disagrees with raw samples")
        report["status"] = "accepted"
    except MeasurementError as exc:
        report["error"] = {"code": exc.code, "message": str(exc)}
    except OSError as exc:
        report["error"] = {"code": "input_io", "message": str(exc)}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Output exists; choose a fresh report path")
    report = audit_file(args.input)
    with args.output.open("x") as stream:
        json.dump(report, stream, indent=2, sort_keys=True, allow_nan=False)
        stream.write("\n")
    print("%s: %s" % (report["status"], args.output))
    return 0 if report["status"] == "accepted" else 1


if __name__ == "__main__":
    raise SystemExit(main())
