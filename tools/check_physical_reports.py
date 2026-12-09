#!/usr/bin/env python3
"""Check selected final physical-design metrics at every configured STA corner.

Usage: python3 tools/check_physical_reports.py runs/wokwi

The run directory must contain resolved.json and final/metrics.json, as also
published in the Tiny Tapeout GDS_logs artifact. Missing metrics fail the check.
This does not establish timing-path coverage, pad timing, metastability safety,
or silicon operation, and it does not replace the separate Tiny Tapeout precheck.
"""

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, List


CORNER_ZERO_COUNTS = (
    "design__max_fanout_violation__count",
    "design__max_slew_violation__count",
    "design__max_cap_violation__count",
    "timing__setup_vio__count",
    "timing__hold_vio__count",
    "timing__unannotated_net_filtered__count",
)
CORNER_NONNEGATIVE_SLACKS = ("timing__setup__ws", "timing__hold__ws")
AGGREGATE_ZERO_COUNTS = (
    "magic__drc_error__count",
    "route__drc_errors",
    "design__lvs_error__count",
    "route__antenna_violation__count",
)


def finite_number(value: Any) -> bool:
    """JSON numbers only; bool is an int subclass but is not a metric."""
    if type(value) is int:
        return True
    return type(value) is float and math.isfinite(value)


def check_reports(metrics: Any, resolved: Any) -> List[str]:
    """Return all detected schema/metric failures, or an empty list on success."""
    errors = []
    if not isinstance(metrics, dict):
        errors.append("final/metrics.json must contain a JSON object")
    if not isinstance(resolved, dict):
        errors.append("resolved.json must contain a JSON object")
    if errors:
        return errors

    corners = resolved.get("STA_CORNERS")
    if (not isinstance(corners, list) or not corners or
            any(not isinstance(corner, str) or not corner.strip() for corner in corners)):
        errors.append("STA_CORNERS must be a nonempty list of nonempty strings")
        corners = []
    elif len(set(corners)) != len(corners):
        errors.append("STA_CORNERS must not contain duplicate corners")
        corners = []

    required = [(name, False) for name in AGGREGATE_ZERO_COUNTS]
    for corner in corners:
        suffix = "__corner:" + corner
        required.extend((name + suffix, False) for name in CORNER_ZERO_COUNTS)
        required.extend((name + suffix, True) for name in CORNER_NONNEGATIVE_SLACKS)

    for key, slack in required:
        expectation = "a finite numeric value >= 0" if slack else "finite numeric zero"
        if key not in metrics:
            errors.append("{}: missing required metric".format(key))
            continue
        value = metrics[key]
        if not finite_number(value) or (value < 0 if slack else value != 0):
            errors.append("{}: expected {}, got {!r}".format(key, expectation, value))
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_directory", nargs="?", type=Path, default=Path("runs/wokwi"))
    args = parser.parse_args()
    try:
        metrics = json.loads((args.run_directory / "final/metrics.json").read_text())
        resolved = json.loads((args.run_directory / "resolved.json").read_text())
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        print("Physical report check failed: {}".format(error), file=sys.stderr)
        return 1
    errors = check_reports(metrics, resolved)
    if errors:
        print("Physical report check failed:", file=sys.stderr)
        for error in errors:
            print("  " + error, file=sys.stderr)
        return 1
    print("Physical report check passed: {} STA corners, {} checks per corner, "
          "{} aggregate checks.".format(
              len(resolved["STA_CORNERS"]),
              len(CORNER_ZERO_COUNTS) + len(CORNER_NONNEGATIVE_SLACKS),
              len(AGGREGATE_ZERO_COUNTS)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
