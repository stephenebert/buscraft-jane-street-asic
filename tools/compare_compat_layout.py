# SPDX-License-Identifier: Apache-2.0
"""Check the separate run. Historical output hashes remain read-only references."""
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from verify_hosted_layout import RECEIPT, check, digest, normalized_gds


def check_electrical_limits(metrics):
    # The official precheck can pass even when extracted nets exceed a limit.
    corners = ("nom_fast_1p32V_m40C", "nom_typ_1p20V_25C", "nom_slow_1p08V_125C")
    for corner in corners:
        for limit in ("cap", "slew", "fanout"):
            key = f"design__max_{limit}_violation__count__corner:{corner}"
            check(metrics.get(key), 0, key)
        print(f"{corner} passed capacitance, slew and fanout checks")


def main():
    reference = json.loads(RECEIPT.read_text())
    cases = ET.parse("tt/precheck/reports/results.xml").findall(".//testcase")
    results = {case.attrib["name"] for case in cases}
    check(set(reference["prechecks"]) - results, set(), "missing prechecks")
    for case in cases:
        check(len(case), 0, "nonpassing check " + case.attrib["name"])
        check(case.get("status") not in {"disabled", "notrun", "skipped"}, True, "status")
    print(f"PASS {len(cases)} checks on the new package")
    gds, = Path("tt_submission").glob("*.gds")
    check(gds.stem, "tt_um_stephen_ebert_flex6", "top module")
    cfg = json.loads(Path("runs/wokwi/resolved.json").read_text())
    for key, value in (("DESIGN_NAME", gds.stem), ("CLOCK_PERIOD", 20), ("PDK", "ihp-sg13cmos5l")):
        check(cfg[key], value, key)
    print("Build settings", cfg.get("meta"), cfg["PDK"], cfg["CLOCK_PERIOD"])
    for ext in ("gds", "v", "lef"):
        path = gds.with_suffix("." + ext)
        final = Path("runs/wokwi/final") / ext / path.name
        if ext == "v":
            final = Path("runs/wokwi/final/nl") / (gds.stem + ".nl.v")
        check(digest(path.read_bytes()), digest(final.read_bytes()), "packaged " + ext)
    data = gds.read_bytes()
    layout, count = normalized_gds(data)
    print(f"GDS {digest(data)} with {count} timestamp records")
    for key, value in (("normalized_gds", digest(layout)),
                       ("netlist", digest(gds.with_suffix(".v").read_bytes()))):
        print(key, value, "MATCH" if value == reference[key] else "DIFFERENT",
              "compared with run", reference["run_id"])
    print("New layout timing and equivalence require separate review if these differ.")
    check_electrical_limits(json.loads(Path("runs/wokwi/final/metrics.json").read_text()))


if __name__ == "__main__":
    main()
