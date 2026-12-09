#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Prepare/start one isolated physical run, or collect its current status.

Uses cached tools offline. A new output directory is required for every run.
The frozen design is never edited, and an existing run is never restarted.
"""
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
BASELINE = "39baefd6d366a2acd9d109141b951e8599530738"
TT = "f6bf5c587fba4a4a8abd4c0a03234fccfbf6e61e"
PDK = "2bbec755dc67ca3db0261c3d6163e15735d66710"
OPENROAD = "dcf36133a369abc8f3c5e5738cd4d82e4903c0e0"
CORE = "ac574a7a398fe23e1d275e266706a111628ce7dc7665e4f739ff42d31acedb39"
RTL = ("experiments/hardware_extension/rtl/flex_core.v", "src/flex_loader.v", "src/flex_top.v")
REFERENCE = ROOT / "results/pin_routing_release_evidence/physical"
OPTIMIZATIONS = {
    "default": {},
    "setup-margin-1ns": {"PL_RESIZER_SETUP_SLACK_MARGIN": 1.0,
                         "GRT_RESIZER_SETUP_SLACK_MARGIN": 1.0},
    "setup-margin-2ns": {"PL_RESIZER_SETUP_SLACK_MARGIN": 2.0,
                         "GRT_RESIZER_SETUP_SLACK_MARGIN": 2.0},
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def save(path, value):
    with Path(path).open("x") as stream:
        json.dump(value, stream, indent=2, sort_keys=True)
        stream.write("\n")


def now():
    return datetime.now(timezone.utc).isoformat()


def preflight():
    import librelane
    from librelane.config import Config
    from librelane.flows import Flow
    inputs, output = Path("/input"), Path("/output")
    meta = Config.get_meta(str(inputs / "config.json"))
    flow = Flow.factory.get(meta.flow).Substitute(meta.substituting_steps)
    resolved, _ = Config.load(str(inputs / "config.json"), flow.get_all_config_variables(flow),
                             pdk_root="/assets/pdk", pdk="ihp-sg13cmos5l", design_dir="/output")
    scripts = str(Path(librelane.__file__).parent / "scripts")

    def normalize(value):
        if isinstance(value, dict):
            return {key: normalize(item) for key, item in value.items()}
        if isinstance(value, list):
            return [normalize(item) for item in value]
        if isinstance(value, str):
            return re.sub(r"/nix/store/[^/]+/lib/python[^/]+/site-packages/librelane/scripts", scripts, value)
        return value

    new = normalize(json.loads(resolved.dumps()))
    old = normalize(read(inputs / "reference-resolved.json"))
    prior = read(inputs / "reference-preflight.json")
    changes = {key: {"before": old.get(key), "after": new.get(key)}
               for key in set(old) | set(new) if old.get(key) != new.get(key)}
    expected = {"CLOCK_PERIOD": {"before": 50, "after": 25},
                "IO_DELAY_CONSTRAINT": {"before": 20, "after": 40}}
    optimization = read(inputs / "optimization.json")
    require(set(optimization) == {"profile"} and optimization["profile"] in OPTIMIZATIONS,
            "unknown optimization profile")
    for key, value in OPTIMIZATIONS[optimization["profile"]].items():
        expected[key] = {"before": old[key], "after": value}
    files = {}

    def collect(value):
        if isinstance(value, dict):
            for item in value.values(): collect(item)
        elif isinstance(value, list):
            for item in value: collect(item)
        elif isinstance(value, str) and value.startswith("/"):
            for match in glob.glob(value):
                if Path(match).is_file(): files[match] = sha(match)

    collect(new)
    prior_files = {normalize(name): digest for name, digest in prior["resolved_file_sha256"].items()}
    changed_files = {name: {"before": prior_files.get(name), "after": files.get(name)}
                     for name in set(prior_files) | set(files) if prior_files.get(name) != files.get(name)}
    steps = [step.id for step in flow.Steps]
    version = subprocess.check_output(["python3", "-m", "librelane", "--version"], text=True).strip()
    openroad = subprocess.check_output(["openroad", "-version"], text=True).strip()
    errors = []
    if changes != expected: errors.append("unexpected resolved setting changes")
    if steps != prior["steps"] or len(steps) != 80: errors.append("flow steps changed")
    if set(changed_files) != {"/input/flex_core.v"}: errors.append("changed inputs beyond candidate core")
    if files.get("/input/flex_core.v") != CORE: errors.append("wrong candidate core")
    if new["DIE_AREA"] != [0, 0, 1289.28, 710.64]: errors.append("geometry changed")
    if not version.startswith("LibreLane v3.1.0.dev3") or openroad != OPENROAD:
        errors.append("runtime changed")
    record = {"schema": "buscraft-hardware-physical-preflight-v1", "status": "failed" if errors else "passed",
              "errors": errors, "resolved_config_changes": changes, "resolved_file_changes": changed_files,
              "resolved_file_sha256": files, "steps": steps, "librelane": version, "openroad": openroad,
              "config_sha256": sha(inputs / "config.json"), "physical_steps_executed": False}
    record["optimization_profile"] = optimization["profile"]
    save(output / "preflight-resolved.json", new)
    save(output / "preflight.json", record)
    require(not errors, "; ".join(errors))
    print(json.dumps({"status": "passed", "steps": len(steps), "changes": changes}))


def collect(output):
    prepared, process = read(output / "preparation.json"), read(output / "process.json")
    command = prepared["flow_command"]
    expected = command.copy()
    expected.insert(4, "--detach")
    require(process["launch_returncode"] == 0 and process["command"] == expected,
            "recorded launch differs from prepared flow")
    docker, identity = command[:3], process["stdout"].strip()
    require(re.fullmatch(r"[0-9a-f]{64}", identity) is not None, "invalid container identity")
    info = json.loads(subprocess.check_output(docker + ["inspect", identity], text=True))[0]
    sys.path.insert(0, str(ROOT))
    from experiments.pin_routing.execute import validate_container, validate_inputs
    binding = validate_container(info, process["command"], identity, prepared["image"])
    validate_inputs(prepared)
    state = info["State"]
    run = output / "runs/candidate"
    phases = sorted(p.name for p in run.iterdir() if p.is_dir() and p.name[:2].isdigit()) if run.exists() else []
    if state["Running"]:
        print(json.dumps({"status": "running", "phase": phases[-1] if phases else "startup",
                          "container": identity, "started_at": state["StartedAt"]}))
        return
    if (output / "completion.json").exists():
        print(json.dumps(read(output / "completion.json")))
        return
    log = subprocess.check_output(docker + ["logs", identity], stderr=subprocess.STDOUT)
    (output / "flow.log").write_bytes(log)
    passed = state["Status"] == "exited" and state["ExitCode"] == 0 and not state["OOMKilled"] and not state["Error"]
    record = {"status": "passed" if passed else "failed", "exit_code": state["ExitCode"],
              "container_id": identity, "image": info["Image"], "state": state, "finished_at": now(),
              "command": process["command"], "process_sha256": sha(output / "process.json"),
              "flow_log_sha256": sha(output / "flow.log"), "container_binding": binding}
    save(output / "completion.json", record)
    print(json.dumps({"status": record["status"], "exit_code": state["ExitCode"],
                      "phase": phases[-1] if phases else "startup"}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--launch", action="store_true")
    parser.add_argument("--collect", action="store_true")
    parser.add_argument("--optimization-profile", choices=tuple(OPTIMIZATIONS), default="default")
    args = parser.parse_args()
    output = args.output.resolve()
    if args.collect:
        collect(output)
        return
    require(args.assets is not None, "cached assets path is required")
    assets = args.assets.resolve()
    require(ROOT / "build" in output.parents and not output.exists(), "choose a new directory under build/")
    for name in ("flex_core.v", "flex_loader.v", "flex_top.v", "programmable_output.v", "project.v"):
        require((ROOT / "src" / name).read_bytes() == subprocess.check_output(
            ["git", "show", BASELINE + ":src/" + name], cwd=ROOT), "frozen source changed: " + name)
    require(sha(ROOT / RTL[0]) == CORE, "candidate core differs from tested prototype")
    upgrade = read(ROOT / "results/hardware_upgrade_20261028.json")
    require(upgrade["status"] == "screen_passed" and upgrade["candidate_core_sha256"] == CORE,
            "candidate has no matching passing screen")
    require(sha(ROOT / upgrade["evidence"]["path"]) == upgrade["evidence"]["sha256"], "screen archive changed")
    pdk, tt = assets / "build/physical-closure-tools/pdk", assets / "build/tt-support-tools"
    require(subprocess.check_output(["git", "-C", str(tt), "rev-parse", "HEAD"], text=True).strip() == TT,
            "Tiny Tapeout revision changed")
    require(not subprocess.check_output(["git", "-C", str(tt), "status", "--porcelain"], text=True), "TT assets dirty")
    require((pdk / "ihp-sg13cmos5l/SOURCES").read_text().strip() == "IHP-Open-PDK " + PDK, "PDK revision changed")
    docker = ["docker", "--host", "unix://" + str((Path.home() / ".docker/run/docker.sock").resolve())]
    image = json.loads(subprocess.check_output(docker + ["image", "inspect", IMAGE], text=True))[0]
    require(image["Id"] == IMAGE and image["Architecture"] == "arm64", "physical image changed")
    output.mkdir(parents=True)
    inputs = output / "input"
    inputs.mkdir()
    records = []

    def copy(source, name):
        source, target = Path(source), inputs / name
        digest = sha(source)
        shutil.copyfile(source, target)
        require(sha(source) == sha(target) == digest, "input changed during snapshot")
        target.chmod(0o444)
        records.append({"original": str(source), "snapshot": str(target), "sha256": digest})

    copy(Path(__file__), "run.py")
    copy(REFERENCE / "input/config.json", "reference-config.json")
    copy(REFERENCE / "preflight-resolved.json", "reference-resolved.json")
    copy(REFERENCE / "preflight.json", "reference-preflight.json")
    copy(ROOT / "results/hardware_upgrade_20261028.json", "prototype-result.json")
    copy(pdk / "ihp-sg13cmos5l/SOURCES", "PDK-SOURCES")
    for name in RTL: copy(ROOT / name, Path(name).name)
    save(inputs / "optimization.json", {"profile": args.optimization_profile})
    (inputs / "optimization.json").chmod(0o444)
    records.append({"original": str(inputs / "optimization.json"),
                    "snapshot": str(inputs / "optimization.json"),
                    "sha256": sha(inputs / "optimization.json")})
    config = read(inputs / "reference-config.json")
    config.update(CLOCK_PERIOD=25, IO_DELAY_CONSTRAINT=40.0)
    config.update(OPTIMIZATIONS[args.optimization_profile])
    save(inputs / "config.json", config)
    (inputs / "config.json").chmod(0o444)
    records.append({"original": str(inputs / "config.json"), "snapshot": str(inputs / "config.json"),
                    "sha256": sha(inputs / "config.json")})
    save(output / "image-inspect.json", image)
    common = docker + ["run", "--pull", "never", "--network", "none", "--cpus", "4",
        "--mount", "type=bind,source=" + str(pdk) + ",target=/assets/pdk,readonly",
        "--mount", "type=bind,source=" + str(tt) + ",target=/assets/tt,readonly",
        "--mount", "type=bind,source=" + str(output) + ",target=/output",
        "--mount", "type=bind,source=" + str(inputs) + ",target=/input,readonly",
        "--mount", "type=bind,source=" + str(inputs) + ",target=/output/input,readonly",
        "--workdir", "/output", "--entrypoint", "python3"]
    name = "buscraft-40mhz-" + hashlib.sha256(str(output).encode()).hexdigest()[:12]
    preflight_command = common + ["--rm", "--name", name + "-preflight", IMAGE, "/input/run.py", "--container-preflight"]
    flow_command = common + ["--name", name, IMAGE, "-m", "librelane", "--manual-pdk",
        "--pdk-root", "/assets/pdk", "--pdk", "ihp-sg13cmos5l", "--design-dir", "/output",
        "--run-tag", "candidate", "--jobs", "4", "--condensed", "/input/config.json"]
    result = subprocess.run(preflight_command, capture_output=True, text=True)
    (output / "preflight.log").write_text(result.stdout + result.stderr)
    preparation = {"schema": "buscraft-hardware-physical-preparation-v1",
        "status": "prepared_and_preflight_passed" if result.returncode == 0 else "preflight_failed",
        "prepared_at_utc": now(), "baseline_commit": BASELINE,
        "source_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "image": IMAGE, "tt_revision": TT, "pdk_revision": PDK, "input_files": records,
        "candidate_rtl_sha256": {name: sha(ROOT / name) for name in RTL},
        "config_sha256": sha(inputs / "config.json"), "preflight_command": preflight_command,
        "flow_command": flow_command, "fresh_synthesis": True, "initial_state_imported": False,
        "accepted_setting_changes": dict({"CLOCK_PERIOD": 25, "IO_DELAY_CONSTRAINT": 40},
                                         **OPTIMIZATIONS[args.optimization_profile]),
        "optimization_profile": args.optimization_profile,
        "absolute_io_budgets_ns": 10, "network": "none", "physical_run_started": args.launch and result.returncode == 0}
    save(output / "preparation.json", preparation)
    require(result.returncode == 0, "preflight failed; see " + str(output / "preflight.log"))
    if args.launch:
        command = flow_command.copy()
        command.insert(4, "--detach")
        launched = subprocess.run(command, capture_output=True, text=True)
        save(output / "process.json", {"command": command, "started_at": now(),
            "launch_returncode": launched.returncode, "stdout": launched.stdout, "stderr": launched.stderr,
            "source_commit": preparation["source_commit"]})
        require(launched.returncode == 0, "physical launch failed; see process.json")
        collect(output)
    else:
        print(json.dumps({"status": "prepared", "output": str(output)}))


if __name__ == "__main__":
    if sys.argv[1:] == ["--container-preflight"]:
        preflight()
    else:
        main()
