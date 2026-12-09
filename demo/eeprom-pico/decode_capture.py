#!/usr/bin/env python3
"""Validate a saved recorder export and decode its sampled I2C edges offline.

This does not import the host/model or contact USB. Times are nominal sample
indices, not measured clocks. Rejections are saved as reports and exit nonzero.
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
WORDS = 20000
SAMPLES = WORDS * 16
PAYLOAD_BYTES = WORDS * 4
MAX_EXPORT_BYTES = PRESCAN_LIMIT + HEADER_LIMIT + PAYLOAD_BYTES + 64
HEADER_MARKER = re.compile(rb'\{\s*"format"\s*:\s*"eeprom-capture-v1"')


class CaptureError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def require(condition, code, message):
    if not condition:
        raise CaptureError(code, message)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate_json_key", "Duplicate JSON key: " + key)
        result[key] = value
    return result


def invalid_constant(value):
    raise CaptureError("invalid_json", "Non-JSON numeric constant: " + value)


def parse_export(raw, report):
    match = HEADER_MARKER.search(raw[:PRESCAN_LIMIT + HEADER_LIMIT])
    start = match.start() if match is not None else min(len(raw), PRESCAN_LIMIT)
    prefix = raw[:min(start, PRESCAN_LIMIT)]
    report["operator_log"] = {
        "bytes": len(prefix), "base64": base64.b64encode(prefix).decode("ascii"),
        "text_utf8_replacement": prefix.decode("utf-8", errors="replace"),
    }
    require(match is not None, "missing_header", "No recorder header within bounded prescan")
    require(start <= PRESCAN_LIMIT, "prescan_limit", "Operator preamble exceeds 65536 bytes")
    end = raw.find(b"\n", start, start + HEADER_LIMIT + 1)
    require(end >= 0, "header_length", "Missing newline or header exceeds 8192 bytes")
    try:
        header = json.loads(raw[start:end].decode("utf-8"), object_pairs_hook=unique_object,
                            parse_constant=invalid_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise CaptureError("invalid_json", str(exc)) from exc
    report["header"] = header
    require(type(header) is dict, "header_type", "Header must be a JSON object")
    required = {
        "format", "status", "complete", "words", "samples", "bytes", "crc32",
        "loss_flags", "overflow", "sys_hz", "pio_divider", "instructions_per_sample",
        "sample_hz", "sda_gpio", "scl_gpio", "trigger_gpio", "packing", "clock_measured",
    }
    require(required <= set(header), "missing_fields", "Missing fields: " +
            ", ".join(sorted(required - set(header))))
    for key in ("complete", "overflow", "clock_measured"):
        require(type(header[key]) is bool, "field_type", key + " must be boolean")
    expected = {
        "words": WORDS, "samples": SAMPLES, "bytes": PAYLOAD_BYTES,
        "sys_hz": 120000000, "pio_divider": 3, "instructions_per_sample": 2,
        "sample_hz": 20000000, "sda_gpio": 0, "scl_gpio": 1, "trigger_gpio": 2,
    }
    for key, value in expected.items():
        require(type(header[key]) is int, "field_type", key + " must be an integer")
        require(header[key] == value, "profile_mismatch", "%s must equal %s" % (key, value))
    require(header["format"] == "eeprom-capture-v1" and
            header["packing"] == "u32le-lsb-first-sda-bit0", "profile_mismatch", "Unknown format/packing")
    require(header["status"] == "complete" and header["complete"],
            "incomplete_capture", "Recorder did not report a complete capture")
    require(type(header["loss_flags"]) is int and header["loss_flags"] == 0 and
            not header["overflow"], "capture_loss", "Loss/overflow record cannot be accepted")
    require(not header["clock_measured"], "profile_mismatch",
            "This preparation recorder cannot certify measured clocks")
    require(type(header["crc32"]) is str and re.fullmatch(r"[0-9a-fA-F]{8}", header["crc32"]),
            "crc_format", "CRC32 must contain exactly eight hexadecimal digits")
    body = end + 1
    require(len(raw) >= body + PAYLOAD_BYTES, "truncated_payload", "Payload is shorter than declared")
    payload, trailing = raw[body:body + PAYLOAD_BYTES], raw[body + PAYLOAD_BYTES:]
    if HEADER_MARKER.search(trailing):
        raise CaptureError("duplicate_header", "More than one capture header in export")
    require(trailing in (b"\nEND eeprom-capture-v1\n", b"\r\nEND eeprom-capture-v1\r\n"),
            "trailer_mismatch", "Missing END marker or excess bytes after payload")
    actual_crc = "%08x" % (zlib.crc32(payload) & 0xffffffff)
    report["payload"] = {"bytes": len(payload), "crc32": actual_crc,
                         "sha256": hashlib.sha256(payload).hexdigest()}
    require(actual_crc == header["crc32"].lower(), "crc_mismatch", "Payload CRC32 differs from header")
    return payload


def decode_samples(payload):
    """Independent edge parser: no expected driver bytes, device state or model."""
    events, segments = [], []
    active, bits = None, []
    previous = None
    transaction = 0
    clock_edges = 0

    def event(kind, sample, **fields):
        item = {"kind": kind, "sample": sample, "nominal_time_ns": sample * 50}
        item.update(fields)
        events.append(item)
        return item

    def finish_segment(kind, sample):
        nonlocal active, bits
        # STOP and repeated START have a setup SCL rise after a complete ACK.
        # That rise is setup, not data: SDA subsequently changes with SCL high.
        if bits:
            expected_bit = 0 if kind == "STOP" else 1
            require(len(bits) == 1 and bits[0][0] == expected_bit,
                    "partial_byte", "Boundary interrupts an incomplete byte near sample %d" % sample)
            active["boundary_setup_sample"] = bits[0][1]
        active["termination"] = kind
        active["end_sample"] = sample
        active["end_nominal_time_ns"] = sample * 50
        require(active["bytes"], "empty_segment", "No address byte before boundary at sample %d" % sample)
        segments.append(active)
        active, bits = None, []

    for word_index, (word,) in enumerate(struct.iter_unpack("<I", payload)):
        for pair in range(16):
            sample = word_index * 16 + pair
            pads = (word >> (pair * 2)) & 3
            if previous is None:
                require(pads == 3, "initial_bus_not_idle", "Sample zero must show both lines released")
                previous = pads
                continue
            if pads == previous:
                continue
            sda, scl = pads & 1, (pads >> 1) & 1
            old_sda, old_scl = previous & 1, (previous >> 1) & 1
            require(not (sda != old_sda and scl != old_scl), "ambiguous_edges",
                    "Both lines changed within one sampling interval at sample %d" % sample)
            if old_scl and scl and sda != old_sda:
                if not sda:
                    kind = "REPEATED_START" if active is not None else "START"
                    if active is not None:
                        finish_segment(kind, sample)
                    event(kind, sample, transaction=transaction)
                    active = {"transaction": transaction, "start_kind": kind,
                              "start_sample": sample, "start_nominal_time_ns": sample * 50,
                              "bytes": []}
                else:
                    require(active is not None, "orphan_stop", "STOP without START at sample %d" % sample)
                    event("STOP", sample, transaction=transaction)
                    finish_segment("STOP", sample)
                    transaction += 1
            elif not old_scl and scl:
                clock_edges += 1
                require(active is not None, "clock_without_start",
                        "SCL rose outside a transaction at sample %d" % sample)
                bits.append((sda, sample))
                if len(bits) == 9:
                    value = 0
                    for bit, _ in bits[:8]:
                        value = (value << 1) | bit
                    address = not active["bytes"]
                    if address:
                        active["address_7bit"] = value >> 1
                        active["direction"] = "read" if value & 1 else "write"
                    item = event("BYTE", bits[0][1], value=value, hex="%02x" % value,
                                 ack_bit=bits[8][0], ack=bits[8][0] == 0,
                                 ack_sample=bits[8][1], ack_nominal_time_ns=bits[8][1] * 50,
                                 role="address" if address else "data",
                                 ack_by="target" if address or active["direction"] == "write" else "controller",
                                 transaction=transaction,
                                 data_samples=[index for _, index in bits[:8]])
                    active["bytes"].append(item)
                    bits = []
            previous = pads
    require(active is None, "unterminated_transaction", "Capture ends before STOP")
    require(previous == 3, "final_bus_not_idle", "Final sample must show idle bus")
    require(segments, "no_transactions", "No complete I2C transaction was captured")
    return {"sample_count": SAMPLES, "sample_period_nominal_ns": 50,
            "nominal_window_ns": SAMPLES * 50, "observed_sample_span_nominal_ns": (SAMPLES - 1) * 50,
            "time_origin": "First PIO sample, not the CPU receipt time or a measured trigger epoch",
            "physical_timing_validated": False, "transactions": transaction,
            "scl_rising_edges": clock_edges, "segments": segments, "events": events}


def audit_file(source):
    report = {"schema": "eeprom-pico-capture-decode-v1", "status": "rejected",
              "input_path": str(source.resolve()), "physical_acquisition_verified": False,
              "decoder_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    try:
        size = source.stat().st_size
        report["input_bytes"] = size
        require(size <= MAX_EXPORT_BYTES, "export_too_large", "Export exceeds bounded input size")
        with source.open("rb") as stream:
            raw = stream.read(MAX_EXPORT_BYTES + 1)
        require(len(raw) == size, "input_changed", "Input changed size while reading")
        report["input_sha256"] = hashlib.sha256(raw).hexdigest()
        payload = parse_export(raw, report)
        report["decoded"] = decode_samples(payload)
        report["status"] = "accepted"
    except CaptureError as exc:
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
