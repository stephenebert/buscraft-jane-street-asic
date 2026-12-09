#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare complete baseline and accumulator designs with the same mapper.

This is a resource screen. Mapping delay targets and Liberty area sums do
not establish routed fit, clock frequency or board compatibility.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.flexibility.map import (
    liberty_areas, map_design, record_tools, require, save, sha, snapshot,
)

BASELINE = "39baefd6d366a2acd9d109141b951e8599530738"
RTL = ("src/flex_core.v", "src/flex_loader.v", "src/flex_top.v")
CANDIDATE = "experiments/hardware_extension/rtl/flex_core.v"
MAX_AREA_RATIO = Decimal("1.05")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tools", type=Path, required=True)
    parser.add_argument("--pdk", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    require(ROOT / "build" in output.parents and not output.exists(),
            "choose a fresh directory under build; prior observations are retained")
    tools = args.tools.resolve()
    if not (tools / "yosys").is_file():
        tools /= "bin"
    pdk = args.pdk.resolve()
    if pdk.name != "ihp-sg13cmos5l":
        pdk /= "ihp-sg13cmos5l"
    library_source = pdk / "libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib"
    for name in RTL:
        frozen = subprocess.check_output(["git", "show", f"{BASELINE}:{name}"], cwd=ROOT)
        require((ROOT / name).read_bytes() == frozen, "production RTL changed: " + name)
    output.mkdir(parents=True)
    records, mapped = [], {}
    save(output / "plan.json", {
        "baseline": BASELINE,
        "maximum_candidate_area_ratio": str(MAX_AREA_RATIO),
        "acceptance": "same-library whole-design area increase at most 5%; no generic cells",
        "mapping_target_ps": 50000,
        "qualification": "No placement, routing or extracted timing qualification",
    })
    try:
        for name in ("experiments/hardware_extension/map.py", "experiments/flexibility/map.py"):
            snapshot(ROOT / name, output / "support" / name, records)
        library = output / "library.lib"
        snapshot(library_source, library, records)
        designs = {
            "baseline": list(RTL),
            "candidate": [CANDIDATE, *RTL[1:]],
        }
        sources = {}
        for label, names in designs.items():
            sources[label] = []
            for name in names:
                target = output / "source" / label / name
                snapshot(ROOT / name, target, records)
                sources[label].append(target)
        save(output / "provenance.json", records)
        tool_record = record_tools(tools)
        save(output / "tools.json", tool_record)
        areas = liberty_areas(library.read_text())
        spec = {"top": "tt_um_stephen_ebert_flex", "words": 128, "engines": 2}
        for label in designs:
            mapped[label] = map_design(output, label, spec, sources[label], library, tools, areas)
        for record in records:
            require(sha(record["original"]) == sha(record["snapshot"]) == record["sha256"],
                    "source or helper changed during mapping")
        for record in tool_record.values():
            require(sha(record["launcher"]) == record["launcher_sha256"], "tool launcher changed")
            if "executable" in record:
                require(sha(record["executable"]) == record["executable_sha256"], "tool changed")
        before = Decimal(mapped["baseline"]["summed_liberty_area_units"])
        after = Decimal(mapped["candidate"]["summed_liberty_area_units"])
        ratio = after / before
        report = {
            "schema": "buscraft-accumulator-mapping-v1",
            "status": "screen_passed" if ratio <= MAX_AREA_RATIO else "screen_failed",
            "baseline_commit": BASELINE,
            "completed_at_utc": datetime.now(timezone.utc).isoformat(),
            "mapping_results": mapped,
            "area_increase_percent": str((ratio - 1) * 100),
            "candidate_to_baseline_area_ratio": str(ratio),
            "declared_maximum_ratio": str(MAX_AREA_RATIO),
            "inputs_unchanged": True,
            "production_rtl_unchanged": True,
            "physical_fit_verified": False,
            "timing_closure_verified": False,
            "limits": [
                "Whole-design standard-cell mapping with identical library and commands.",
                "Mapper target is 50 ns and is not a measured maximum clock.",
                "Liberty sums are not certified geometry; no routing or extracted timing here.",
                "The old circuit's 40 MHz STA result does not qualify this extension.",
            ],
            "artifacts": {str(p.relative_to(output)): sha(p)
                          for p in sorted(output.rglob("*")) if p.is_file()},
        }
        save(output / "result.json", report)
        print(json.dumps({key: report[key] for key in (
            "status", "area_increase_percent", "physical_fit_verified", "timing_closure_verified"
        )}, indent=2))
        return 0 if report["status"] == "screen_passed" else 1
    except Exception as exc:
        save(output / "failure.json", {"exception": type(exc).__name__, "message": str(exc),
                                      "completed_mappings": list(mapped)})
        raise


if __name__ == "__main__":
    raise SystemExit(main())
