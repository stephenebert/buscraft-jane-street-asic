#!/usr/bin/env python3
"""Package or verify an additive FPGA fixture for the software regression."""

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import zipfile


SCHEMA = "buscraft-regression-fpga-fixture-v1"
MAX_BYTES = 100 * 1024 * 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def safe_name(name):
    path = PurePosixPath(name)
    require(isinstance(name, str) and name and "\\" not in name
            and not path.is_absolute() and ".." not in path.parts
            and str(path) == name, "Unsafe archive path: " + str(name))
    return path


def read_regular(root, name):
    safe_name(name)
    path = root / name
    require(not path.is_symlink() and path.is_file()
            and path.resolve().is_relative_to(root.resolve()),
            "Not a contained regular file: " + name)
    return path.read_bytes()


def validate(payload):
    require("manifest.json" in payload, "Missing fixture manifest")
    manifest = json.loads(payload["manifest.json"])
    require(manifest.get("schema") == SCHEMA, "Wrong fixture schema")
    files = manifest["files"]
    require(set(payload) == set(files) | {"manifest.json"}, "Archive inventory differs")
    for name, expected in files.items():
        require(digest(payload[name]) == expected, "File hash differs: " + name)
    report = json.loads(payload["fixture/result.json"])
    require(report.get("status") == "pass", "FPGA result did not pass")
    require(report.get("simulation_checks", 0) > 0, "No FPGA simulation checks")
    require(report.get("irq_clear_cycles") == [9, 9], "IRQ checks differ")
    timing = report["audit"]["fmax_mhz"]
    require(timing["achieved"] >= timing["constraint"] == 20, "FPGA timing failed")
    artifacts = report["artifact_sha256"]
    require("mcp-effect-ulx3s.bit" in artifacts, "Missing FPGA bitstream")
    expected_files = {"fixture/" + name for name in artifacts}
    expected_files.update({"fixture/result.json", "tool/package_fpga_fixture.py"})
    require(set(files) == expected_files, "Unexpected fixture files")
    for name, expected in artifacts.items():
        require(files["fixture/" + name] == expected, "Report artifact hash differs: " + name)
    require(manifest["qualified_sources"] == report["source_sha256"],
            "Qualified source inventory differs")
    require(len(manifest["qualified_sources"]) == 20,
            "Expected the complete 20-file FPGA source inventory")
    for name, expected in manifest["qualified_sources"].items():
        safe_name(name)
        require(re.fullmatch(r"[0-9a-f]{64}", expected), "Invalid source digest")
        snapshot = "fixture/source/" + name
        require(snapshot in payload, "Missing qualified source snapshot: " + name)
        require(digest(payload[snapshot]) == expected,
                "Qualified source snapshot differs: " + name)
    require(re.fullmatch(r"[0-9a-f]{40}", manifest["compatible_source_commit"]),
            "Expected a full compatible source commit")
    return manifest


def verify(archive):
    payload = {}
    with zipfile.ZipFile(archive) as handle:
        infos = handle.infolist()
        require(len(infos) <= 1000 and sum(i.file_size for i in infos) <= MAX_BYTES,
                "Archive exceeds fixture bounds")
        for info in infos:
            safe_name(info.filename)
            require(info.filename not in payload, "Duplicate archive member")
            require((info.external_attr >> 16) & 0o170000 in (0, 0o100000),
                    "Archive member is not a regular file")
            payload[info.filename] = handle.read(info)
    return validate(payload)


def package(result, source, commit, output):
    require(re.fullmatch(r"[0-9a-f]{40}", commit), "Expected a full source commit")
    require(not output.exists(), "Output already exists")
    report_data = result.read_bytes()
    report = json.loads(report_data)
    payload = {"fixture/result.json": report_data,
               "tool/package_fpga_fixture.py": Path(__file__).read_bytes()}
    for name in report["artifact_sha256"]:
        payload["fixture/" + name] = read_regular(result.parent, name)
    for name, expected in report["source_sha256"].items():
        safe_name(name)
        qualified = subprocess.check_output(["git", "show", commit + ":" + name], cwd=source)
        require(digest(qualified) == expected, "Source commit does not match fixture: " + name)
        require(digest(read_regular(source, name)) == expected, "Checkout source differs: " + name)
    manifest = {
        "schema": SCHEMA,
        "compatible_source_commit": commit,
        "qualified_sources": report["source_sha256"],
        "recorded_build_baseline": report.get("baseline_commit"),
        "recorded_build_source_state": report.get("source_state"),
        "scope": "Fresh FPGA build/simulation fixture; no board was programmed. All bound sources match the compatible commit. This adds a fixture without rewriting old archives.",
        "files": {name: digest(data) for name, data in sorted(payload.items())},
    }
    payload["manifest.json"] = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()
    validate(payload)
    require(sum(map(len, payload.values())) <= MAX_BYTES, "Fixture exceeds archive bounds")
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as handle:
        for name, data in sorted(payload.items()):
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            handle.writestr(info, data, compresslevel=9)
    verify(output)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    make = sub.add_parser("package")
    make.add_argument("--result", required=True, type=Path)
    make.add_argument("--source", required=True, type=Path)
    make.add_argument("--expected-source-commit", required=True)
    make.add_argument("--output", required=True, type=Path)
    check = sub.add_parser("verify")
    check.add_argument("archive", type=Path)
    args = parser.parse_args()
    if args.action == "package":
        manifest = package(args.result, args.source, args.expected_source_commit, args.output)
        archive = args.output
    else:
        manifest = verify(args.archive)
        archive = args.archive
    print(json.dumps({"status": "passed", "archive": str(archive),
                      "sha256": digest(archive.read_bytes()),
                      "files": len(manifest["files"]),
                      "qualified_sources": len(manifest["qualified_sources"])}))


if __name__ == "__main__":
    main()
