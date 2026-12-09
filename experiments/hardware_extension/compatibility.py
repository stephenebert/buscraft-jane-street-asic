#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare legacy core behavior against the isolated accumulator extension.

Finite differential testing, not formal or exhaustive reachable-state proof.
All inputs are applied through ports. Every old 16-bit encoding is exercised
at four reachable seed states, except the 772 deliberately assigned new words.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
BASELINE = "39baefd6d366a2acd9d109141b951e8599530738"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def execute(argv, log):
    result = subprocess.run([str(x) for x in argv], text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    log.write_text(result.stdout)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--tools", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        parser.error("choose a fresh output directory; existing observations are retained")
    output.mkdir(parents=True)
    source = output / "source"
    source.mkdir()
    paths = {
        "baseline.v": ROOT / "src/flex_core.v",
        "candidate.v": ROOT / "experiments/hardware_extension/rtl/flex_core.v",
        "testbench.v": Path(__file__).with_name("compatibility_tb.v"),
        "runner.py": Path(__file__),
    }
    original = {name: sha(path) for name, path in paths.items()}
    tools = args.tools.resolve()
    tool_paths = {name: tools / name for name in ("iverilog", "vvp")}
    for name in ("iverilog", "vvp"):
        binary = tools.parent / "libexec" / name
        if binary.is_file():
            tool_paths["libexec/" + name] = binary
    commands = []
    snapshots = {}
    tool_hashes = {}
    report = {
        "schema": "buscraft-accumulator-legacy-compatibility-v1",
        "status": "running",
        "baseline_commit": BASELINE,
        "source_hashes": {str(paths[name].relative_to(ROOT)): digest for name, digest in original.items()},
        "limits": ["Finite differential testing, not formal equivalence.",
                   "Four reachable seed states do not enumerate every reachable state.",
                   "Core-level cycle checks, not board, routed timing or electrical validation.",
                   "772 new encodings intentionally change formerly invalid behavior."],
    }
    try:
        frozen_bytes = subprocess.check_output(
            ["git", "show", BASELINE + ":src/flex_core.v"], cwd=ROOT)
        frozen_hash = hashlib.sha256(frozen_bytes).hexdigest()
        if frozen_hash != original["baseline.v"]:
            raise RuntimeError("baseline source differs from the frozen Git revision")
        report["baseline_verified_against_git"] = True
        report["baseline_sha256"] = frozen_hash
        for name, path in paths.items():
            copied = source / name
            copied.write_bytes(path.read_bytes())
            if sha(copied) != original[name] or sha(path) != original[name]:
                raise RuntimeError("source changed while snapshotting: " + name)
            snapshots[name] = original[name]
        baseline = (source / "baseline.v").read_text()
        if baseline.count("module flex_core (") != 1:
            raise RuntimeError("unexpected baseline module declaration")
        renamed = source / "frozen_core.v"
        renamed.write_text(baseline.replace("module flex_core (", "module frozen_core (", 1))
        snapshots[renamed.name] = sha(renamed)
        tool_hashes = {name: sha(path) for name, path in tool_paths.items()}
        for label in ("candidate", "broken_out_control"):
            candidate = source / "candidate.v"
            if label == "broken_out_control":
                contents = candidate.read_text()
                needle = "else pins <= instruction[3:0];"
                if contents.count(needle) != 1:
                    raise RuntimeError("OUT mutation target is absent or ambiguous")
                candidate = source / "broken_out_control.v"
                candidate.write_text(contents.replace(needle, "else pins <= instruction[3:0] ^ 4'b0001;", 1))
                snapshots[candidate.name] = sha(candidate)
            executable = output / (label + ".vvp")
            command = [tools / "iverilog", "-g2012", "-s", "compatibility_tb", "-o", executable,
                       source / "frozen_core.v", candidate, source / "testbench.v"]
            commands.append([str(x) for x in command])
            compiled = execute(command, output / (label + "-compile.log"))
            if compiled.returncode:
                raise RuntimeError(label + " compile failed")
            command = [tools / "vvp", executable]
            commands.append([str(x) for x in command])
            simulated = execute(command, output / (label + ".log"))
            if label == "candidate":
                match = re.search(r"RESULT decoder_cases=(\d+) randomized_programs=(\d+) boundary_controls=(\d+) compared_cycles=(\d+)", simulated.stdout)
                if simulated.returncode or not match:
                    raise RuntimeError("candidate compatibility failed")
                counts = tuple(map(int, match.groups()))
                if counts[:3] != (259056, 256, 5):
                    raise RuntimeError("unexpected compatibility coverage")
                report.update(decoder_cases=counts[0], randomized_programs=counts[1],
                              boundary_controls=counts[2], compared_cycles=counts[3],
                              old_encodings_per_seed=64764, seed_states=4)
            elif simulated.returncode == 0 or "MISMATCH public" not in simulated.stdout:
                raise RuntimeError("broken-OUT control did not trigger public divergence")
            else:
                report["negative_control"] = {"name": label, "detected": True,
                                              "returncode": simulated.returncode}
        for name, path in paths.items():
            if sha(path) != original[name] or sha(source / name) != original[name]:
                raise RuntimeError("source changed during test: " + name)
        for name, digest in snapshots.items():
            if sha(source / name) != digest:
                raise RuntimeError("snapshot changed during test: " + name)
        for name, path in tool_paths.items():
            if sha(path) != tool_hashes[name]:
                raise RuntimeError("tool changed during test: " + name)
        report.update(status="pass", inputs_unchanged=True, tools_unchanged=True)
    except Exception as error:
        report.update(status="fail", error=str(error))
    report.update(completed_at_utc=datetime.now(timezone.utc).isoformat(), commands=commands,
                  tool_hashes=tool_hashes,
                  tool_paths={name: str(path) for name, path in tool_paths.items()},
                  snapshot_hashes_before_execution=snapshots,
                  evidence_hashes={str(p.relative_to(output)): sha(p) for p in sorted(output.rglob("*")) if p.is_file()})
    (output / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps({key: value for key, value in report.items() if key not in ("commands", "evidence_hashes", "source_hashes")}, indent=2))
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
