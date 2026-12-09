#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Replay the unchanged bounded core fixture and three source-copy controls."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def executable(value):
    found = shutil.which(value)
    require(found, "Required executable unavailable: " + value)
    return Path(found).absolute()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--iverilog", default="iverilog")
    parser.add_argument("--vvp", default="vvp")
    args = parser.parse_args()
    compiler, runtime = executable(args.iverilog), executable(args.vvp)
    output = args.output.resolve()
    require(not output.exists(), "Output exists; choose a new directory")
    manifest = json.loads((HERE / "fixtures.json").read_text())
    sources = {ROOT / "src/flex_core.v": manifest["core_sha256"]}
    sources.update({HERE / name: value for name, value in manifest["fixture_sha256"].items()})
    for path, expected in sources.items():
        require(sha(path) == expected, "Frozen input differs: " + str(path))
    sources[HERE / "fixtures.json"] = sha(HERE / "fixtures.json")
    sources[Path(__file__).resolve()] = sha(Path(__file__).resolve())
    output.mkdir(parents=True)
    report = dict(schema="buscraft-bounded-core-replay-v1", status="incomplete",
                  hardware_baseline=manifest["frozen_hardware_baseline"],
                  source_sha256={str(p.relative_to(ROOT)): h for p, h in sources.items()},
                  tools={str(p): sha(p) for p in (compiler, runtime)},
                  transitions=524288, runs=[], limitations=manifest["limits"])

    def save():
        (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")

    save()
    try:
        snapshots = {}
        for path, expected in sources.items():
            destination = output / "source" / path.relative_to(ROOT)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, destination)
            require(sha(destination) == expected, "Snapshot differs: " + str(path))
            snapshots[path] = destination
        fixture = snapshots[HERE / "core_transition_tb.v"]
        for name in ("baseline", "mutant-fault-drive", "mutant-jpin-upper", "mutant-rx-reverse"):
            core = ROOT / "src/flex_core.v" if name == "baseline" else HERE / (name + ".v")
            binary = output / (name + ".vvp")
            command = [str(compiler), "-g2012", "-s", "core_transition_tb", "-o", str(binary),
                       str(snapshots[core]), str(fixture)]
            compiled = subprocess.run(command, capture_output=True, text=True, timeout=60)
            compile_log = output / (name + "-compile.log")
            compile_log.write_text(compiled.stdout + compiled.stderr)
            require(compiled.returncode == 0, "Compile failure is not a rejected control: " + name)
            command_run = [str(runtime), str(binary)]
            executed = subprocess.run(command_run, capture_output=True, text=True, timeout=120)
            log = output / (name + ".log")
            text = executed.stdout + executed.stderr
            log.write_text(text)
            accepted = (executed.returncode == 0 and
                        "PASS exhaustive instruction transition cases 524288" in text
                        if name == "baseline" else
                        executed.returncode != 0 and "transition mismatch" in text)
            report["runs"].append(dict(name=name, command=command, run_command=command_run,
                                       returncode=executed.returncode, accepted=accepted,
                                       compile_log_sha256=sha(compile_log), log_sha256=sha(log),
                                       executable_sha256=sha(binary)))
            save()
            require(accepted, "Unexpected simulation result: " + name)
        for path, expected in sources.items():
            require(sha(path) == sha(snapshots[path]) == expected, "Input changed during replay")
        report.update(status="passed", sources_unchanged=True)
        save()
        print("PASS: 524288 transitions and three rejected controls; " + str(output / "report.json"))
        return 0
    except Exception as error:
        report.update(status="failed", error=str(error))
        save()
        raise


if __name__ == "__main__":
    sys.exit(main())
