#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare the complete frozen flex-v2 and pin-routing candidate mappings.

Uses the existing same-library synthesis/inventory helpers. Not a routed-fit
or timing qualification. All execution is local; outputs must be new.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.flexibility.map import (discover, liberty_areas, map_design,
    record_tools, require, save, sha, snapshot)

DESIGNS = {
    "baseline": {"top": "tt_um_stephen_ebert_flex", "words": 128, "engines": 2,
        "sources": ["src/flex_core.v", "src/flex_loader.v", "src/flex_top.v"]},
    "candidate": {"top": "tt_um_stephen_ebert_flex", "words": 128, "engines": 2,
        "sources": ["src/flex_core.v", "experiments/pin_routing/rtl/flex_loader.v",
                    "experiments/pin_routing/rtl/flex_top.v"]},
}
BASELINE_HASHES = {
    "src/flex_core.v": "8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4",
    "src/flex_loader.v": "4556dc4d8e4946fca0c967f9bc4947cf2b5b91e08541cda28c7eb6ae585b659c",
    "src/flex_top.v": "790f28557f54be22a43e61c9b57b1cc773017ed632da00a90fe52e995a6b9495",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tools", type=Path)
    parser.add_argument("--pdk", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    tools = args.tools or discover("build/tools/oss-cad-suite")
    pdk = args.pdk or discover("build/physical-closure-tools/pdk")
    require(tools is not None and pdk is not None, "supply installed local tools/PDK")
    tools, pdk = tools.resolve(), pdk.resolve()
    tool_bin = tools if (tools / "yosys").is_file() else tools / "bin"
    pdk_name = pdk if pdk.name == "ihp-sg13cmos5l" else pdk / "ihp-sg13cmos5l"
    lib = pdk_name / "libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib"
    for source, expected in BASELINE_HASHES.items():
        require(sha(ROOT / source) == expected, "frozen release source changed: " + source)
    output = args.output.resolve()
    require(ROOT / "build" in output.parents and not output.exists(),
            "choose a new output directory under repository build/")
    require(all((ROOT / source).is_file() for spec in DESIGNS.values()
                for source in spec["sources"]), "candidate sources not ready")
    output.mkdir(parents=True)
    records, results = [], {}
    try:
        for name in ("experiments/pin_routing/map.py", "experiments/pin_routing/plan.md",
                     "experiments/flexibility/map.py", "LICENSE", "NOTICE"):
            snapshot(ROOT / name, output / "support" / name, records)
        library = output / "library.lib"
        snapshot(lib, library, records)
        license_path = pdk / "LICENSE"
        if license_path.is_file():
            snapshot(license_path, output / "PDK-LICENSE", records)
        source_sets = {}
        for name, spec in DESIGNS.items():
            source_sets[name] = []
            for source in spec["sources"]:
                destination = output / "source" / name / source
                snapshot(ROOT / source, destination, records)
                source_sets[name].append(destination)
        save(output / "provenance.json", {"files": records})
        tools_record = record_tools(tool_bin)
        save(output / "tools.json", tools_record)
        areas = liberty_areas(library.read_text())
        for name, spec in DESIGNS.items():
            results[name] = map_design(output, name, spec, source_sets[name], library, tool_bin, areas)
        for record in records:
            require(sha(record["original"]) == sha(record["snapshot"]) == record["sha256"],
                    "input changed during mapping")
        for tool in tools_record.values():
            require(sha(tool["launcher"]) == tool["launcher_sha256"], "tool launcher changed")
            if "executable" in tool:
                require(sha(tool["executable"]) == tool["executable_sha256"], "tool changed")
        before = Decimal(results["baseline"]["summed_liberty_area_units"])
        after = Decimal(results["candidate"]["summed_liberty_area_units"])
        ratio = after / before
        report = {"schema": "pin-routing-preliminary-mapping-v1",
            "status": "screen_passed" if ratio <= Decimal("1.10") else "screen_failed",
            "baseline_commit": "b352ee58c043d0c8842faf3f10698f24f0f1e8c2",
            "completed_at_utc": datetime.now(timezone.utc).isoformat(),
            "mapping_results": results, "candidate_to_baseline_area_ratio": str(ratio),
            "area_increase_percent": str((ratio - 1) * 100),
            "declared_maximum_ratio": "1.10", "physical_fit_verified": False,
            "timing_closure_verified": False, "functional_equivalence_verified": False,
            "limits": ["Same-library whole-design standard-cell mapping only.",
                "The 50 ns mapping target is not extracted timing qualification.",
                "Library area sums do not establish routed geometry or electrical fit.",
                "Candidate needs its own full physical flow and functional routed replay."],
            "artifacts": {str(p.relative_to(output)): sha(p)
                          for p in sorted(output.rglob("*")) if p.is_file()}}
        save(output / "result.json", report)
        print(json.dumps({k: report[k] for k in ("status", "area_increase_percent",
            "physical_fit_verified", "timing_closure_verified")}, indent=2))
        return 0 if report["status"] == "screen_passed" else 1
    except Exception as exc:
        save(output / "failure.json", {"exception": type(exc).__name__, "message": str(exc),
                                      "completed_mappings": list(results)})
        raise


if __name__ == "__main__":
    raise SystemExit(main())
