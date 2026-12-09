#!/usr/bin/env python3
"""Validate the direct RTL harness on existing passing and failing programs."""

import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.check_program_timing import analyze, digest, write_json
from tools.check_timing_comparison import direct_rtl, inspect_baseline, require, sources

# These are previously measured cases, separate from the frozen held-out
# comparison. Their runtime is not part of the performance benchmark.
CONTROLS = (("uart_original", 480, False), ("uart_narrow_fix", 520, False),
            ("uart_checked_revision", 512, True))


def main():
    output = ROOT / "results/timing_baseline_controls.json"
    before = sources()
    report = dict(status="incomplete", source_sha256=before, controls={},
                  runner_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    write_json(output, report)
    try:
        for name, period, expected in CONTROLS:
            contract = json.loads((ROOT / "examples/timing" / (name + ".json")).read_text())
            contract["commands"] = [0, 255]
            contract["timing"]["bit_period_units"] = [period]
            analysis, _ = analyze(contract)
            run, metrics = direct_rtl(contract, ROOT / "build/timing-baseline-controls" / name)
            audit = inspect_baseline(contract, metrics, analysis)
            require(analysis["contract_satisfied"] is expected, "known control verdict changed: " + name)
            require(metrics["contract_satisfied"] is expected, "baseline control verdict changed: " + name)
            report["controls"][name] = dict(contract=contract, contract_sha256=digest(contract),
                                          expected_contract_satisfied=expected, analysis=analysis,
                                          baseline=run, agreement=audit)
            write_json(output, report)
        require(sources() == before, "baseline control sources changed")
        report["status"] = "passed"
    except (ValueError, OSError, KeyError, TypeError) as error:
        report["status"], report["error"] = "failed", str(error)
    write_json(output, report)
    print(json.dumps({key: report[key] for key in ("status", "error") if key in report}))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
