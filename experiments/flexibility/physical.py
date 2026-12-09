#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Prepare and validate an isolated full CMOS5L flow; never start hardening.

Uses cached official LibreLane and PDK assets and retained official merged
configuration. Changes are the top/RTL, explicit four-thread execution,
diagnosed 100 um clock-buffer spacing and post-route timing repair with a
0.15 ns hold guard margin. Clock, die, electrical limits and acceptance checks
remain unchanged. The printed launch command requires a separate deliberate
invocation after functional checks.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import glob
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys


ROOT = (Path("/output") if sys.argv[1:] == ["--container-preflight"]
        else Path(__file__).resolve().parents[2])
IMAGE = "sha256:d109140b8f17fc54f4fca998beb8124f4949404ec52e339eebd2250854a18b5a"
TT_REVISION = "f6bf5c587fba4a4a8abd4c0a03234fccfbf6e61e"
PDK_REVISION = "2bbec755dc67ca3db0261c3d6163e15735d66710"
OPENROAD_REVISION = "dcf36133a369abc8f3c5e5738cd4d82e4903c0e0"
OPENROAD_THREADS = 4
CTS_DISTANCE_BETWEEN_BUFFERS = 100
GRT_RESIZER_HOLD_SLACK_MARGIN = 0.15
TOP = "tt_um_stephen_ebert_flex"
RTL = ["flex_core.v", "flex_loader.v", "flex_top.v"]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def discover_assets():
    for parent in (ROOT, *ROOT.parents):
        if (parent / "build/physical-closure-tools/pdk").is_dir():
            return parent
    return None


def preflight():
    # Executed inside the pinned image, solely loading/validating configuration.
    import inspect
    import librelane
    from librelane.config import Config
    from librelane.flows import Flow
    from librelane.steps.openroad import OpenROADStep, ResizerStep, ResizerTimingPostGRT

    output = Path("/output")
    config_path = "/input/config.json"
    meta = Config.get_meta(config_path)
    flow = Flow.factory.get(meta.flow).Substitute(meta.substituting_steps)
    resolved, _ = Config.load(config_path, flow.get_all_config_variables(flow),
                              pdk_root="/assets/pdk", pdk="ihp-sg13cmos5l", design_dir="/output")
    new = json.loads(resolved.dumps())
    old = json.loads(Path("/input/official-resolved.json").read_text())
    runner_root = "/home/runner/work/protocol-emulator-asic/protocol-emulator-asic"
    scripts = str(Path(librelane.__file__).parent / "scripts")

    def relocate(value):
        if isinstance(value, dict):
            return {key: relocate(item) for key, item in value.items()}
        if isinstance(value, list):
            return [relocate(item) for item in value]
        if isinstance(value, str):
            if value == runner_root + "/src":
                return "/output"
            value = value.replace(runner_root + "/src/", "/input/")
            value = value.replace(runner_root + "/tt/", "/assets/tt/")
            value = value.replace("/home/runner/pdk", "/assets/pdk")
            return re.sub(r"/nix/store/[^/]+/lib/python[^/]+/site-packages/librelane/scripts", scripts, value)
        return value

    old = relocate(old)
    changes = {key: {"before": old.get(key), "after": new.get(key)}
               for key in set(old) | set(new) if old.get(key) != new.get(key)}
    allowed = {"DESIGN_NAME", "VERILOG_FILES", "OPENROAD_THREADS",
               "CTS_DISTANCE_BETWEEN_BUFFERS", "RUN_POST_GRT_RESIZER_TIMING",
               "GRT_RESIZER_HOLD_SLACK_MARGIN"}
    unexpected = {key: value for key, value in changes.items() if key not in allowed}
    steps = [step.id for step in flow.Steps]
    version = subprocess.check_output(["python3", "-m", "librelane", "--version"], text=True).strip()
    openroad = subprocess.check_output(["openroad", "-version"], text=True).strip()
    files = {}

    def collect_files(value):
        if isinstance(value, dict):
            for item in value.values():
                collect_files(item)
        elif isinstance(value, list):
            for item in value:
                collect_files(item)
        elif isinstance(value, str) and value.startswith("/"):
            for match in glob.glob(value):
                path = Path(match)
                if path.is_file():
                    files[str(path)] = sha(path)

    collect_files(new)
    errors = []
    if unexpected:
        errors.append("Unexpected physical configuration changes")
    if len(steps) != 80 or steps[steps.index("OpenROAD.RepairAntennas") + 1] != "OpenROAD.RepairDesignPostGRT":
        errors.append("Changed flow steps")
    if new["CLOCK_PERIOD"] != 50 or new["GRT_DESIGN_REPAIR_MAX_WIRE_LENGTH"] != 250:
        errors.append("Changed clock or route repair constraints")
    if new["DIE_AREA"] != [0, 0, 1289.28, 710.64]:
        errors.append("Changed official 6x4 die")
    if new["DESIGN_NAME"] != TOP or new["VERILOG_FILES"] != ["/input/" + name for name in RTL]:
        errors.append("Candidate source selection changed")
    if new["OPENROAD_THREADS"] != OPENROAD_THREADS or old["OPENROAD_THREADS"] is not None:
        errors.append("Unexpected OpenROAD execution parallelism change")
    if (new["CTS_DISTANCE_BETWEEN_BUFFERS"] != CTS_DISTANCE_BETWEEN_BUFFERS
            or old["CTS_DISTANCE_BETWEEN_BUFFERS"] != 0):
        errors.append("Unexpected clock-tree spacing change")
    if (new["RUN_POST_GRT_RESIZER_TIMING"] is not True
            or old["RUN_POST_GRT_RESIZER_TIMING"] is not False
            or new["GRT_RESIZER_HOLD_SLACK_MARGIN"] != GRT_RESIZER_HOLD_SLACK_MARGIN
            or old["GRT_RESIZER_HOLD_SLACK_MARGIN"] != 0.05):
        errors.append("Unexpected post-route hold-repair strategy change")
    if set(changes) != allowed:
        errors.append("Resolved differences are not exactly the six declared candidate settings")
    diagnostic = json.loads(Path("/input/cts-diagnostic-result.json").read_text())
    if (diagnostic["status"] != "diagnostic_pass_for_clock_fanout"
            or diagnostic["trial"]["max_clock_fanout"] > 8
            or diagnostic["resolved_config_changes"] != {
                "CTS_DISTANCE_BETWEEN_BUFFERS": {"before": 0, "after": CTS_DISTANCE_BETWEEN_BUFFERS}}):
        errors.append("Unexpected CTS diagnostic result")
    diagnostic_hashes = {item["name"]: item["sha256"] for item in diagnostic["unchanged_inputs"]}
    if any(sha(Path("/input") / name) != diagnostic_hashes[name] for name in RTL):
        errors.append("Candidate RTL differs from the successful CTS diagnostic")
    hold_diagnostic = json.loads(Path("/input/hold-diagnostic-result.json").read_text())
    if (hold_diagnostic["status"] != "diagnostic_pass_for_all_corners"
            or hold_diagnostic["strategy_changes"] != {
                "RUN_POST_GRT_RESIZER_TIMING": {"before": False, "after": True},
                "GRT_RESIZER_HOLD_SLACK_MARGIN": {"before": 0.05, "after": GRT_RESIZER_HOLD_SLACK_MARGIN}}):
        errors.append("Unexpected post-route hold diagnostic result")
    if any(sha(Path("/input") / name) != hold_diagnostic["source_hashes"][name] for name in RTL):
        errors.append("Candidate RTL differs from the successful hold diagnostic")
    if set(hold_diagnostic["fresh_corners"]) != set(new["STA_CORNERS"]):
        errors.append("Hold diagnostic did not assess all required corners")
    for corner, metrics in hold_diagnostic["fresh_corners"].items():
        if len(metrics) != 7 or any(value < 0 if "__ws__" in key else value != 0
                                    for key, value in metrics.items()):
            errors.append("Hold diagnostic failed timing or electrical checks at " + corner)
    hold_proof_path = Path("/input/hold-pinned-source-proof.json")
    hold_proof = json.loads(hold_proof_path.read_text())
    if (sha(hold_proof_path) != hold_diagnostic["pinned_source_proof_sha256"]
            or sha(hold_proof["tcl_script_path"]) != hold_proof["tcl_script_sha256"]
            or inspect.getsource(ResizerTimingPostGRT) != hold_proof["resizer_class_source"]
            or inspect.getsource(ResizerStep.run) != hold_proof["resizer_all_corners_source"]):
        errors.append("Pinned post-route repair source differs from the diagnostic")
    if not version.startswith("LibreLane v3.1.0.dev3") or openroad != OPENROAD_REVISION:
        errors.append("Unpinned runtime")
    method_lines, method_first_line = inspect.getsourcelines(OpenROADStep.get_command)
    method_path = inspect.getsourcefile(OpenROADStep.get_command)
    runtime_proof = {"setting": "OPENROAD_THREADS", "value": OPENROAD_THREADS,
                     "prior_value": old["OPENROAD_THREADS"],
                     "source_file": method_path, "source_sha256": sha(method_path),
                     "method_first_line": method_first_line, "method_source": "".join(method_lines),
                     "reason": "Pinned get_command converts None to truthy 'None', defeating its intended process-limit fallback.",
                     "scope": "Execution parallelism only; timing and area constraints and acceptance checks unchanged. Different thread counts may yield different layouts."}
    report = {"status": "failed" if errors else "passed", "errors": errors,
              "changes": changes, "unexpected_design_changes": unexpected, "steps": steps,
              "config_sha256": sha(config_path), "resolved_file_sha256": files,
              "librelane": version, "openroad": openroad,
              "runtime_parallelism": runtime_proof,
              "clock_tree_strategy": {
                  "setting": "CTS_DISTANCE_BETWEEN_BUFFERS", "value_um": CTS_DISTANCE_BETWEEN_BUFFERS,
                  "reason": "Default CTS skipped intermediate buffered levels, creating eight 16-load clock branches against the cell limit of 8. A bounded 100 um trial removed those violations.",
                  "diagnostic_sha256": sha("/input/cts-diagnostic-result.json"),
                  "scope": "Physical buffering strategy; no timing, capacitance, fanout, die or acceptance limit is relaxed. Requires a complete fresh flow and all final checks."},
              "post_route_hold_strategy": {
                  "settings": {"RUN_POST_GRT_RESIZER_TIMING": True,
                               "GRT_RESIZER_HOLD_SLACK_MARGIN": GRT_RESIZER_HOLD_SLACK_MARGIN},
                  "reason": "Route-related design repair sped up a program_data-to-host_data path after placement-time hold repair. The supported post-GRT timing step repairs this later topology using all three corner models and global-route parasitic estimates.",
                  "diagnostic_sha256": sha("/input/hold-diagnostic-result.json"),
                  "pinned_source_proof_sha256": sha(hold_proof_path),
                  "scope": "Adds repair with a positive guard margin; preserves the full 80-step flow definition, zero-violation acceptance, 50 ns clock, 6x4 die, electrical limits and all three final extracted STA corners."},
              "fresh_synthesis_required": True, "physical_steps_executed": False}
    save(output / "preflight-resolved.json", new)
    save(output / "preflight.json", report)
    require(not errors, "; ".join(errors))
    print(json.dumps({"status": "passed", "steps": len(steps),
                      "changed_keys": sorted(changes), "physical_steps_executed": False}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, help="repository containing cached PDK, TT tools and accepted physical artifacts")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--docker-socket", type=Path, default=Path.home() / ".docker/run/docker.sock")
    args = parser.parse_args()
    assets = args.assets or discover_assets()
    require(assets is not None, "cached assets not found; supply --assets")
    assets = assets.resolve()
    output = args.output.resolve()
    require(ROOT / "build" in output.parents and not output.exists(),
            "output must be a fresh directory under repository build/")
    pdk = assets / "build/physical-closure-tools/pdk"
    tt = assets / "build/tt-support-tools"
    official = assets / "build/hosted-ci-retry-20261001/gds/GDS_logs"
    socket = args.docker_socket.resolve()
    require(socket.is_socket(), "local Docker Desktop socket is not available")
    docker = ["docker", "--host", "unix://" + str(socket)]
    revision = subprocess.check_output(["git", "-C", str(tt), "rev-parse", "HEAD"], text=True).strip()
    require(revision == TT_REVISION, "unexpected cached Tiny Tapeout revision")
    require(not subprocess.check_output(["git", "-C", str(tt), "status", "--porcelain"], text=True),
            "cached Tiny Tapeout checkout is modified")
    pdk_source = pdk / "ihp-sg13cmos5l/SOURCES"
    require(pdk_source.read_text().strip() == "IHP-Open-PDK " + PDK_REVISION, "unexpected cached PDK source")
    image = json.loads(subprocess.check_output(docker + ["image", "inspect", IMAGE], text=True))[0]
    require(image["Id"] == IMAGE and image["Architecture"] == "arm64", "unexpected physical runtime image")
    source_config = json.loads((ROOT / "src/config.json").read_text())
    merged = json.loads((official / "src/config_merged.json").read_text())
    for key, value in source_config.items():
        if key != "//":
            require(merged.get(key) == value, "production physical constraint differs from retained accepted flow: " + key)
    required = [official / "runs/wokwi/resolved.json", official / "src/config_merged.json",
                ROOT / "src/config.json", ROOT / "tools/check_physical_reports.py",
                ROOT / "experiments/flexibility/plan.md",
                ROOT / "build/flexibility-cts-01/result.json",
                ROOT / "build/flexibility-hold-01/result.json",
                ROOT / "build/flexibility-hold-01/pinned-source-proof.json"]
    required += [ROOT / "experiments/flexibility/rtl" / name for name in RTL]
    require(all(path.is_file() for path in required), "required source or accepted flow record missing")
    output.mkdir(parents=True)
    inputs = output / "input"
    inputs.mkdir()
    records = []

    def copy(source, name):
        destination = inputs / name
        digest = sha(source)
        shutil.copyfile(source, destination)
        require(digest == sha(source) == sha(destination), "source changed while snapshotting")
        records.append({"original": str(source), "snapshot": str(destination), "sha256": digest})

    copy(Path(__file__).resolve(), "physical.py")
    copy(official / "runs/wokwi/resolved.json", "official-resolved.json")
    copy(official / "src/config_merged.json", "official-merged-config.json")
    copy(ROOT / "src/config.json", "source-config.json")
    copy(ROOT / "tools/check_physical_reports.py", "check_physical_reports.py")
    copy(ROOT / "experiments/flexibility/plan.md", "plan.md")
    copy(ROOT / "build/flexibility-cts-01/result.json", "cts-diagnostic-result.json")
    copy(ROOT / "build/flexibility-cts-01/process.json", "cts-diagnostic-process.json")
    copy(ROOT / "build/flexibility-hold-01/result.json", "hold-diagnostic-result.json")
    copy(ROOT / "build/flexibility-hold-01/process.json", "hold-diagnostic-process.json")
    copy(ROOT / "build/flexibility-hold-01/assessment.json", "hold-diagnostic-assessment.json")
    copy(ROOT / "build/flexibility-hold-01/pinned-source-proof.json", "hold-pinned-source-proof.json")
    copy(pdk_source, "PDK-SOURCES")
    for name in RTL:
        copy(ROOT / "experiments/flexibility/rtl" / name, name)
    config = dict(merged)
    config["DESIGN_NAME"] = TOP
    config["VERILOG_FILES"] = ["/input/" + name for name in RTL]
    config["OPENROAD_THREADS"] = OPENROAD_THREADS
    config["CTS_DISTANCE_BETWEEN_BUFFERS"] = CTS_DISTANCE_BETWEEN_BUFFERS
    config["RUN_POST_GRT_RESIZER_TIMING"] = True
    config["GRT_RESIZER_HOLD_SLACK_MARGIN"] = GRT_RESIZER_HOLD_SLACK_MARGIN
    config["FP_DEF_TEMPLATE"] = "/assets/tt/tech/ihp-sg13cmos5l/def/tt_block_6x4_pgvdd.def"
    save(inputs / "config.json", config)
    save(output / "image-inspect.json", image)
    common = docker + ["run", "--pull", "never", "--network", "none",
        "--mount", "type=bind,source=" + str(pdk) + ",target=/assets/pdk,readonly",
        "--mount", "type=bind,source=" + str(tt) + ",target=/assets/tt,readonly",
        "--mount", "type=bind,source=" + str(output) + ",target=/output",
        "--mount", "type=bind,source=" + str(inputs) + ",target=/input,readonly",
        "--workdir", "/output", "--entrypoint", "python3"]
    name = "flexibility-physical-" + hashlib.sha256(str(output).encode()).hexdigest()[:12]
    preflight_command = common + ["--rm", "--name", name + "-preflight", IMAGE,
                                  "/input/physical.py", "--container-preflight"]
    flow_command = common + ["--name", name, IMAGE, "-m", "librelane", "--manual-pdk",
        "--pdk-root", "/assets/pdk", "--pdk", "ihp-sg13cmos5l", "--design-dir", "/output",
        "--run-tag", "candidate", "--jobs", "4", "--condensed", "/input/config.json"]
    preparation = {"schema": "flexibility-physical-preparation-v1", "status": "prepared_pending_preflight",
                   "prepared_at_utc": datetime.now(timezone.utc).isoformat(),
                   "image": IMAGE, "tt_revision": revision, "pdk_revision": PDK_REVISION,
                   "runtime_only_override": {"OPENROAD_THREADS": OPENROAD_THREADS},
                   "physical_strategy_override": {
                       "CTS_DISTANCE_BETWEEN_BUFFERS": CTS_DISTANCE_BETWEEN_BUFFERS,
                       "RUN_POST_GRT_RESIZER_TIMING": True,
                       "GRT_RESIZER_HOLD_SLACK_MARGIN": GRT_RESIZER_HOLD_SLACK_MARGIN},
                   "electrical_and_acceptance_limits_changed": False,
                   "input_files": records, "config_sha256": sha(inputs / "config.json"),
                   "preflight_command": preflight_command, "flow_command": flow_command,
                   "fresh_synthesis": True, "initial_state_imported": False,
                   "network": "none", "physical_run_started": False,
                   "limits": ["Preparation only; no synthesis, placement, routing, precheck or gate replay executed.",
                              "Full local pinned LibreLane flow; not a completed hosted Actions run or Tiny Tapeout submission precheck.",
                              "Run only after public-port tests pass for exactly these snapshotted RTL files."]}
    save(output / "preparation.json", preparation)
    with (output / "preflight.log").open("w") as stream:
        process = subprocess.run(preflight_command, stdout=stream, stderr=subprocess.STDOUT)
    preparation["preflight_returncode"] = process.returncode
    preparation["status"] = "prepared_and_preflight_passed" if process.returncode == 0 else "preflight_failed"
    save(output / "preparation.json", preparation)
    require(process.returncode == 0, "preflight failed; retained " + str(output / "preflight.log"))
    for record in records:
        require(sha(record["original"]) == sha(record["snapshot"]) == record["sha256"],
                "an input changed during preparation; make a fresh preparation")
    print(json.dumps({"status": preparation["status"], "physical_run_started": False,
                      "preparation": str(output / "preparation.json"), "flow_command": flow_command}, indent=2))


if __name__ == "__main__":
    if sys.argv[1:] == ["--container-preflight"]:
        preflight()
    else:
        main()
