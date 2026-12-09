#!/usr/bin/env python3
"""Bounded full-kernel AT24 baseline; never overwrites an evidence directory."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
FIXED = "62a13fb03b84ab618e6f2a26e36b90d2fcddfb83"
OLD = "41279af8a416e45b26a08550a3fe882d4aabba5a"
DRIVER = "drivers/eeprom/eeprom_at2x.c"
HASHES = {"old": "c57280992cf90c786409770d64fb432e02a785e0acf6b4b4e709f969fda39197",
          "fixed": "b71966010a9aec3865c13943a5b6f31d18fcbf1aaf46b193182cbcd97318da0f"}
BASE = "protocol-emulator-reviewer:ece77901fe1f-arm64"
BASE_ID = "sha256:2fbd68977bceccd743a0b95d69bd5724f2841938afe0c20fb9c6ffbaf9f6c003"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_command(args, log, timeout=300, env=None):
    with log.open("w") as stream:
        stream.write(json.dumps(args) + "\n")
        stream.flush()
        p = subprocess.run(args, stdout=stream, stderr=subprocess.STDOUT,
                           timeout=timeout, env=env)
    if p.returncode:
        raise RuntimeError(f"Command exit {p.returncode}: {log}")


def fetch(url, path):
    with urllib.request.urlopen(url, timeout=60) as response:
        data = response.read()
    path.write_bytes(data)
    return {"url": url, "sha256": sha(path), "bytes": len(data)}


def assess(label, mode, content):
    rows = re.findall(r"^RESULT (.*)$", content, re.M)
    if len(rows) != 1 or "INVALID" in content:
        raise AssertionError("Missing/invalid application result")
    values = dict(re.findall(r"(\w+)=(-?\w+)", rows[0]))
    result = {key: value if key == "mode" else int(value)
              for key, value in values.items()}
    if result["mode"] != mode or result["write_rc"] != 0:
        raise AssertionError("Mode/write mismatch")
    success = mode in ("instant", "busy") or (mode == "delayed" and label == "fixed")
    if success:
        assert result["read_rc"] == 0 and result["value"] == 0xca
        assert result["successful_reads"] == 1
    else:
        assert result["read_rc"] == -5 and result["value"] == 0x35
        assert result["successful_reads"] == 0
    assert result["us"] < 15000
    if mode == "instant":
        assert result["read_attempts"] == 1
    if mode == "busy":
        assert result["read_attempts"] > 1 and result["us"] >= 2000
    if mode == "delayed":
        times = {}
        for kind in ("timer", "worker_start", "worker_end"):
            found = re.findall(rf"^EVENT {kind} us=(\d+) uptime_ms=(\d+)$", content, re.M)
            assert len(found) == 1
            times[kind] = int(found[0][0])
        assert times["timer"] == times["worker_start"]
        assert 0 < times["worker_start"] < 1000
        assert times["worker_end"] - times["worker_start"] == 5000
        assert times["worker_end"] > 4000
        assert result["read_attempts"] == (1 if label == "old" else 2)
        assert result["us"] >= times["worker_end"]
        result["scheduler_events_us"] = times
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    parser.add_argument("--docker-host", default="unix:///var/run/docker.sock")
    parser.add_argument("--source-cache", type=Path)
    args = parser.parse_args()
    output = (ROOT / args.output).resolve()
    if ROOT / "build" not in output.parents:
        parser.error("Output must be a new directory below build/")
    output.mkdir(parents=True, exist_ok=False)
    initial = {str(p.relative_to(ROOT)): sha(p) for p in HERE.rglob("*") if p.is_file()}
    report = {"status": "started", "input_sha256": initial,
              "fixed_revision": FIXED, "old_revision": OLD, "base_image": BASE_ID,
              "cases": [], "downloads": {}, "production_modified": False}
    docker = ["docker", "--host", args.docker_host]
    started = time.monotonic()
    try:
        actual = subprocess.check_output(docker + ["image", "inspect", BASE, "--format", "{{.Id}}"], text=True).strip()
        assert actual == BASE_ID, "Base image changed"
        source = output / "downloads"
        source.mkdir()
        files = {
            "zephyr.tar.gz": f"https://codeload.github.com/zephyrproject-rtos/zephyr/tar.gz/{FIXED}",
            "old.c": f"https://raw.githubusercontent.com/zephyrproject-rtos/zephyr/{OLD}/{DRIVER}",
            "commit.json": f"https://api.github.com/repos/zephyrproject-rtos/zephyr/commits/{FIXED}",
        }
        for filename, url in files.items():
            if args.source_cache:
                original = args.source_cache.resolve() / filename
                shutil.copyfile(original, source / filename)
                report["downloads"][filename] = {"url": url, "sha256": sha(source / filename), "copied_from": str(original)}
            else:
                report["downloads"][filename] = fetch(url, source / filename)
        commit = json.loads((source / "commit.json").read_text())
        assert commit["sha"] == FIXED and [p["sha"] for p in commit["parents"]] == [OLD]
        assert [f["filename"] for f in commit["files"]] == [DRIVER]
        assert sha(source / "old.c") == HASHES["old"]
        trees = output / "trees"
        trees.mkdir()
        with tarfile.open(source / "zephyr.tar.gz", "r:gz") as archive:
            for member in archive.getmembers():
                target = (trees / member.name).resolve()
                if trees.resolve() not in target.parents:
                    raise ValueError("Unsafe archive path")
                if member.islnk() or member.issym():
                    raise ValueError("Unexpected source archive link")
            archive.extractall(trees)
        base_tree = trees / ("zephyr-" + FIXED)
        assert sha(base_tree / DRIVER) == HASHES["fixed"]
        report["complete_tree_files"] = sum(p.is_file() for p in base_tree.rglob("*"))
        report["source_tree_sha256"] = hashlib.sha256("\n".join(
            f"{sha(p)}  {p.relative_to(base_tree)}" for p in sorted(base_tree.rglob("*")) if p.is_file()).encode()).hexdigest()
        for label in ("old", "fixed"):
            tree = trees / label
            shutil.copytree(base_tree, tree)
            if label == "old": shutil.copyfile(source / "old.c", tree / DRIVER)
            assert sha(tree / DRIVER) == HASHES[label]
        run_command(docker + ["build", "--iidfile", str(output / "image.id"), "-f", str(HERE / "Dockerfile"), str(HERE)], output / "image-build.log", 900)
        image_id = (output / "image.id").read_text().strip()
        report["image_id"] = image_id
        app = output / "app"
        shutil.copytree(HERE / "app", app)
        for label in ("old", "fixed"):
            mount = ["--mount", f"type=bind,src={output},dst=/work"]
            tree = f"/work/trees/{label}"
            build = f"/work/build-{label}"
            environment = ["-e", "ZEPHYR_BASE=" + tree, "-e", "ZEPHYR_TOOLCHAIN_VARIANT=host"]
            run_command(docker + ["run", "--rm", "--network", "none", *mount, *environment,
                "--entrypoint", "cmake", image_id, "-G", "Ninja", "-S", "/work/app", "-B", build,
                "-DBOARD=native_posix_64"], output / f"{label}-configure.log", 180)
            run_command(docker + ["run", "--rm", "--network", "none", *mount, *environment,
                "--entrypoint", "cmake", image_id, "--build", build, "-j", "4"], output / f"{label}-build.log", 300)
            assert sha(trees / label / DRIVER) == HASHES[label]
            for mode in ("instant", "busy", "delayed", "stuck"):
                log = output / f"{label}-{mode}.log"
                run_command(docker + ["run", "--rm", "--network", "none", *mount, "-e", "AT24_CASE=" + mode,
                    "--entrypoint", build + "/zephyr/zephyr.exe", image_id], log, 45)
                result = assess(label, mode, log.read_text())
                report["cases"].append({"revision": label, "mode": mode, "observed": result, "log_sha256": sha(log)})
                print(json.dumps(report["cases"][-1]), flush=True)
        assert initial == {str(p.relative_to(ROOT)): sha(p) for p in HERE.rglob("*") if p.is_file()}
        report["input_sources_unchanged"] = True
        report["driver_sources_unchanged"] = all(sha(trees / label / DRIVER) == HASHES[label] for label in HASHES)
        report["status"] = "passed_full_kernel_application_gate"
    except Exception as exc:
        report["status"] = "failed"
        report["error"] = repr(exc)
        raise
    finally:
        report["elapsed_seconds"] = time.monotonic() - started
        report["artifacts"] = {str(p.relative_to(output)): sha(p) for p in output.glob("*.log")}
        (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
