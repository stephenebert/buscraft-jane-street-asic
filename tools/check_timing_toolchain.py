#!/usr/bin/env python3
"""Run declared firmware-revision and peer-contract benchmarks on the toolchain."""

import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.check_program_timing import analyze, digest, replay, source_hashes, validate_bundle, write_json

EXPECTED = {
    "spi_original": False,
    "spi_reordered": True,
    "spi_original_hold5": True,
    "spi_reordered_hold5": False,
    "uart_original": False,
    "uart_narrow_fix": False,
    "uart_checked_revision": True,
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "results/timing_toolchain.json")
    args = parser.parse_args()
    write_json(args.output, {"status": "incomplete"})
    before, started = source_hashes(), time.monotonic()
    report = dict(status="incomplete", benchmarks={}, source_sha256=before,
                  limitations=["Only declared timing-grid values and ideal common-phase uncertainty",
                               "No jitter, variable synchronizer delay, analog or physical timing claims",
                               "Manual candidate programs; no automatic repair or global optimality claim",
                               "Selected independent RTL replays verify evidence, not every modeled execution",
                               "Comparison is to direct enumeration of the same phase cells, not every possible optimized RTL verification method"])
    passed = True
    for name, expected in EXPECTED.items():
        path = ROOT / "examples/timing" / (name + ".json")
        contract = json.loads(path.read_text())
        begin = time.monotonic()
        summary, bundle = analyze(contract)
        validate_bundle(bundle)
        analysis_seconds = time.monotonic() - begin
        directory = ROOT / "build/timing-toolchain" / name
        write_json(directory / "bundle.json", bundle)
        print(f"{name}: {summary['passing_rows']}/{summary['total_rows']} timing rows pass; replaying {len(bundle['cases'])} cases.", flush=True)
        begin = time.monotonic()
        actual = replay(bundle, directory / "replay")
        replay_seconds = time.monotonic() - begin
        okay = summary["contract_satisfied"] == expected and actual["passed"]
        passed &= okay
        record = dict(passed=okay, expected_contract_satisfied=expected, analysis=summary,
                      contract=contract, contract_sha256=digest(contract),
                      contract_file_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                      replay=actual, analysis_seconds=round(analysis_seconds, 3),
                      replay_seconds=round(replay_seconds, 3), bundle_sha256=digest(bundle))
        report["benchmarks"][name] = record
        write_json(directory / "report.json", record)
        write_json(args.output, report)
        if not actual["passed"]:
            break
    report["sources_unchanged"] = source_hashes() == before
    passed &= report["sources_unchanged"] and set(report["benchmarks"]) == set(EXPECTED)
    report["status"] = "passed" if passed else "failed"
    report["elapsed_seconds"] = round(time.monotonic() - started, 3)
    report["analyzed_cases"] = sum(row["analysis"]["analyzed_cases"] for row in report["benchmarks"].values())
    report["rtl_replays"] = sum(row["replay"]["cases"] for row in report["benchmarks"].values())
    write_json(args.output, report)
    print(json.dumps({key: report[key] for key in ("status", "analyzed_cases", "rtl_replays", "elapsed_seconds")}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
