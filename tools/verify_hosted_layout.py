#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the archived submission-repo workflow against the registered physical package."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from struct import unpack_from
import xml.etree.ElementTree as ET
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = ROOT / "docs/fabrication/submission-run-48229653967.json"
PHYSICAL = "Buscraft-physical.zip"
SUPPLEMENT = "Buscraft-hosted-layout.zip"


def check(actual, expected, label):
    if actual != expected:
        raise SystemExit(f"Mismatch: {label}")


def digest(data):
    return sha256(data).hexdigest()


def normalized_gds(data):
    """Zero only the timestamp payloads of BGNLIB and BGNSTR records."""
    output = bytearray(data)
    offset = count = 0
    while offset < len(output):
        size, kind, dtype = unpack_from(">HBB", output, offset)
        if size < 4 or size % 2 or offset + size > len(output):
            raise ValueError(f"Invalid GDS record at {offset}")
        if kind in (1, 5):
            check((size, dtype), (28, 2), f"GDS timestamp at {offset}")
            output[offset + 4:offset + size] = bytes(24)
            count += 1
        offset += size
    return output, count


def normalize_sdf(data):
    result, count = re.subn(rb'(?m)^ \(DATE "[^"\n]*"\)$', b' (DATE "")', data)
    check(count, 1, "SDF DATE header count")
    return result


def hosted_archive(outer, name, receipt):
    data = outer.read(name)
    artifact = receipt["artifacts"][name]
    check(len(data), artifact["size_in_bytes"], name + " size")
    check("sha256:" + digest(data), artifact["digest"], name + " GitHub digest")
    return ZipFile(BytesIO(data))


def check_qualification(build, receipt):
    files = json.loads(build.read("receipt.json"))["files"]
    check(len(files), receipt["qualification_files"], "qualification file count")
    for path, expected in files.items():
        check(digest(build.read(path)), expected, path)
    manifest = build.read("qualification-inputs.sha256")
    check(manifest, (ROOT / "experiments/build7/qualification-inputs.sha256").read_bytes(),
          "input manifest in checkout")
    lines = manifest.decode().splitlines()
    check(len(lines), receipt["inputs"], "input count")
    for line in lines:
        expected, path = line.split(None, 1)
        check(digest(build.read("sources/" + path)), expected, "hosted " + path)
        check(digest((ROOT / path).read_bytes()), expected, "checkout " + path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("downloads", type=Path, help="directory containing the release ZIPs")
    folder = parser.parse_args().downloads
    receipt = json.loads(RECEIPT.read_text())
    release = json.loads((ROOT / "results/build7/submission.json").read_text())
    top = release["hardware"]["top"]
    prefix = f"tt_submission/{top}"
    supplemental_path = folder / SUPPLEMENT
    check(digest(supplemental_path.read_bytes()), receipt["supplement_sha256"], SUPPLEMENT)
    with ZipFile(supplemental_path) as outer, \
            hosted_archive(outer, "tt_submission.zip", receipt) as submitted, \
            hosted_archive(outer, "build7-qualification.zip", receipt) as build, \
            hosted_archive(outer, "precheck_reports.zip", receipt) as reports:
        check(json.loads(submitted.read("tt_submission/commit_id.json")), receipt["commit"],
              "hosted workflow and source revision")
        cases = ET.fromstring(reports.read("results.xml")).findall(".//testcase")
        check(sorted(case.attrib["name"] for case in cases), receipt["prechecks"], "precheck names")
        check(sum(len(case) for case in cases), 0, "precheck failures, skips or errors")
        check_qualification(build, receipt)
        netlist = submitted.read(prefix + ".v")
        check(digest(netlist), receipt["netlist"], "hosted netlist")
        check(build.read(f"final/nl/{top}.nl.v"), netlist, "qualification netlist")
        hosted_gds = submitted.read(prefix + ".gds")
        check(digest(hosted_gds), receipt["gds_sha256"], "hosted GDS")
        geometry, count = normalized_gds(hosted_gds)
        check(count, receipt["gds_equal_excluding_timestamp_records"], "timestamp records")
        check(digest(geometry), receipt["normalized_gds"], "normalized GDS")
        print(f"PASS hosted run {receipt['run_id']}: {len(cases)} prechecks, "
              f"{receipt['inputs']} checkout inputs, {receipt['qualification_files']} qualification files.")

        physical_path = folder / PHYSICAL
        if not physical_path.exists():
            print(f"SKIP two-package comparison. Place {PHYSICAL} in the same directory and rerun.")
            return
        check(digest(physical_path.read_bytes()), release["files"][PHYSICAL], PHYSICAL)
        with ZipFile(physical_path) as physical, \
                ZipFile(BytesIO(physical.read("tt_submission.zip"))) as registered, \
                ZipFile(BytesIO(physical.read("build7-qualification.zip"))) as previous:
            source = registered.read(prefix + ".gds")
            check(digest(source), receipt["original_sha256"], "registered GDS")
            check(normalized_gds(source), (geometry, count), "timestamp-normalized GDS bytes")
            check(registered.read(prefix + ".v"), netlist, "registered netlist")
            check(registered.read(prefix + ".lef"), submitted.read(prefix + ".lef"), "LEF")
            def_path = f"final/def/{top}.def"
            check(previous.read(def_path), build.read(def_path), "DEF")
            for member in receipt["identical_sdf_except_date"]:
                check(normalize_sdf(previous.read(member)), normalize_sdf(build.read(member)), member)
        print(f"PASS both GDS streams match after clearing {count} timestamp payloads. "
              "Netlist, LEF and DEF match byte for byte. Three SDFs match after clearing DATE.")


if __name__ == "__main__":
    main()
