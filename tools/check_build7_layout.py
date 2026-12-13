#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check a fresh single-runner build against the archived Build 7 receipt."""
import json
import os
from pathlib import Path
import xml.etree.ElementTree as ET

from verify_hosted_layout import (RECEIPT, check, check_qualification, digest,
                                  normalize_sdf, normalized_gds)


class Qualification:
    """Read the same files the offline verifier reads from a ZIP."""
    def read(self, member):
        return (Path(os.environ["RUNNER_TEMP"]) / "build7-qualification" / member).read_bytes()


def main():
    reference = json.loads(RECEIPT.read_text())
    build = Qualification()
    receipt = json.loads(build.read("receipt.json"))
    check(receipt["source_commit"], os.environ["GITHUB_SHA"], "source revision")
    check(str(receipt["run_id"]), os.environ["GITHUB_RUN_ID"], "workflow run")
    check_qualification(build, reference)

    reports = Path("tt/precheck/reports/results.xml")
    cases = ET.parse(reports).findall(".//testcase")
    check(sorted(c.attrib["name"] for c in cases), reference["prechecks"], "test names")
    check(sum(len(c) for c in cases), 0, "precheck failures, skips or errors")

    gds, = Path("tt_submission").glob("*.gds")
    top = gds.stem
    data = gds.read_bytes()
    layout, count = normalized_gds(data)
    check(count, reference["gds_equal_excluding_timestamp_records"], "timestamp count")
    check(digest(layout), reference["normalized_gds"], "timestamp-normalized GDS")
    netlist = gds.with_suffix(".v").read_bytes()
    check(digest(netlist), reference["netlist"], "gate netlist")
    check(build.read(f"final/nl/{top}.nl.v"), netlist, "qualification netlist")

    print(f"PASS {len(cases)} prechecks, {reference['inputs']} inputs, "
          f"{reference['qualification_files']} qualification files.")
    print(f"PASS GDS matches run {reference['run_id']} after clearing {count} timestamps.")
    print("GDS SHA-256", digest(data))
    print("Normalized GDS SHA-256", digest(layout))
    print("Netlist SHA-256", digest(netlist))
    print("LEF SHA-256", digest(gds.with_suffix(".lef").read_bytes()))
    print("DEF SHA-256", digest(build.read(f"final/def/{top}.def")))
    for member in reference["identical_sdf_except_date"]:
        print("SDF without DATE", member, digest(normalize_sdf(build.read(member))))


if __name__ == "__main__":
    main()
