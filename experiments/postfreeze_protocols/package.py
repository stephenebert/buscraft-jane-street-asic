#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Package completed protocol experiments and all other local attempts.

Compiled simulators and their object trees are omitted.  Sources, source
bindings, program images, raw observations, decoded results, execution logs,
and incomplete or failed attempt receipts are retained without editing bytes.
"""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import zipfile


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TOP = "buscraft-postfreeze-protocols"
ALLOWED_SUFFIXES = {
    ".json", ".jsonl", ".ndjson", ".log", ".txt", ".md", ".csv", ".hex",
    ".py", ".v", ".vh", ".sv", ".yaml", ".yml", ".sdc", ".tcl", ".receipt", ".out", ".err",
}
BUILD_SUFFIXES = {".native", ".vvp", ".o", ".a", ".so", ".dylib", ".exe", ".pyc"}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def read_json(path):
    return json.loads(Path(path).read_text())


def build_product(relative):
    return (any(part == "__pycache__" or part in ("obj", "obj_dir") or part.endswith("-obj")
                for part in relative.parts) or relative.suffix in BUILD_SUFFIXES)


def include_file(relative):
    return not build_product(relative) and (relative.suffix in ALLOWED_SUFFIXES or
                                           relative.name in ("LICENSE", "NOTICE", "LICENSE-IHP"))


def copy_evidence(source, destination, omitted, prefix):
    for path in sorted(source.rglob("*")):
        if path.is_symlink():
            raise ValueError("Evidence tree has a symlink: " + str(path))
        if not path.is_file():
            continue
        relative = path.relative_to(source)
        if include_file(relative):
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
        else:
            omitted.append(dict(path=(Path(prefix) / relative).as_posix(), bytes=path.stat().st_size,
                                reason="compiled_build_product" if build_product(relative) else "not_evidence_format"))


def zip_tree(root, output):
    # Fixed ZIP metadata makes a packet with identical bytes reproducible.
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            name = TOP + "/" + path.relative_to(root).as_posix()
            info = zipfile.ZipInfo(name, date_time=(2026, 11, 24, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)


def load_verifier(path):
    spec = importlib.util.spec_from_file_location("buscraft_packet_verifier", path)
    module = importlib.util.module_from_spec(spec)
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


def package(attempt_root, ps2, wiegand, output, compatibility, icarus_crosscheck, compatibility_history=(), verifier_history=()):
    attempt_root, output = Path(attempt_root).resolve(), Path(output).resolve()
    if not attempt_root.is_dir():
        raise ValueError("Attempt root does not exist")
    if output == attempt_root or output.is_relative_to(attempt_root):
        raise ValueError("Output must be outside the attempt root")
    compatibility = Path(compatibility).resolve()
    if not compatibility.is_dir() or read_json(compatibility / "result.json").get("status") != "passed":
        raise ValueError("Single-cell compatibility evidence is absent or not passed")
    crosscheck_report = read_json(attempt_root / icarus_crosscheck / "result.json")
    if crosscheck_report.get("status") != "passed" or crosscheck_report.get("simulator") != "icarus":
        raise ValueError("Original Icarus full-frame crosscheck is absent or not passed")
    primaries = dict(ps2=ps2, wiegand=wiegand)
    if len(set(primaries.values())) != 2:
        raise ValueError("PS/2 and Wiegand primary attempts must be distinct")
    for protocol, name in primaries.items():
        if Path(name).name != name or name in (".", ".."):
            raise ValueError("Primary names must be direct attempt subdirectories")
        report = read_json(attempt_root / name / "result.json")
        if report.get("protocol") != protocol or report.get("status") != "passed":
            raise ValueError("Selected primary has not finished successfully: " + name)
    output.mkdir(parents=True, exist_ok=False)
    packet = output / TOP
    packet.mkdir()
    omitted, inventory = [], []
    for path in sorted(attempt_root.iterdir()):
        if path.is_symlink():
            raise ValueError("Attempt root has a symlink: " + str(path))
        if path.is_dir():
            if path.name in ("__pycache__", "obj", "obj_dir") or path.name.endswith("-obj"):
                for product in sorted(path.rglob("*")):
                    if product.is_file():
                        omitted.append(dict(path=product.relative_to(attempt_root).as_posix(),
                                            bytes=product.stat().st_size, reason="compiled_build_product"))
                continue
            destination = packet / "attempts" / path.name
            destination.mkdir(parents=True)
            copy_evidence(path, destination, omitted, "attempts/" + path.name)
            report_path = path / "result.json"
            report = read_json(report_path) if report_path.exists() else {}
            inventory.append(dict(name=path.name, status=report.get("status", "incomplete"),
                                  protocol=report.get("protocol"), primary_for=[protocol for protocol, name in primaries.items()
                                                                            if name == path.name]))
        elif path.is_file():
            if include_file(Path(path.name)):
                destination = packet / ("supplements" if path.name == "toolchain-post-build.json" else "attempt-root-files") / path.name
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, destination)
            else:
                omitted.append(dict(path=path.name, bytes=path.stat().st_size,
                                    reason="compiled_build_product" if build_product(Path(path.name)) else "not_evidence_format"))
    for name in ("verify.py", "package.py"):
        shutil.copyfile(HERE / name, packet / name)
    copy_evidence(compatibility, packet / "supplements/cell-compatibility", omitted,
                  "supplements/cell-compatibility")
    history_paths = []
    history_names = set()
    for history in compatibility_history:
        history = Path(history).resolve()
        if not history.is_dir() or history == compatibility or history.name in history_names:
            raise ValueError("Invalid or repeated compatibility-history directory: " + str(history))
        history_names.add(history.name)
        relative = "supplements/cell-compatibility-history/" + history.name
        copy_evidence(history, packet / relative, omitted, relative)
        history_paths.append(relative)
    verifier_paths = []
    verifier_names = set()
    for history in verifier_history:
        history = Path(history).resolve()
        if not history.is_dir() or history.name in verifier_names:
            raise ValueError("Invalid or repeated verifier-history directory: " + str(history))
        verifier_names.add(history.name)
        relative = "supplements/verifier-preparation-history/" + history.name
        copy_evidence(history, packet / relative, omitted, relative)
        verifier_paths.append(relative)
    for name in ("LICENSE", "NOTICE"):
        shutil.copyfile(ROOT / name, packet / name)
    shutil.copyfile(ROOT / "experiments/repair_routed/physical_inputs/LICENSE-IHP", packet / "LICENSE-IHP")
    (packet / "THIRD_PARTY.txt").write_text(
        "Buscraft project sources and fixtures retain their source headers and the repository Apache-2.0 LICENSE/NOTICE.\n"
        "The exact IHP CMOS5L standard-cell models retain Copyright 2024 IHP PDK Authors and Apache-2.0 headers.\n"
        "Their complete upstream license is LICENSE-IHP. Generated gate netlists are this project's design.\n"
        "Compiled simulators, compiler objects, tool distributions, and runtime executables are excluded.\n"
        "Python's standard library is an external verifier dependency, not redistributed here.\n")
    verifier = load_verifier(packet / "verify.py")
    metadata = dict(schema="buscraft-postfreeze-protocols-v1", hardware_commit=verifier.HARDWARE_COMMIT,
                    plan_commit=verifier.PLAN_COMMIT, plan_sha256=verifier.PLAN_SHA256,
                    amendment_commit=verifier.AMENDMENT_COMMIT, amendment_sha256=verifier.AMENDMENT_SHA256,
                    official_run=45102735164, clock_hz=40_000_000, primary_attempts=primaries,
                    cell_compatibility="supplements/cell-compatibility", icarus_crosscheck_attempt=icarus_crosscheck,
                    cell_compatibility_history=history_paths,
                    verifier_preparation_history=verifier_paths,
                    toolchain_post_build="supplements/toolchain-post-build.json" if (packet / "supplements/toolchain-post-build.json").is_file() else None,
                    attempts=inventory, omitted_files=omitted,
                    included_policy="Exact execution source closures, source hashes, firmware hex images, raw pin CSVs, decoded JSONs, receipts and logs from every attempt",
                    excluded_policy="Compiled simulator binaries, object trees and unrelated file formats; no Desktop handoff or unrelated workspace content",
                    interpretation="Functional application gate simulation without SDF; no board or silicon measurements. Mid-frame PS/2 host intervention is an observed limitation.")
    save(packet / "packet.json", metadata)
    (packet / "README.txt").write_text(
        "Buscraft post-freeze PS/2 and Wiegand observations\n"
        "================================================\n\n"
        "Run offline after extraction with Python 3.9 or newer:\n\n"
        "    python3 -B verify.py\n\n"
        "No third-party Python packages, simulator, firmware import or network access are used.\n"
        "The verifier checks every manifest byte, frozen hardware/source identities, the full\n"
        "declared engine/model matrices, public fault status, program-image bindings, fresh\n"
        "independent decoding of every primary raw pin capture, and exact RTL/gate traces.\n"
        "It reports deliberately faulty controls and the PS/2 mid-frame limitation separately.\n\n"
        "The separate declared simulator amendment supplies a functional reset alias only\n"
        "for Verilator gates, preserving the exact original cell-model and netlist bytes.\n"
        "The verifier also rechecks the original/aliased single-cell compatibility captures,\n"
        "the expected unadapted Verilator failure, and an original-Icarus full-frame crosscheck.\n\n"
        "An after-build toolchain observation, when present, is retained in supplements/.\n"
        "Its captured tool hashes are explicitly not a pre-build attestation; native-binary\n"
        "observations are checked against the retained compilation receipts.\n\n"
        "packet.json selects the two complete primary attempts and inventories every other\n"
        "attempt, including compilation failures, interrupted runs and smoke selections.\n"
        "Those attempts retain their source snapshots, logs, images and existing observations.\n"
        "Their runtime binary/object omissions are listed, not hidden as successful runs.\n"
        "Validator preparation history, when present, retains an initial audit rejection\n"
        "and its corrected classification separately from DUT outcomes. A reconstructed\n"
        "prior validator is labeled as reconstructed; both retained validators are replayed.\n"
        "SHA256manifest.json covers every file here except its own bytes.\n\n"
        "These are saved digital simulations on frozen 40 MHz RTL and the exact final\n"
        "functional routed gates. They do not establish pad delays, board behavior, silicon\n"
        "operation, complete PS/2 keyboard support or universal Wiegand interoperability.\n")
    files = {path.relative_to(packet).as_posix(): sha(path) for path in sorted(packet.rglob("*")) if path.is_file()}
    save(packet / "SHA256manifest.json", dict(algorithm="sha256", files=files,
                                             scope="Every packet file except this root SHA256manifest.json"))
    verification = verifier.verify_packet(packet)
    save(output / "verification.json", verification)
    if verification["status"] != "passed":
        raise ValueError("Offline verification failed; retained stage and verification.json for diagnosis")
    archive = output / (TOP + ".zip")
    zip_tree(packet, archive)
    replay = verifier.verify_packet(archive)
    save(output / "zip-verification.json", replay)
    if replay["status"] != "passed":
        raise ValueError("ZIP roundtrip verification failed")
    receipt = dict(status="passed", archive=str(archive), archive_sha256=sha(archive),
                   archive_bytes=archive.stat().st_size, packet=str(packet),
                   manifest_sha256=sha(packet / "SHA256manifest.json"), files=len(files) + 1,
                   verification_checks=verification["checks"], zip_verification_checks=replay["checks"],
                   primary=verification["primary"], other_attempt_counts=verification["other_attempt_counts"])
    save(output / "package-receipt.json", receipt)
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--attempt-root", required=True, type=Path)
    parser.add_argument("--ps2", required=True, help="Completed PS/2 attempt subdirectory name")
    parser.add_argument("--wiegand", required=True, help="Completed Wiegand attempt subdirectory name")
    parser.add_argument("--output", required=True, type=Path, help="New stage directory, outside the attempt root")
    parser.add_argument("--compatibility", required=True, type=Path, help="Completed single-cell compatibility directory")
    parser.add_argument("--icarus-crosscheck", required=True, help="Completed original-Icarus full-frame attempt name")
    parser.add_argument("--compatibility-history", action="append", type=Path, default=[],
                        help="Earlier failed/incomplete cell-compatibility directory; repeat to retain every attempt")
    parser.add_argument("--verifier-history", action="append", type=Path, default=[],
                        help="Retained validator preparation failure/correction evidence directory")
    args = parser.parse_args()
    try:
        receipt = package(args.attempt_root, args.ps2, args.wiegand, args.output, args.compatibility,
                          args.icarus_crosscheck, args.compatibility_history, args.verifier_history)
    except Exception as exc:
        print(json.dumps(dict(status="failed", error=str(exc)), indent=2), file=sys.stderr)
        return 1
    print(json.dumps(receipt, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
