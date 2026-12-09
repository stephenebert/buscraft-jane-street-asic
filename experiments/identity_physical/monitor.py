#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Durable one-shot collector/auditor/precheck runner for an already active CAD job.

Never launches or restarts CAD. Requires a new monitor directory. Records each
step before starting it, takes an exclusive lock, and stops on any failed guard
or check. A partial monitor is inspected manually rather than automatically retried.
"""
import argparse
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import run as screen

ROOT = screen.ROOT
read, sha, require = screen.read, screen.sha, screen.require


def now():
    return datetime.now(timezone.utc).isoformat()


def monitor(args):
    output, physical, audit, precheck = (getattr(args, key).resolve() for key in
                                        ("output", "physical", "audit", "precheck"))
    require(ROOT / "build" in output.parents and not output.exists(), "monitor requires a new build directory")
    require(not audit.exists(), "audit already exists; never retry automatically")
    require(not (precheck / "precheck.log").exists(), "precheck already started; never retry automatically")
    prepared, launched = read(physical / "preparation.json"), read(physical / "process.json")
    require(prepared["schema"] == "buscraft-identity-full-preparation-v1" and
            launched["returncode"] == 0, "not an active prepared identity flow")
    cid = launched["stdout"].strip()
    commands = {
        "wait": prepared["docker"] + ["wait", cid],
        "collect": [sys.executable, str(ROOT / "experiments/identity_physical/full.py"), "collect", "--output", str(physical)],
        "audit": [sys.executable, str(ROOT / "experiments/identity_physical/full_audit.py"), "--physical", str(physical), "--output", str(audit)],
        "precheck": [sys.executable, str(ROOT / "experiments/identity_physical/precheck.py"), "--output", str(precheck), "--execute"],
    }
    scripts = [Path(__file__), ROOT / "experiments/identity_physical/run.py",
               ROOT / "experiments/identity_physical/full.py", ROOT / "experiments/identity_physical/full_audit.py",
               ROOT / "experiments/identity_physical/precheck.py", ROOT / "tools/check_physical_reports.py",
               ROOT / "experiments/hardware_physical/audit.py"]
    script_hashes = {str(path): sha(path) for path in scripts}
    output.mkdir(parents=True)
    with (output / "monitor.lock").open("x") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        record = {"schema": "buscraft-identity-one-shot-monitor-v1", "status": "running", "pid": os.getpid(),
            "started_utc": now(), "container_id": cid, "physical": str(physical), "audit": str(audit),
            "precheck": str(precheck), "commands": commands, "script_sha256": script_hashes,
            "steps": [], "automatic_retries": False, "cad_launched_by_monitor": False}
        def checkpoint():
            temporary = output / "monitor.json.tmp"
            temporary.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
            temporary.replace(output / "monitor.json")
        def guard():
            for path, digest in script_hashes.items():
                require(sha(path) == digest, "monitor/checker source changed: " + path)
            for name, digest in prepared["candidate_rtl_sha256"].items():
                require(sha(ROOT / name) == sha(physical / "input" / Path(name).name) == digest,
                        "candidate RTL changed: " + name)
            for name, digest in read(physical / "input-sha256.json").items():
                require(sha(physical / "input" / name) == digest, "prepared input changed: " + name)
            require(screen.main_identity(Path(prepared["main"])) == read(physical / "main-before.json"),
                    "production main changed")
        checkpoint()
        try:
            for label, command in commands.items():
                guard()
                if label == "audit":
                    require(read(physical / "completion.json")["status"] == "passed", "CAD failed; inspect retained completion")
                if label == "precheck":
                    require(read(audit / "report.json")["status"] == "passed", "independent audit failed; no automatic continuation")
                step = {"label": label, "status": "running", "started_utc": now(), "command": command,
                        "log": str(output / (label + ".log"))}
                record["steps"].append(step)
                checkpoint()
                print(label + " started", flush=True)
                with Path(step["log"]).open("x") as log:
                    process = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                               stdin=subprocess.DEVNULL)
                    step["pid"] = process.pid
                    checkpoint()
                    returncode = process.wait()
                step.update(status="passed" if returncode == 0 else "failed", returncode=returncode,
                            finished_utc=now(), log_sha256=sha(step["log"]))
                checkpoint()
                print(label + " finished " + str(returncode), flush=True)
                require(returncode == 0, label + " command failed")
                # Docker wait exits zero even when the container exits nonzero;
                # collect that failure before the audit guard stops the monitor.
                if label == "wait":
                    step["container_exit_code"] = int(Path(step["log"]).read_text().strip())
                    checkpoint()
            guard()
            require(read(precheck / "report.json")["status"] == "passed", "official precheck failed")
            record["status"] = "passed"
        except BaseException as error:
            record.update(status="failed", error=repr(error))
            raise
        finally:
            record["finished_utc"] = now()
            checkpoint()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("physical", "audit", "precheck", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    monitor(parser.parse_args())
