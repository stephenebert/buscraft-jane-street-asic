#!/usr/bin/env python3
"""Synthesis-only diagnostic: retain reset synchronizer intent as scalar nets.

Never replaces or changes the exact candidate undergoing full qualification.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[2]
IMAGE = "sha256:d109140b8f17fc54f4fca998beb8124f4949404ec52e339eebd2250854a18b5a"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference-output", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    reference, output = args.reference_output.resolve(), args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    shutil.copytree(reference / "input", output / "input")
    top = output / "input/project.v"
    assert sha(top) == "d761b29cf37bff2ba279a21dd6c356adc9a19d249278ea2dc0afb794e704904c"
    original = top.read_text()
    edits = {
        '(* async_reg = "true" *) reg [1:0] reset_release;':
        '(* async_reg = "true" *) reg reset_release_meta, reset_release_sync;',
        "if (!rst_n) reset_release <= 2'b00;\n        else reset_release <= {reset_release[0], 1'b1};":
        "if (!rst_n) begin\n            reset_release_meta <= 1'b0;\n            reset_release_sync <= 1'b0;\n        end else begin\n            reset_release_meta <= 1'b1;\n            reset_release_sync <= reset_release_meta;\n        end",
        "wire qualified_rst_n = rst_n && reset_release[1];":
        "wire qualified_rst_n = rst_n && reset_release_sync;",
    }
    changed = original
    for before, after in edits.items():
        assert changed.count(before) == 1
        changed = changed.replace(before, after)
    top.write_text(changed)
    command = ["docker", "run", "--network", "none", "--name", output.name,
               "--mount", f"type=bind,source={ROOT},target=/work,readonly",
               "--mount", f"type=bind,source={output},target=/output",
               "--mount", f"type=bind,source={output / 'input'},target=/input,readonly",
               "--workdir", "/output", "--entrypoint", "bash", IMAGE, "-lc",
               "exec python3 -m librelane --manual-pdk --pdk-root /work/build/physical-closure-tools/pdk --pdk ihp-sg13cmos5l --design-dir /output --run-tag scalar-probe --jobs 2 --to Yosys.Synthesis --condensed /input/config.json"]
    report = dict(scope="Synthesis-only scalar-attribute preservation diagnostic, not full qualification",
                  status="incomplete", candidate_promoted=False, image=IMAGE, command=command,
                  input_sha256={str(p.relative_to(output)): sha(p) for p in (output / "input").iterdir()})
    (output / "probe.json").write_text(json.dumps(report, indent=2) + "\n")
    with (output / "synthesis.log").open("x") as log:
        result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT)
    report["returncode"] = result.returncode
    if result.returncode == 0:
        netlist = output / "runs/scalar-probe/06-yosys-synthesis/tt_um_stephen_ebert_protocol.nl.v.json"
        module = json.loads(netlist.read_text())["modules"]["tt_um_stephen_ebert_protocol"]
        report["nets"] = {name: module["netnames"][name] for name in ("reset_release_meta", "reset_release_sync")}
        report["async_reg_preserved"] = all(item["attributes"].get("async_reg") == "true" for item in report["nets"].values())
        report["mapped_json_sha256"] = sha(netlist)
    report["log_sha256"] = sha(output / "synthesis.log")
    report["status"] = "passed" if result.returncode == 0 and report["async_reg_preserved"] else "failed"
    (output / "probe.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: report[k] for k in ("status", "returncode", "async_reg_preserved")}, indent=2))
    raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
