#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Bind the local upgrade screen to retained observations and source bytes."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[2]
BASELINE = "39baefd6d366a2acd9d109141b951e8599530738"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new result JSON under results/")
    args = parser.parse_args()
    output = args.output.resolve()
    archive = output.with_name(output.stem + "_evidence.tar.gz")
    require(output.parent == ROOT / "results" and not output.exists() and not archive.exists(),
            "choose new results JSON/archive names; previous evidence is retained")
    sources = {}
    for name in ("flex_core.v", "flex_loader.v", "flex_top.v", "programmable_output.v", "project.v"):
        source = ROOT / "src" / name
        frozen = subprocess.check_output(["git", "show", BASELINE + ":src/" + name], cwd=ROOT)
        require(source.read_bytes() == frozen, "frozen source changed: " + name)
        sources["src/" + name] = sha(source)
    core = ROOT / "experiments/hardware_extension/rtl/flex_core.v"
    labels = ("hardware-extension-rtl-50ns-02", "hardware-extension-rtl-25ns-02",
              "hardware-extension-mapped-40mhz-01")
    observations = {}
    for label in labels:
        directory = ROOT / "build" / label
        record = read(directory / "report.json")
        require(record["status"] == "pass" and record["inputs_unchanged"], label + " did not pass")
        require(record["source_hashes"][str(core)] == sha(core), label + " tested another core")
        for source, digest in record["source_hashes"].items():
            snapshot = record["source_snapshots"][source]
            require(sha(snapshot) == digest, "changed snapshot: " + snapshot)
        for name, digest in record["observation_hashes"].items():
            require(sha(directory / name) == digest, "changed observation: " + name)
        require(record["core"]["cases"] == 7428 and record["application"]["cases"] == 45,
                "unexpected test coverage")
        observations[label] = {"report_sha256": sha(directory / "report.json"),
                               "core": record["core"], "application": record["application"],
                               "application_kind": record["application_kind"],
                               "clock_period_ns": record["clock_period_ns"]}
    for name in ("responses.csv", "uart-bits.txt"):
        require(len({sha(ROOT / "build" / label / name) for label in labels}) == 1,
                name + " differs across RTL clocks and mapped replay")
    mapping_dir = ROOT / "build/hardware-extension-map-01"
    mapping = read(mapping_dir / "result.json")
    require(mapping["status"] == "screen_passed", "mapping resource screen failed")
    for name, digest in mapping["artifacts"].items():
        require(sha(mapping_dir / name) == digest, "changed mapping artifact: " + name)
    provenance = read(mapping_dir / "provenance.json")
    require(any(item["original"] == str(core) and item["sha256"] == sha(core)
                for item in provenance), "mapping is not bound to current core")
    compat_dir = ROOT / "build/hardware-compatibility-02"
    compatibility = read(compat_dir / "report.json")
    require(compatibility["status"] == "pass" and compatibility["inputs_unchanged"],
            "legacy differential check failed")
    for name, digest in compatibility["source_hashes"].items():
        require(sha(ROOT / name) == digest, "compatibility source changed: " + name)
    for name, digest in compatibility["evidence_hashes"].items():
        require(sha(compat_dir / name) == digest, "compatibility evidence changed: " + name)
    negative = read(ROOT / "build/hardware-extension-negative-01/controls.json")
    require(negative["status"] == "pass" and len(negative["controls"]) == 2 and
            all(item["caught"] and item["returncode"] != 0 for item in negative["controls"]),
            "missing public-application mutation controls")
    for item in negative["controls"]:
        failed = read(item["report"])
        log = Path(item["report"]).parent / "application.log"
        require(failed["status"] == "fail" and
                "pin-emitted checksum matches independent prediction" in log.read_text(),
                "mutation lacks its intended application failure")
    speed_path = ROOT / "results/hardware_speed_20261028.json"
    require(read(speed_path)["status"] == "pass", "speed screen failed")
    directories = sorted((ROOT / "build").glob("hardware-extension-*"))
    directories += sorted((ROOT / "build").glob("hardware-compatibility-*"))
    directories += [ROOT / "experiments/hardware_extension"]
    members, files = {}, {}
    for directory in directories:
        for path in sorted(directory.rglob("*")):
            require(not path.is_symlink(), "symlink in evidence: " + str(path))
            if path.is_file() and "__pycache__" not in path.parts:
                name = str(path.relative_to(ROOT))
                members[name] = sha(path)
                files[name] = path
    for name in ("LICENSE", "NOTICE"):
        members[name] = sha(ROOT / name)
        files[name] = ROOT / name
    library_record = next(item for item in provenance if item["snapshot"].endswith("/library.lib"))
    pdk_root = next(parent for parent in Path(library_record["original"]).parents if parent.name == "pdk")
    pdk_license = pdk_root / "LICENSE"
    members["third_party/ihp-pdk-LICENSE"] = sha(pdk_license)
    files["third_party/ihp-pdk-LICENSE"] = pdk_license
    with tarfile.open(archive, "w:gz") as packet:
        for name in members:
            packet.add(files[name], arcname=name, recursive=False)
    # Independently read archived bytes before accepting the packet.
    with tarfile.open(archive, "r:gz") as packet:
        actual = {}
        for member in packet:
            require(member.isfile() and member.name in members, "unexpected archive entry")
            require(member.name not in actual, "duplicate archive entry")
            actual[member.name] = hashlib.sha256(packet.extractfile(member).read()).hexdigest()
    require(actual == members, "archive bytes differ from local observations")
    report = {
        "schema": "buscraft-hardware-upgrade-screen-v1", "status": "screen_passed",
        "baseline_commit": BASELINE, "production_source_sha256": sources,
        "candidate_core_sha256": sha(core), "production_changed": False,
        "released_clock_hz": 20000000, "candidate_physically_qualified": False,
        "observations": observations,
        "mapping": {key: mapping[key] for key in ("area_increase_percent", "declared_maximum_ratio")},
        "legacy_compatibility": {key: compatibility[key] for key in (
            "decoder_cases", "randomized_programs", "boundary_controls", "compared_cycles", "negative_control")},
        "application_mutation_controls": negative["controls"],
        "speed_result_sha256": sha(speed_path),
        "evidence": {"path": str(archive.relative_to(ROOT)), "sha256": sha(archive),
                     "bytes": archive.stat().st_size, "file_sha256": members},
        "limits": [
            "Separate experimental hardware; frozen release and both remote repositories unchanged.",
            "7428 core cases use RTL even when application_kind is mapped-functional.",
            "Mapped application replay has no SDF; mapping is not physical qualification.",
            "40 MHz extracted STA covers only the frozen circuit, not the accumulator candidate.",
            "Finite differential cases do not prove all reachable behaviors.",
            "Application accepts fixed-length SPI transfers; no CS abort recovery or physical model.",
            "No board or silicon measurements; controller and Linux release remain at 20 MHz.",
        ],
    }
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"status": report["status"], "archive_bytes": archive.stat().st_size,
                      "files_verified": len(members), "output": str(output)}, indent=2))


if __name__ == "__main__":
    main()
