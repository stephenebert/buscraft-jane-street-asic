#!/usr/bin/env python3
"""Four synthetic decoder test groups; save evidence to a fresh --output directory.

No USB, hardware acquisition, PIO execution or measured waveform is involved.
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
DECODER = HERE / "decode_capture.py"
N = 320000
BANNER = b"operator note: SYNTHETIC, NOT MEASURED\r\nboot\xff log\nARMED eeprom-capture-v1\r\n"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    with path.open("x") as stream:
        json.dump(value, stream, indent=2, sort_keys=True)
        stream.write("\n")


def require_equal(actual, expected, label):
    if actual != expected:
        raise ValueError("%s: expected %r, got %r" % (label, expected, actual))


class Bus:
    """Independent ideal 2-bit sample generator, with separated SDA/SCL edges."""
    def __init__(self):
        self.samples = [3] * 400

    def level(self, sda, scl, count):
        self.samples.extend([sda | (scl << 1)] * count)

    def start(self, repeated=False):
        if repeated:
            self.level(1, 0, 100)
            self.level(1, 1, 100)
        self.level(0, 1, 100)
        self.level(0, 0, 50)

    def byte(self, value, ack_bit):
        for bit in [(value >> shift) & 1 for shift in range(7, -1, -1)] + [ack_bit]:
            self.level(bit, 0, 50)
            self.level(bit, 1, 100)
            self.level(bit, 0, 50)

    def stop(self):
        self.level(0, 0, 100)
        self.level(0, 1, 100)
        self.level(1, 1, 400)

    def payload(self):
        if len(self.samples) >= N:
            raise ValueError("Synthetic waveform must leave an idle tail")
        samples = self.samples + [3] * (N - len(self.samples))
        words = [sum(samples[index + k] << (2 * k) for k in range(16))
                 for index in range(0, N, 16)]
        return struct.pack("<20000I", *words)


def header(payload):
    return {"format": "eeprom-capture-v1", "status": "complete", "complete": True,
            "words": 20000, "samples": N, "bytes": 80000,
            "crc32": "%08x" % (zlib.crc32(payload) & 0xffffffff),
            "loss_flags": 0, "overflow": False, "sys_hz": 120000000,
            "pio_divider": 3, "instructions_per_sample": 2, "sample_hz": 20000000,
            "sda_gpio": 0, "scl_gpio": 1, "trigger_gpio": 2,
            "packing": "u32le-lsb-first-sda-bit0", "clock_measured": False,
            "fixture_origin": "synthetic, not measured"}


def export(payload, fields=None, prefix=BANNER):
    h = header(payload)
    h.update(fields or {})
    line = json.dumps(h, separators=(",", ":")).encode()
    return prefix + line + b"\r\n" + payload + b"\r\nEND eeprom-capture-v1\r\n"


class Checks:
    def __init__(self, output):
        self.output = output
        self.results = []

    def check(self, name, group, data, expected_error=None, expected_bytes=None, expected_acks=None):
        source = self.output / (name + ".bin")
        destination = self.output / (name + ".json")
        log = self.output / (name + ".log")
        with source.open("xb") as stream:
            stream.write(data)
        command = [sys.executable, str(DECODER), "--input", str(source), "--output", str(destination)]
        result = {"id": name, "group": group, "origin": "synthetic, not measured",
                  "expected_error": expected_error, "expected_bytes": expected_bytes,
                  "expected_ack_bits": expected_acks, "command": command,
                  "status": "fail", "input_sha256": digest(source)}
        try:
            with log.open("x") as stream:
                run = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT,
                                     timeout=30, check=False)
            result["returncode"] = run.returncode
            report = json.loads(destination.read_text())
            if expected_error is None:
                require_equal(run.returncode, 0, "decoder exit code")
                require_equal(report["status"], "accepted", "decoder status")
                segments = report["decoded"]["segments"]
                require_equal([[b["value"] for b in s["bytes"]] for s in segments],
                              expected_bytes, "decoded bytes")
                require_equal([[b["ack_bit"] for b in s["bytes"]] for s in segments],
                              expected_acks, "decoded ACK/NACK bits")
                require_equal(report["decoded"]["sample_count"], N, "sample count")
                require_equal(report["operator_log"]["bytes"], len(BANNER), "preserved banner length")
                require_equal(report["physical_acquisition_verified"], False, "physical evidence flag")
            else:
                require_equal(run.returncode, 1, "decoder rejection exit code")
                require_equal(report["status"], "rejected", "decoder rejection status")
                require_equal(report["error"]["code"], expected_error, "saved rejection reason")
            result["status"] = "pass"
        except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
            result["failure"] = "%s: %s" % (type(exc).__name__, exc)
        result["log_sha256"] = digest(log) if log.exists() else None
        result["report_sha256"] = digest(destination) if destination.exists() else None
        self.results.append(result)

    def run(self):
        bus = Bus()
        bus.start()
        for value in [0xa0, 0x03, 0xca]:
            bus.byte(value, 0)
        bus.stop()
        bus.start()
        for value in [0xa0, 0x03]:
            bus.byte(value, 0)
        bus.start(repeated=True)
        bus.byte(0xa1, 0)
        bus.byte(0xca, 1)
        bus.stop()
        payload = bus.payload()
        valid = export(payload)
        self.check("write_random_read_ca", "1-known-write-random-read", valid,
                   expected_bytes=[[0xa0, 3, 0xca], [0xa0, 3], [0xa1, 0xca]],
                   expected_acks=[[0, 0, 0], [0, 0], [0, 1]])

        nack = Bus()
        nack.start()
        nack.byte(0xa0, 1)
        nack.stop()
        self.check("address_nack", "2-address-nack", export(nack.payload()),
                   expected_bytes=[[0xa0]], expected_acks=[[1]])

        body = valid.index(b"\r\n", len(BANNER)) + 2
        bad_crc = bytearray(valid)
        bad_crc[body + 5] ^= 1
        self.check("bad_crc", "3-integrity-rejections", bytes(bad_crc), "crc_mismatch")
        self.check("truncated", "3-integrity-rejections", valid[:body + 79999], "truncated_payload")
        self.check("excess", "3-integrity-rejections", valid + b"x", "trailer_mismatch")
        extra_header = json.dumps(header(payload), separators=(",", ":")).encode() + b"\n"
        self.check("duplicate_header", "3-integrity-rejections", valid + extra_header, "duplicate_header")

        self.check("rxstall_loss", "4-status-profile-rejections",
                   export(payload, {"loss_flags": 1, "overflow": True}), "capture_loss")
        self.check("clock_mismatch", "4-status-profile-rejections",
                   export(payload, {"sys_hz": 125000000}), "profile_mismatch")
        self.check("incomplete", "4-status-profile-rejections",
                   export(payload, {"status": "capture_timeout", "complete": False}), "incomplete_capture")
        self.check("count_mismatch", "4-status-profile-rejections",
                   export(payload, {"words": 19999}), "profile_mismatch")
        self.check("prescan_limit", "4-status-profile-rejections",
                   export(payload, prefix=b"x" * 65537), "prescan_limit")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="Fresh evidence directory")
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        parser.error("Output already exists; use a fresh directory. Nothing overwritten.")
    sources = {str(path.relative_to(ROOT)): digest(path) for path in (DECODER, Path(__file__).resolve())}
    output.mkdir(parents=True)
    save(output / "inputs.json", {"source_sha256": sources, "python": sys.version,
                                 "origin": "synthetic, not measured"})
    checks = Checks(output)
    checks.run()
    unchanged = all(digest(ROOT / path) == value for path, value in sources.items())
    passed = unchanged and len(checks.results) == 11 and all(r["status"] == "pass" for r in checks.results)
    report = {"schema": "eeprom-pico-synthetic-capture-checks-v1", "status": "pass" if passed else "fail",
              "scope": "Four synthetic groups only. No measured waveform, USB, PIO, DMA or board validation.",
              "groups": sorted(set(r["group"] for r in checks.results)), "cases": checks.results,
              "source_sha256": sources, "sources_unchanged": unchanged,
              "artifact_sha256": {p.name: digest(p) for p in sorted(output.iterdir()) if p.is_file()}}
    save(output / "report.json", report)
    print("%s: four synthetic groups, %d fixtures; %s" %
          ("PASS" if passed else "FAIL", len(checks.results), output / "report.json"))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
