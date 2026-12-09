#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Stage/run unchanged official CMOS5L prechecks for the pin-routing candidate.

Preparation can precede GDS completion. --execute refuses missing final GDS/LEF
and any previously started run. It never installs dependencies or uses networking.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[2]
TOP = "tt_um_stephen_ebert_flex"
CHECKS = ["KLayout pin label overlapping drawing", "KLayout SG13CMOS5L DRC",
          "KLayout zero area", "KLayout Checks", "Pin check", "Boundary check",
          "Layer check", "Cell name check", "Analog pin check"]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def discover_assets():
    for parent in (ROOT, *ROOT.parents):
        if (parent / "build/reset-precheck-environment-01/python-ready.json").is_file():
            return parent
    return None


def prepare(args):
    assets = args.assets or discover_assets()
    require(assets is not None, "cached native prerequisites unavailable; supply --assets")
    assets, output, physical = assets.resolve(), args.output.resolve(), args.physical_run.resolve()
    require(ROOT / "build" in output.parents and not output.exists(), "use a fresh output under build/")
    require((physical / "preparation.json").is_file(), "missing physical preparation")
    preparation = json.loads((physical / "preparation.json").read_text())
    require(preparation.get("schema") == "pin-routing-physical-preparation-v1",
            "not a pin-routing physical preparation")
    require(preparation["fresh_synthesis"] and not preparation["initial_state_imported"],
            "physical flow did not start from fresh synthesis")
    require(preparation.get("electrical_and_acceptance_limits_changed") is False,
            "candidate changed physical acceptance limits")
    preflight = json.loads((physical / "preflight.json").read_text())
    require(preflight.get("schema") == "pin-routing-physical-preflight-v1" and
            preflight.get("status") == "passed" and
            preflight.get("resolved_config_changes") == {},
            "pin-routing physical preflight did not pass unchanged constraints")
    config = json.loads((physical / "input/config.json").read_text())
    require(config["DESIGN_NAME"] == TOP and config["DIE_AREA"] == "0 0 1289.28 710.64",
            "unexpected physical top or die")
    environment = assets / "build/reset-precheck-environment-01"
    baseline = json.loads((environment / "baseline.json").read_text())
    for name, digest in baseline["tool_copy_sha256"].items():
        require(sha(environment / "tools" / name) == digest, "cached official source changed: " + name)
    docker = ["docker", "--host", "unix://" + str((Path.home() / ".docker/run/docker.sock").resolve())]
    image = json.loads(subprocess.check_output(docker + ["image", "inspect", args.image], text=True))[0]
    require(image["Architecture"] == "arm64", "wrong native prerequisite architecture")
    output.mkdir(parents=True)
    (output / "input/src").mkdir(parents=True)
    (output / "input/docs").mkdir()
    for name, digest in baseline["tool_copy_sha256"].items():
        destination = output / "tools" / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(environment / "tools" / name, destination)
        require(sha(destination) == digest, "checker copy differs")
    (output / "tools/precheck/reports").mkdir(exist_ok=True)
    shutil.copyfile(ROOT / "experiments/reset_precheck_qualification/verify_environment.py",
                    output / "verify_environment.py")
    shutil.copyfile(Path(__file__), output / "runner.py")
    snapshot_hashes = {}
    candidate_hashes = {Path(name).name: digest
                        for name, digest in preparation["candidate_rtl_sha256"].items()}
    for name in ("flex_core.v", "flex_loader.v", "flex_top.v"):
        source = physical / "input" / name
        require(sha(source) == candidate_hashes.get(name), "prepared candidate RTL differs")
        destination = output / "input/src" / name
        shutil.copyfile(source, destination)
        require(sha(source) == sha(destination), "RTL copy differs")
        snapshot_hashes[name] = sha(destination)
    shutil.copyfile(physical / "input/config.json", output / "input/src/config.json")
    ui = ["LOAD_REQUEST", "LOAD_COMMAND0", "LOAD_COMMAND1", "LOAD_ENGINE",
          "LOAD_NIBBLE0", "LOAD_NIBBLE1", "LOAD_NIBBLE2", "LOAD_NIBBLE3"]
    uo = ["LOAD_ACK", "READ_DATA0", "READ_DATA1", "READ_DATA2", "READ_DATA3",
          "SELECTED_RUNNING", "SELECTED_DONE_OR_PAUSED", "SELECTED_ERROR"]
    pins = {"ui[" + str(i) + "]": name for i, name in enumerate(ui)}
    pins.update({"uo[" + str(i) + "]": name for i, name in enumerate(uo)})
    pins.update({"uio[" + str(i) + "]": "CONFIGURABLE_PROTOCOL_PIN" + str(i)
                 for i in range(8)})
    # JSON is valid YAML; the unmodified checker uses yaml.safe_load.
    save(output / "input/info.yaml", {"project": {"title": "Protocol emulator pin-routing prototype",
        "author": "Stephen Ebert", "description": "Two engines with four logical pins each, eight shared inputs and exclusive output owners.",
        "language": "Verilog", "clock_hz": 20000000, "tiles": "6x4", "top_module": TOP,
        "source_files": ["flex_core.v", "flex_loader.v", "flex_top.v"]},
        "pinout": pins, "yaml_version": 6})
    (output / "input/docs/info.md").write_text(
        "# Isolated pin-routing prototype\n\nTwo independent 128-word engines each have four logical pins. "
        "Each logical pin can observe any of the eight shared physical protocol inputs. "
        "Exclusive output ownership permits at most one logical driver per physical protocol pin. "
        "The dedicated nibble loader uses the input-only pins and returns ACK and status on output-only pins. "
        "This metadata describes the experimental physical candidate; it does not replace the released submission.\n")
    shell = """#!/usr/bin/env bash
set -euo pipefail
export PDK=ihp-sg13cmos5l
export PDK_ROOT=/work/build/physical-closure-tools/pdk
export PATH="/work/build/official-precheck-local/runtime/bin:$PATH"
export PYTHONDONTWRITEBYTECODE=1
export GIT_OPTIONAL_LOCKS=0
unset PYTHONPATH NIX_PYTHONPATH
candidate_python=/work/build/reset-precheck-environment-01/venv/bin/python
"$candidate_python" /output/verify_environment.py /output
if [ "$1" = environment ]; then exit 0; fi
cd /output/tools/precheck
exec timeout --signal=KILL 180m "$candidate_python" precheck.py --gds /output/input/tt_um_stephen_ebert_flex.gds --tech ihp-sg13cmos5l
"""
    (output / "run-in-container.sh").write_text(shell)
    command = docker + ["run", "--rm", "--pull", "never", "--network", "none",
        "--mount", "type=bind,source=" + str(assets) + ",target=/work,readonly",
        "--mount", "type=bind,source=" + str(output) + ",target=/output",
        "--workdir", "/output", "--entrypoint", "bash", image["Id"], "/output/run-in-container.sh"]
    record = {"schema": "pin-routing-official-precheck-preparation-v1", "status": "prepared",
              "physical_run": str(physical), "physical_preparation_sha256": sha(physical / "preparation.json"),
              "config_sha256": sha(physical / "input/config.json"), "rtl_sha256": snapshot_hashes,
              "physical_image": preparation["image"],
              "preflight_sha256": sha(physical / "preflight.json"),
              "preflight_resolved_sha256": sha(physical / "preflight-resolved.json"),
              "image": image["Id"], "assets": str(assets), "command": command + ["precheck"],
              "environment_command": command + ["environment"], "official_tool_sha256": baseline["tool_copy_sha256"],
              "expected_checks": CHECKS, "metadata_sha256": sha(output / "input/info.yaml"),
              "execution_input_sha256": {name: sha(output / name) for name in
                  ("run-in-container.sh", "verify_environment.py", "input/src/config.json")},
              "runner_sha256": sha(output / "runner.py"), "network": "none", "precheck_started": False,
              "limits": ["Unmodified official checks and pinned native prerequisites; local ARM64 runtime differs from hosted x86-64.",
                         "Layout prechecks do not replace timing checks, gate replay or silicon tests."]}
    save(output / "preparation.json", record)
    save(output / "image-inspect.json", image)
    with (output / "environment.log").open("x") as stream:
        process = subprocess.run(record["environment_command"], stdout=stream, stderr=subprocess.STDOUT)
    require(process.returncode == 0, "native prerequisite verification failed; see environment.log")
    print(json.dumps({"status": "prepared", "output": str(output), "precheck_started": False}))


def execute(args):
    output = args.output.resolve()
    record = json.loads((output / "preparation.json").read_text())
    require(record.get("schema") == "pin-routing-official-precheck-preparation-v1",
            "not a pin-routing precheck preparation")
    require(sha(Path(__file__)) == sha(output / "runner.py") == record["runner_sha256"],
            "precheck runner changed since preparation")
    for name, digest in record["official_tool_sha256"].items():
        require(sha(output / "tools" / name) == digest, "official checker changed: " + name)
    for name, digest in record["execution_input_sha256"].items():
        require(sha(output / name) == digest, "precheck execution input changed: " + name)
    require(not (output / "precheck.log").exists(), "precheck already started; preserve it and prepare a new output")
    physical = Path(record["physical_run"])
    require(sha(physical / "preparation.json") == record["physical_preparation_sha256"], "physical preparation changed")
    require(sha(physical / "input/config.json") == record["config_sha256"], "physical constraints changed")
    require(sha(physical / "preflight.json") == record["preflight_sha256"] and
            sha(physical / "preflight-resolved.json") == record["preflight_resolved_sha256"],
            "physical preflight changed")
    completion = json.loads((physical / "completion.json").read_text())
    require(completion.get("status") == "passed" and completion.get("exit_code") == 0 and
            completion.get("image") == record["physical_image"] and
            completion.get("container_id"), "physical flow has not completed successfully")
    state = completion.get("state", {})
    require(state.get("Status") == "exited" and state.get("Running") is False and
            state.get("ExitCode") == 0 and state.get("OOMKilled") is False and
            not state.get("Error"), "physical container did not exit cleanly")
    resolved = physical / "runs/candidate/resolved.json"
    require(json.loads(resolved.read_text()) ==
            json.loads((physical / "preflight-resolved.json").read_text()),
            "executed physical configuration differs from preflight")
    for name, digest in record["rtl_sha256"].items():
        require(sha(physical / "input" / name) == sha(output / "input/src" / name) == digest,
                "physical source changed")
    require(sha(output / "input/info.yaml") == record["metadata_sha256"], "candidate metadata changed")
    originals = {}
    for kind in ("gds", "lef"):
        source = physical / "runs/candidate/final" / kind / (TOP + "." + kind)
        require(source.is_file() and source.stat().st_size, "final " + kind + " not yet available")
        originals[str(source)] = sha(source)
    # Require completed final exports, never an earlier intermediate GDS.
    require((physical / "runs/candidate/final/metrics.json").is_file(), "final metrics not available")
    physical_evidence = {}
    for source in (physical / "completion.json", physical / "preflight.json",
                   physical / "preflight-resolved.json", resolved,
                   physical / "runs/candidate/final/metrics.json"):
        digest = sha(source)
        destination = output / "physical-evidence" / source.name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        require(sha(destination) == digest, "physical receipt copy differs")
        physical_evidence[str(source)] = {"sha256": digest, "snapshot": str(destination)}
    for original in originals:
        destination = output / "input" / Path(original).name
        shutil.copyfile(original, destination)
        require(sha(destination) == originals[original], "physical output copy differs")
    report = {"schema": "pin-routing-official-precheck-result-v1", "status": "running",
              "started_unix": time.time(), "input_sha256": originals,
              "preparation_sha256": sha(output / "preparation.json"), "command": record["command"],
              "physical_evidence": physical_evidence,
              "limits": record["limits"]}
    save(output / "report.json", report)
    try:
        with (output / "precheck.log").open("x") as stream:
            process = subprocess.run(record["command"], stdout=stream, stderr=subprocess.STDOUT)
        report["returncode"] = process.returncode
        require(process.returncode == 0, "official precheck failed; see preserved precheck.log")
        tree = ET.parse(output / "tools/precheck/reports/results.xml")
        cases = tree.findall(".//testcase")
        require([item.get("name") for item in cases] == CHECKS, "missing or unexpected official checks")
        require(not tree.findall(".//error") and not tree.findall(".//failure") and not tree.findall(".//skipped"),
                "official check failure or skip")
        for original, digest in originals.items():
            require(sha(original) == sha(output / "input" / Path(original).name) == digest,
                    "candidate layout changed during precheck")
        for original, evidence in physical_evidence.items():
            require(sha(original) == sha(evidence["snapshot"]) == evidence["sha256"],
                    "physical evidence changed during precheck")
        for name, digest in record["official_tool_sha256"].items():
            require(sha(output / "tools" / name) == digest, "official checker changed: " + name)
        for name, digest in record["execution_input_sha256"].items():
            require(sha(output / name) == digest, "precheck execution input changed: " + name)
        require(sha(output / "input/info.yaml") == record["metadata_sha256"] and
                sha(physical / "input/config.json") == record["config_sha256"] and
                sha(Path(__file__)) == sha(output / "runner.py") == record["runner_sha256"],
                "precheck metadata, constraints or runner changed during execution")
        for name, digest in record["rtl_sha256"].items():
            require(sha(physical / "input" / name) == sha(output / "input/src" / name) == digest,
                    "candidate RTL changed during precheck")
        report.update(status="passed", checks=[{"name": item.get("name"), "seconds": item.get("time")} for item in cases],
                      environment=json.loads((output / "environment.json").read_text()),
                      artifacts={str(path.relative_to(output)): sha(path) for path in sorted(output.rglob("*"))
                                 if path.is_file() and path.name != "report.json"})
    except Exception as error:
        report.update(status="failed", error=str(error))
        raise
    finally:
        report["finished_unix"] = time.time()
        save(output / "report.json", report)
    print(json.dumps({"status": report["status"], "checks": len(report["checks"]), "output": str(output)}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path)
    parser.add_argument("--physical-run", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--image", default="protocol-emulator-precheck:cached-20261009")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    if args.execute:
        execute(args)
    else:
        require(args.physical_run is not None, "preparation requires --physical-run")
        prepare(args)
