#!/usr/bin/env python3
"""Assemble one verified firmware case offline. Never discover/open/flash a device.

Verification binds local bytes to a passed build report and its notice manifest;
it does not authenticate a flashed image or establish any physical result.
"""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re

HERE = Path(__file__).resolve().parent
EXPECTED_TARGETS = frozenset((
    "eeprom_host_instant", "eeprom_host_busy", "eeprom_host_stale",
    "eeprom_host_fixed_instant", "eeprom_host_fixed_busy", "eeprom_controller_0",
    "eeprom_controller_1", "eeprom_recorder", "eeprom_host_stopped",
    "eeprom_measurement_recorder", "eeprom_host_probe",
))
NOTICE_FILES = frozenset((
    "PROJECT-LICENSE", "PROJECT-NOTICE", "PICO-SDK-LICENSE.txt", "TINYUSB-LICENSE.txt",
    "PICO-PRINTF-LICENSE.txt", "SDK-SOURCE-NOTICES.txt", "NEWLIB-COPYING.txt",
    "NEWLIB-SOURCE-NOTICES.txt", "GCC-COPYING3", "GCC-COPYING.RUNTIME",
    "GCC-RUNTIME-NOTICE.txt", "README.txt",
))
SOURCE_CASES = "demo/eeprom-bringup/cases.json"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    value = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def valid_sha(value):
    return type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def load_json(path):
    require(path.stat().st_size <= 8 * 1024 * 1024, "JSON input exceeds 8 MiB: " + str(path))
    raw = path.read_bytes()

    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, "Duplicate JSON key: " + key)
            result[key] = value
        return result

    def invalid(value):
        raise ValueError("Non-JSON constant: " + value)

    value = json.loads(raw, object_pairs_hook=unique, parse_constant=invalid)
    require(type(value) is dict, "JSON object required: " + str(path))
    return value, hashlib.sha256(raw).hexdigest()


def regular(root, relative):
    """Keep all declared inputs inside the given tree; never follow symlinks."""
    pure = PurePosixPath(relative)
    require(type(relative) is str and not pure.is_absolute() and str(pure) == relative and
            bool(pure.parts) and all(p not in (".", "..") for p in pure.parts),
            "Unsafe artifact path: " + str(relative))
    path = root
    for part in pure.parts:
        path = path / part
        require(not path.is_symlink(), "Symlink artifact refused: " + str(path))
    require(path.is_file(), "Missing artifact: " + str(path))
    return path


def copy_verified(source, destination, expected):
    require(valid_sha(expected), "Invalid expected SHA-256")
    destination.parent.mkdir(parents=True, exist_ok=True)
    value = hashlib.sha256()
    with source.open("rb") as incoming, destination.open("xb") as outgoing:
        for block in iter(lambda: incoming.read(1024 * 1024), b""):
            outgoing.write(block)
            value.update(block)
    require(value.hexdigest() == expected, "Source changed or differs while copying: " + str(source))
    require(sha(destination) == expected, "Copied artifact digest differs: " + str(destination))


def package_case(build_report, case_id, output, *, case_manifest=HERE / "cases.json"):
    if Path(output).is_symlink():
        raise FileExistsError("Output already exists as a symlink: " + str(output))
    build_report, case_manifest, output = Path(build_report).resolve(), Path(case_manifest).resolve(), Path(output).resolve()
    build = build_report.parent
    require(not output.is_relative_to(build / "notices") and not output.is_relative_to(build / "firmware"),
            "Output must not be inside source firmware or notices")
    output.mkdir(parents=True, exist_ok=False)
    manifest = dict(schema="eeprom-bringup-case-package-v1", status="error", case_id=case_id,
                    package_hashes_verified=False, device_accessed=False, device_programmed=False,
                    physical_acceptance_verified=False, packager_sha256=sha(Path(__file__)), files={})
    inputs = {}
    try:
        report, report_sha = load_json(build_report)
        inputs[build_report] = report_sha
        require(report.get("status") == "passed", "Build report is not passed")
        targets = report.get("targets")
        require(type(targets) is list and all(type(t) is str for t in targets) and
                len(targets) == len(EXPECTED_TARGETS) and set(targets) == EXPECTED_TARGETS,
                "Build target inventory differs from reviewed eleven targets")
        commit = report.get("source_commit")
        require(type(commit) is str and re.fullmatch(r"[0-9a-f]{40}", commit), "Invalid build source commit")
        firmware = report.get("firmware_sha256")
        expected_firmware = {"firmware/" + target + "." + ext for target in EXPECTED_TARGETS
                             for ext in ("elf", "bin", "uf2", "elf.map")}
        require(type(firmware) is dict and set(firmware) == expected_firmware,
                "Build firmware inventory differs from expected ELF/BIN/UF2/map set")
        for relative, expected in firmware.items():
            require(valid_sha(expected), "Invalid firmware hash: " + relative)
            source = regular(build, relative)
            require(sha(source) == expected, "Firmware digest mismatch: " + relative)
            inputs[source] = expected
        cases, cases_sha = load_json(case_manifest)
        inputs[case_manifest] = cases_sha
        require(report.get("source_sha256", {}).get(SOURCE_CASES) == cases_sha,
                "Case manifest differs from the build's recorded source")
        require(cases.get("schema") == "eeprom-bringup-cases-v1" and type(cases.get("cases")) is dict,
                "Invalid case manifest schema")
        require(type(case_id) is str and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", case_id) and
                case_id in cases["cases"], "Unknown or invalid case ID")
        case = cases["cases"][case_id]
        require(type(case) is dict, "Invalid case configuration")
        roles = {"host": case.get("host_target"), "controller": case.get("controller_target"),
                 "recorder": case.get("recorder_target"), "host_calibration": "eeprom_host_probe"}
        require(all(type(t) is str and t in EXPECTED_TARGETS for t in roles.values()),
                "Case references an unknown firmware target")
        require(roles["host"].startswith("eeprom_host_") and roles["host"] != "eeprom_host_probe" and
                roles["controller"] in ("eeprom_controller_0", "eeprom_controller_1") and
                roles["recorder"] == "eeprom_measurement_recorder", "Case target has wrong role")
        notices_path = regular(build, "notices/manifest.json")
        notices, notices_sha = load_json(notices_path)
        require(valid_sha(report.get("notices_manifest_sha256")) and
                notices_sha == report["notices_manifest_sha256"], "Notice manifest digest differs from build report")
        inputs[notices_path] = notices_sha
        require(notices.get("schema") == "eeprom-bringup-firmware-notices-v1" and
                notices.get("status") == "complete" and notices.get("firmware_unchanged") is True,
                "Notice packaging did not complete with unchanged firmware")
        require(notices.get("source_revision") == commit, "Notice source revision differs from build report")
        expected_notice_inventory = {Path(name).name: value for name, value in firmware.items() if not name.endswith(".map")}
        require(notices.get("firmware") == expected_notice_inventory,
                "Notice firmware identities disagree with build inventory")
        notice_files = notices.get("files")
        require(type(notice_files) is dict and NOTICE_FILES <= set(notice_files), "Required license/notice missing from manifest")
        tree = build / "notices"
        found = {str(p.relative_to(tree)) for p in tree.rglob("*") if p.is_file() or p.is_symlink()}
        require(found == set(notice_files) | {"manifest.json"}, "Notice folder inventory differs from manifest")
        for relative, info in notice_files.items():
            require(type(info) is dict and valid_sha(info.get("sha256")), "Invalid notice hash: " + relative)
            source = regular(tree, relative)
            require(source.stat().st_size > 0 and sha(source) == info["sha256"], "Notice digest mismatch: " + relative)
            inputs[source] = info["sha256"]
        names = {"host": "HOST-" + case_id + ".uf2", "controller": "CONTROLLER-" + case_id + ".uf2",
                 "recorder": "RECORDER-measurement.uf2", "host_calibration": "HOST-CALIBRATION-probe.uf2"}
        manifest.update(source_commit=commit, case=case,
                        build_report={"source_path": str(build_report), "path": "build-report.json", "sha256": report_sha},
                        case_manifest={"source_path": str(case_manifest), "path": "cases.json", "sha256": cases_sha},
                        notices_manifest={"path": "notices/manifest.json", "sha256": notices_sha}, images={})

        def copy(source, relative, expected):
            copy_verified(source, output / relative, expected)
            manifest["files"][relative] = expected

        for role, target in roles.items():
            relative = "firmware/" + target + ".uf2"
            expected = firmware[relative]
            copy(build / relative, names[role], expected)
            manifest["images"][role] = dict(target=target, source_path=relative,
                                             path=names[role], sha256=expected)
        copy(build_report, "build-report.json", report_sha)
        copy(case_manifest, "cases.json", cases_sha)
        copy(notices_path, "notices/manifest.json", notices_sha)
        for relative, info in notice_files.items():
            copy(tree / relative, "notices/" + relative, info["sha256"])
        receipt = dict(schema="eeprom-bringup-flash-receipt-v1", verified=False,
                       purpose="Operator template only. No device has been accessed or flashed by this packager.",
                       case_id=case_id, source_commit=commit, actual_flash_performed=None,
                       actual_board_revision=None, actual_header=None, actual_bank_voltage_v=None,
                       operator=None, observed_at=None,
                       ports={role: None for role in ("host", "controller", "recorder", "probe")},
                       images={role: dict(expected_filename=info["path"], expected_sha256=info["sha256"],
                                         actual_board_identity=None, observed_banner=None, flash_observation=None)
                               for role, info in manifest["images"].items()})
        receipt_path = output / "flash-receipt-template.json"
        receipt_path.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
        manifest["files"][receipt_path.name] = sha(receipt_path)
        for source, expected in inputs.items():
            require(sha(source) == expected, "Input changed during packaging: " + str(source))
        manifest["source_inputs_sha256"] = {str(path): value for path, value in inputs.items()}
        manifest["notice_scope"] = "Complete eleven-target notice package, a superset of the four copied UF2 images."
        manifest["package_hashes_verified"], manifest["status"] = True, "complete"
    except Exception as exc:
        manifest["error"] = str(exc)
        raise
    finally:
        (output / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True, allow_nan=False) + "\n")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-report", type=Path, required=True)
    parser.add_argument("--case", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--case-manifest", type=Path, default=HERE / "cases.json")
    args = parser.parse_args()
    result = package_case(args.build_report, args.case, args.output, case_manifest=args.case_manifest)
    print(json.dumps(dict(status=result["status"], images=len(result["images"]),
                          output=str(args.output.resolve()), manifest_sha256=sha(args.output / "manifest.json"),
                          device_programmed=False)))


if __name__ == "__main__":
    main()
