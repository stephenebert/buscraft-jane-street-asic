#!/usr/bin/env python3
"""Fresh-output synthetic measurement decoder checks; no hardware or USB access.

make_export(profile) is a pure fixture helper for collector tests.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import zlib

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DECODER = HERE / "measurement_decode.py"
BANNER = b"SYNTHETIC NOT MEASURED\r\noperator log\xff\nARMED eeprom-measurement-v1\r\n"


class Bus:
    def __init__(self):
        self.samples = [3] * 200
    def level(self, sda, scl, count):
        self.samples.extend([sda | (scl << 1)] * count)
    def start(self, repeated=False):
        if repeated:
            self.level(1, 0, 50)
            self.level(1, 1, 50)
        self.level(0, 1, 50)
        self.level(0, 0, 25)
    def byte(self, value, ack):
        for bit in [(value >> n) & 1 for n in range(7, -1, -1)] + [ack]:
            self.level(bit, 0, 25)
            self.level(bit, 1, 50)
            self.level(bit, 0, 25)
    def stop(self):
        self.level(0, 0, 50)
        self.level(0, 1, 50)
        self.level(1, 1, 200)


def make_samples(profile):
    if profile == "host-probe":
        return [int(i >= 40 and ((i-40) // 10) % 2 == 0) for i in range(32000)]
    if profile != "recorder8":
        raise ValueError("Unknown synthetic profile")
    bus = Bus()
    bus.start()
    for value in (0xa0, 3, 0xca):
        bus.byte(value, 0)
    bus.stop()
    bus.start()
    for value in (0xa0, 3):
        bus.byte(value, 0)
    bus.start(True)
    bus.byte(0xa1, 0)
    bus.byte(0xca, 1)
    bus.stop()
    values = bus.samples + [3] * (160000 - len(bus.samples))
    for i in range(len(values)):
        reset = 100 <= i < 150000
        probe = reset and ((i-100) // 5) % 2 == 0
        trigger = i < 148000
        done = 25000 <= i < 150000
        request, ack = 300 <= i < 500, 303 <= i < 504
        values[i] |= (int(trigger) << 2) | (int(probe) << 3) | (int(done) << 4) | \
                     (int(request) << 5) | (int(ack) << 6) | (int(reset) << 7)
    return values


def make_export(profile="recorder8", samples=None, fields=None, prefix=BANNER):
    """Pure raw fixture builder; every header explicitly says synthetic."""
    values = make_samples(profile) if samples is None else samples
    wide = profile == "recorder8"
    bits, hz, base, trigger, divider = (8, 10000000, 0, 2, 6) if wide else (1, 20000000, 28, 20, 3)
    if wide:
        payload = bytes(values)
    else:
        words = [sum(values[i+k] << k for k in range(32)) for i in range(0, len(values), 32)]
        payload = struct.pack("<%dI" % len(words), *words)
    probe_bit = 3 if wide else 0
    rises = [i for i in range(1, len(values)) if ((values[i] >> probe_bit) & 1) and
             not ((values[i-1] >> probe_bit) & 1)]
    periods = [b-a for a,b in zip(rises,rises[1:])]
    count, total = len(periods), sum(periods)
    h = {"format": "eeprom-measurement-v1", "profile": profile, "status": "complete", "complete": True,
         "words": len(payload) // 4, "samples": len(values), "bytes": len(payload),
         "crc32": "%08x" % (zlib.crc32(payload) & 0xffffffff), "loss_flags": 0, "overflow": False,
         "sys_hz": 120000000, "pio_divider": divider, "instructions_per_sample": 2,
         "sample_hz": hz, "sample_bits": bits, "sample_base_gpio": base, "trigger_gpio": trigger,
         "packing": "u32le-lsb-first", "clock_measured": False, "trigger_edge_recorded": False,
         "input_sync_stages": 2, "nominal_duration_us": 16000 if wide else 1600,
         "cleanup_gpio_levels": values[-1] if wide else 0,
         "cleanup_gpio_oe": 0 if wide else ((1 << 11) - 1) | (1 << 20) | (1 << 21),
         "probe_ratio": {"period_count": count, "period_sum_samples": total,
                         "min_period_samples": min(periods, default=0), "max_period_samples": max(periods, default=0),
                         "nominal_hz_numerator": hz * count, "nominal_hz_denominator": total},
         "fixture_origin": "synthetic, not measured"}
    h.update(fields or {})
    return prefix + json.dumps(h, separators=(",", ":")).encode() + b"\r\n" + payload + b"\r\nEND eeprom-measurement-v1\r\n"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        parser.error("Fresh output directory required; nothing overwritten")
    output.mkdir(parents=True)
    sources = {str(p.relative_to(ROOT)): digest(p) for p in (DECODER, Path(__file__).resolve())}
    results = []

    def check(name, data, error=None, inspect=None):
        source, destination, log = [output / (name + suffix) for suffix in (".bin", ".json", ".log")]
        source.write_bytes(data)
        command = [sys.executable, str(DECODER), "--input", str(source), "--output", str(destination)]
        row = {"id": name, "origin": "synthetic, not measured", "expected_error": error,
               "command": command, "status": "fail"}
        try:
            with log.open("x") as stream:
                run = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT, timeout=30)
            row["returncode"] = run.returncode
            report = json.loads(destination.read_text())
            if run.returncode != (1 if error else 0) or report["status"] != ("rejected" if error else "accepted"):
                raise ValueError("Unexpected decoder status: %r" % report.get("error", report["status"]))
            if error and report["error"]["code"] != error:
                raise ValueError("Wrong rejection reason: %r" % report["error"])
            if inspect:
                inspect(report)
            row["status"] = "pass"
        except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
            row["failure"] = str(exc)
        row["artifact_sha256"] = {p.name: digest(p) for p in (source, destination, log) if p.exists()}
        results.append(row)

    def equal(actual, expected, label):
        if actual != expected:
            raise ValueError("%s: %r != %r" % (label, actual, expected))

    def inspect_recorder(report):
        d = report["decoded"]
        equal(d["i2c"]["valid"], True, "I2C parse")
        equal([[b["value"] for b in s["bytes"]] for s in d["i2c"]["segments"]],
              [[0xa0, 3, 0xca], [0xa0, 3], [0xa1, 0xca]], "wire bytes")
        equal([[b["ack_bit"] for b in s["bytes"]] for s in d["i2c"]["segments"]],
              [[0, 0, 0], [0, 0], [0, 1]], "ACK/NACK bits")
        equal(d["probe"]["mean_period_samples"], 10.0, "probe ratio")
        equal(d["signals"]["done"]["rising_samples"], [25000], "DONE edge")
        equal(d["signals"]["trigger"]["initial"], 1, "initial trigger")
        equal(d["signals"]["trigger"]["falling_samples"], [148000], "recorded trigger fall")
        equal(d["signals"]["reset_n"]["rising_samples"], [100], "reset release")
        equal(d["signals"]["reset_n"]["falling_samples"], [150000], "reset assertion")
        equal([r["latency_samples"] for r in d["timings"]["request_ack"]], [3, 4], "request/ACK latency")
        equal(d["timings"]["trigger_to_done_ns"], None, "uncaptured trigger onset")

    recorder, probe = make_export(), make_export("host-probe")
    check("recorder8", recorder, inspect=inspect_recorder)
    check("host_probe", probe, inspect=lambda r: equal(r["decoded"]["probe"]["mean_period_samples"], 20.0, "host probe ratio"))
    body = recorder.index(b"\r\n", len(BANNER)) + 2
    bad_crc = bytearray(recorder)
    bad_crc[body + 7] ^= 1
    check("bad_crc", bytes(bad_crc), "crc_mismatch")
    check("truncated", recorder[:body + 159999], "truncated_payload")
    check("excess", recorder + b"x", "trailer_mismatch")
    check("duplicate_header", recorder + b'{"format":"eeprom-measurement-v1"}\n', "duplicate_header")
    check("loss", make_export(fields={"loss_flags": 1, "overflow": True}), "capture_loss")
    check("clock_mismatch", make_export(fields={"sys_hz": 125000000}), "profile_mismatch")
    check("incomplete", make_export(fields={"status": "capture_timeout", "complete": False}), "incomplete_capture")
    check("prescan_limit", make_export(prefix=b"x" * 65537), "prescan_limit")
    wrong_ratio = {"period_count": 0, "period_sum_samples": 0, "min_period_samples": 0,
                   "max_period_samples": 0, "nominal_hz_numerator": 0, "nominal_hz_denominator": 0}
    check("wrong_probe_summary", make_export(fields={"probe_ratio": wrong_ratio}), "probe_ratio_mismatch")
    anomalous = make_samples("recorder8")
    anomalous[1000] ^= 3
    check("i2c_anomaly_retained", make_export(samples=anomalous),
          inspect=lambda r: equal(r["decoded"]["i2c"]["valid"], False, "I2C anomaly retained separately"))
    unchanged = all(digest(ROOT / path) == value for path, value in sources.items())
    passed = unchanged and all(row["status"] == "pass" for row in results)
    report = {"schema": "eeprom-measurement-synthetic-tests-v1", "status": "pass" if passed else "fail",
              "source_sha256": sources, "sources_unchanged": unchanged, "cases": results,
              "scope": "Synthetic frames only; no physical clock, PIO, DMA, USB or board acceptance."}
    with (output / "report.json").open("x") as stream:
        json.dump(report, stream, indent=2, sort_keys=True)
        stream.write("\n")
    print("%s: %d synthetic cases; %s" % (report["status"], len(results), output / "report.json"))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
