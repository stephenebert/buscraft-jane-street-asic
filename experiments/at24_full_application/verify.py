#!/usr/bin/env python3
"""Separate saved-source/binary/chronology verification; does not import run.py."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[2]
SOCKET = "unix:///var/run/docker.sock"
FIXED = "62a13fb03b84ab618e6f2a26e36b90d2fcddfb83"
DRIVER = "drivers/eeprom/eeprom_at2x.c"
ARCHIVE_SHA = "dc4905e53f35b111c2e475a9fc015fe62cf13fb298adb2bc252eb804b7906b04"
OLD_SHA = "c57280992cf90c786409770d64fb432e02a785e0acf6b4b4e709f969fda39197"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fields(text):
    tokens = text.split()
    result = {}
    for token in tokens:
        key, value = token.split("=")
        require(key not in result, "Duplicate field")
        result[key] = value if key == "mode" else int(value)
    return result


def chronology(text, revision, mode):
    rows = text.splitlines()
    command = json.loads(rows[0])
    require(command[:3] == ["docker", "--host", SOCKET], "Nonlocal Docker command")
    require(command[command.index("--network") + 1] == "none", "Network enabled")
    entries = []
    for row in rows[1:]:
        if not row or row.startswith("*** Booting Zephyr OS version 2.3.99"):
            continue
        if row.startswith("TRANSFER "):
            entries.append(("transfer", fields(row[9:])))
        elif row.startswith("EVENT "):
            kind, values = row[6:].split(" ", 1)
            require(kind in {"timer", "worker_start", "worker_end", "commit"}, "Unknown event")
            entries.append((kind, fields(values)))
        elif row.startswith("RESULT "):
            entries.append(("result", fields(row[7:])))
        else:
            raise ValueError("Unrecognized application output")
    require(entries[-1][0] == "result", "Result must end output")
    require(sum(kind == "result" for kind, _ in entries) == 1, "One result required")
    transfers = [data for kind, data in entries if kind == "transfer"]
    result = entries[-1][1]
    require(transfers[0] == {"n": 1, "read": 0, "us": 0, "rc": 0,
                            "value": 202, "ready_us": 0 if mode == "instant" else 2000},
            "First write/ready deadline mismatch")
    require([x["n"] for x in transfers] == list(range(1, len(transfers) + 1)), "Transfer numbering")
    require(all(x["read"] == 1 for x in transfers[1:]), "Unexpected later write")
    expected_times = {
        "instant": [0], "busy": [0, 1100, 2200],
        "delayed": [0] if revision == "old" else [0, 5100],
        "stuck": [0, 1100, 2200, 3300] if revision == "old" else [0, 1100, 2200, 3300, 4400, 5500],
    }[mode]
    require([x["us"] for x in transfers[1:]] == expected_times, "Read chronology mismatch")
    succeeds = mode in {"instant", "busy"} or (mode == "delayed" and revision == "fixed")
    for index, transfer in enumerate(transfers[1:]):
        good = succeeds and index == len(transfers) - 2
        require(transfer == {"n": index + 2, "read": 1, "us": expected_times[index],
                             "rc": 0 if good else -5,
                             ("value" if good else "ready_us"): 202 if good else 2000},
                "Transfer value/status/deadline mismatch")
    observed_order = [kind for kind, _ in entries]
    if mode == "instant":
        expected_order = ["transfer", "transfer", "result"]
    elif mode == "busy":
        expected_order = ["transfer", "transfer", "transfer", "commit", "transfer", "result"]
    elif mode == "delayed":
        expected_order = ["transfer", "transfer", "timer", "worker_start", "worker_end"]
        if revision == "fixed": expected_order += ["commit", "transfer"]
        expected_order += ["result"]
        for kind, stamp in (("timer", 100), ("worker_start", 100), ("worker_end", 5100)):
            require([x for k, x in entries if k == kind] == [{"us": stamp, "uptime_ms": stamp // 1000}],
                    "Scheduler timing mismatch")
    else:
        expected_order = ["transfer"] * len(transfers) + ["result"]
    require(observed_order == expected_order, "Causal event order mismatch")
    if mode == "busy" or (mode == "delayed" and revision == "fixed"):
        commits = [x for k, x in entries if k == "commit"]
        require(commits == [{"ready_us": 2000, "observed_us": expected_times[-1]}], "Commit mismatch")
    finish = {"instant": 0, "busy": 2200, "delayed": 5100,
              "stuck": 4400 if revision == "old" else 5500}[mode]
    expected_result = {"mode": mode, "write_rc": 0, "read_rc": 0 if succeeds else -5,
                       "value": 202 if succeeds else 53, "transfers": len(transfers),
                       "read_attempts": len(transfers) - 1, "successful_reads": int(succeeds),
                       "us": finish, "uptime_ms": finish // 1000}
    require(result == expected_result, "Result inconsistent with actual callbacks")
    return {"events": len(entries), "transfers": len(transfers), "read_attempts": len(transfers) - 1,
            "result": result, "command": command}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--experiment", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args()
    run = args.experiment.resolve()
    output = args.output.resolve()
    require(ROOT / "build" in output.parents and ROOT / "build" in run.parents, "Use build paths")
    output.mkdir(parents=True, exist_ok=False)
    report_path = run / "report.json"
    report = json.loads(report_path.read_text())
    verified = {"status": "started", "report_path": str(report_path.relative_to(ROOT)),
                "report_sha256": digest(report_path), "verifier_sha256": digest(Path(__file__)),
                "limitations": ["Saved callback chronology is not an independently acquired I2C waveform.",
                                "This verifies declared single-byte pinned-driver requests, not general controller conformance.",
                                "The launcher production_modified field is declarative; production preservation is separately checked by the root task."]}
    try:
        require(report["status"] == "passed_full_kernel_application_gate", "Incomplete gate")
        require(len(report["cases"]) == 8, "Case count")
        for name, value in report["input_sha256"].items():
            require(digest(ROOT / name) == value, "Measured source changed: " + name)
        archive_path = run / "downloads/zephyr.tar.gz"
        require(digest(archive_path) == ARCHIVE_SHA, "Pinned upstream source archive mismatch")
        originals = {}
        with tarfile.open(archive_path, "r:gz") as archive:
            for member in archive.getmembers():
                if member.isfile():
                    relative = str(Path(member.name).relative_to("zephyr-" + FIXED))
                    originals[relative] = hashlib.sha256(archive.extractfile(member).read()).hexdigest()
        require(len(originals) == 12451, "Archive source count")
        verified["source_tree_files_per_revision"] = len(originals)
        for revision in ("old", "fixed"):
            for relative, original_hash in originals.items():
                expected = OLD_SHA if revision == "old" and relative == DRIVER else original_hash
                require(digest(run / "trees" / revision / relative) == expected,
                        "Upstream source changed: " + revision + "/" + relative)
        verified["upstream_sources_checked"] = len(originals) * 2
        verified["only_old_driver_differs"] = True
        (output / "upstream-source-sha256.json").write_text(json.dumps(originals, sort_keys=True) + "\n")
        verified["source_manifest_sha256"] = digest(output / "upstream-source-sha256.json")
        app_files = {}
        for source_name, expected in report["input_sha256"].items():
            if "/app/" in source_name:
                relative = source_name.split("/app/", 1)[1]
                require(digest(run / "app" / relative) == expected, "Copied application mismatch")
                app_files[relative] = expected
        verified["compiled_application_sha256"] = app_files
        verified["cases"] = []
        compared = 0
        for row in report["cases"]:
            revision, mode = row["revision"], row["mode"]
            log = run / f"{revision}-{mode}.log"
            require(digest(log) == row["log_sha256"], "Run log changed")
            observed = chronology(log.read_text(), revision, mode)
            expected = dict(row["observed"])
            expected.pop("scheduler_events_us", None)
            require(observed["result"] == expected, "Report/raw mismatch")
            command = observed.pop("command")
            require(command[command.index("--entrypoint") + 1] == f"/work/build-{revision}/zephyr/zephyr.exe", "Wrong executable")
            require(command[-1] == report["image_id"], "Wrong image")
            observed.update(revision=revision, mode=mode)
            verified["cases"].append(observed)
            if args.previous:
                previous = (args.previous / log.name).read_text().splitlines()[1:]
                require(log.read_text().splitlines()[1:] == previous, "Behavior changed from retained run")
                compared += 1
        require(len({(x["revision"], x["mode"]) for x in verified["cases"]}) == 8, "Duplicate/missing case")
        verified["previous_application_outputs_identical"] = compared
        docker = ["docker", "--host", SOCKET, "run", "--rm", "--network", "none", "--mount",
                  f"type=bind,src={run},dst=/work,readonly"]
        binary_artifacts = {}
        required_symbols = {"eeprom_at24_read", "eeprom_at24_write", "eeprom_at2x_read", "eeprom_at2x_write",
                            "z_impl_k_sleep", "z_impl_k_mutex_lock", "z_impl_k_timer_start", "arch_busy_wait"}
        for revision in ("old", "fixed"):
            base = run / ("build-" + revision)
            config = (base / "zephyr/.config").read_text().splitlines()
            for setting in ("CONFIG_SYS_CLOCK_HW_CYCLES_PER_SEC=1000000",
                            "CONFIG_SYS_CLOCK_TICKS_PER_SEC=10000",
                            "CONFIG_ARCH_HAS_CUSTOM_BUSY_WAIT=y",
                            "CONFIG_MAIN_THREAD_PRIORITY=2",
                            "CONFIG_EEPROM_AT24=y", "CONFIG_BOARD_NATIVE_POSIX_64BIT=y"):
                require(setting in config, "Required native time/kernel configuration missing")
            ninja = (base / "build.ninja").read_text()
            require(f"C_COMPILER__drivers__eeprom_ /work/trees/{revision}/{DRIVER} " in ninja,
                    "Full original driver missing from build graph")
            for lib in ("libdrivers__eeprom.a", "libkernel.a", "libdrivers__i2c.a", "app/libapp.a"):
                require(lib in ninja, "Missing linked library")
            paths = [base / "build.ninja", base / "CMakeCache.txt", base / "zephyr/.config",
                     base / "zephyr/zephyr.exe", base / "zephyr/zephyr.elf", base / "zephyr/zephyr.map",
                     base / "zephyr/drivers/eeprom/CMakeFiles/drivers__eeprom.dir/eeprom_at2x.c.obj",
                     base / "zephyr/drivers/i2c/CMakeFiles/drivers__i2c.dir/work/app/src/controller.c.obj",
                     base / "CMakeFiles/app.dir/src/main.c.obj",
                     base / "zephyr/kernel/CMakeFiles/kernel.dir/sched.c.obj",
                     base / "zephyr/kernel/CMakeFiles/kernel.dir/mutex.c.obj",
                     base / "zephyr/kernel/CMakeFiles/kernel.dir/timer.c.obj"]
            binary_artifacts.update({str(p.relative_to(run)): digest(p) for p in paths})
            require(digest(base / "zephyr/zephyr.exe") == digest(base / "zephyr/zephyr.elf"), "Executable mismatch")
            nm = subprocess.check_output(docker + ["--entrypoint", "nm", report["image_id"],
                f"/work/build-{revision}/zephyr/zephyr.elf"], text=True, timeout=30)
            (output / f"{revision}-symbols.txt").write_text(nm)
            symbols = {line.split()[-1] for line in nm.splitlines() if line.strip()}
            require(required_symbols <= symbols, "Missing real driver/kernel symbols")
        verified["binary_artifacts_sha256"] = binary_artifacts
        verified["required_symbols"] = sorted(required_symbols)
        text = (run / "fixed-delayed.log").read_text()
        corruptions = {
            "early_success": text.replace("read=1 us=5100 rc=0", "read=1 us=1000 rc=0"),
            "late_ready": text.replace("ready_us=2000", "ready_us=6000"),
            "missing_nack": "\n".join(line for line in text.splitlines() if "TRANSFER n=2 " not in line),
            "wrong_result": text.replace("read_attempts=2", "read_attempts=1"),
            "worker_too_short": text.replace("worker_end us=5100", "worker_end us=1100"),
            "duplicate_transfer": text.replace("RESULT ", "TRANSFER n=3 read=1 us=5100 rc=0 value=202\nRESULT "),
        }
        rejected = []
        for name, mutated in corruptions.items():
            require(mutated != text, "No-op mutation")
            try:
                chronology(mutated, "fixed", "delayed")
            except (ValueError, KeyError, IndexError):
                rejected.append(name)
            else:
                raise ValueError("Corruption accepted: " + name)
        verified["rejected_chronology_corruptions"] = rejected
        for name, expected in report["artifacts"].items():
            require(digest(run / name) == expected, "Original artifact changed")
        verified["status"] = "passed_source_binary_and_chronology_audit"
    except Exception as exc:
        verified["status"] = "failed"
        verified["error"] = repr(exc)
        raise
    finally:
        verified["audit_artifacts_sha256"] = {p.name: digest(p) for p in output.iterdir() if p.is_file()}
        (output / "audit.json").write_text(json.dumps(verified, indent=2) + "\n")
    print(json.dumps({k: verified[k] for k in ("status", "upstream_sources_checked", "previous_application_outputs_identical", "rejected_chronology_corruptions")}))


if __name__ == "__main__":
    main()
