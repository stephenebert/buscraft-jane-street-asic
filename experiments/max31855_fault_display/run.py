#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the opt-in fault display on the unchanged acquisition stack."""
import argparse
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.max31855_linux import run as original
from experiments.max31855_fault_display.build import sha, save
from experiments.max31855_fault_display.controls import PLAN_SHA, READ_PLAN_SHA


def run(before, utility, output):
    before, utility, output = map(lambda p: Path(p).resolve(), (before, utility, output))
    output.mkdir(parents=True, exist_ok=False)
    expected = json.loads((before / "binary-manifest.json").read_text())
    if any(sha(before / "binaries" / n) != d for n, d in expected.items()):
        raise ValueError("before binary binding failed")
    build = json.loads((utility / "build.json").read_text())
    if build["schema"] != "max31855-fault-display-build-v1" or sha(utility / "iio_max31855_fault_buffer") != build["binaries"]["iio_max31855_fault_buffer"]:
        raise ValueError("specialized utility binding failed")
    if sha(ROOT / "experiments/max31855_fault_display/plan.json") != PLAN_SHA:
        raise ValueError("acceptance plan differs")
    for name, digest in original.RTL_HASHES.items():
        if sha(ROOT / name) != digest:
            raise ValueError("frozen RTL differs: " + name)
    paths = set(json.loads((before / "source-manifest.json").read_text()))
    paths.add("experiments/linux_integration/provenance.py")
    paths.update(str(p.relative_to(ROOT)) for p in (ROOT / "experiments/max31855_fault_display").iterdir() if p.is_file())
    for name in sorted(paths):
        dest = output / "source" / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, dest)
    manifest = {name: sha(output / "source" / name) for name in sorted(paths)}
    save(output / "source-manifest.json", manifest)
    binaries = output / "binaries"
    shutil.copytree(before / "binaries", binaries)
    shutil.copy2(utility / "iio_max31855_fault_buffer", binaries / "iio_generic_buffer")
    save(output / "binary-manifest.json", {name: sha(binaries / name) for name in expected})
    # Retain the original receipt under an explicit name; it describes the
    # reused kernel and original utility, never the repaired executable.
    shutil.copy2(before / "original-kernel-build.json", output / "original-kernel-build.json")
    shutil.copytree(before / "upstream-original", output / "upstream-original")
    report = dict(schema="max31855-fault-display-execution-v1",
                  application="iio_max31855_fault_buffer", installed_guest_alias="/iio_generic_buffer",
                  acceptance_plan_sha256=PLAN_SHA, read_plan_sha256=READ_PLAN_SHA, cases=[], status="running",
                  baseline=original.BASELINE, kernel_fixture_guest_reused=True,
                  original_plan_sha256=sha(ROOT / "experiments/max31855_linux/plan.md"),
                  repair_build_sha256=sha(utility / "build.json"),
                  before_report_sha256=sha(before / "report.json"))
    try:
        for profile in json.loads((ROOT / "experiments/max31855/profiles.json").read_text()):
            print("Fault-aware display: " + profile["name"], flush=True)
            report["cases"].append(original.one(output / profile["name"], profile, binaries,
                                                "/opt/oss-cad-suite/bin/iverilog", "/opt/oss-cad-suite/bin/vvp"))
        report["status"] = "executed; requires independent fault-display audit"
    finally:
        report["source_unchanged"] = all(sha(ROOT / name) == digest for name, digest in manifest.items())
        save(output / "report.json", report)
    if not report["source_unchanged"]:
        raise ValueError("sources changed during execution")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path, required=True)
    parser.add_argument("--utility", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run(args.before, args.utility, args.output)
