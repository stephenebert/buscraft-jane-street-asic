#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Launch/collect a fresh full identity candidate using the exact screened inputs."""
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

import run as screen

ROOT, IMAGE, BASELINE = screen.ROOT, screen.IMAGE, screen.BASELINE
require, sha, save, read, capture = screen.require, screen.sha, screen.save, screen.read, screen.capture


def now():
    return datetime.now(timezone.utc).isoformat()


def resolved_inputs(config):
    files = {}
    def collect(value):
        if isinstance(value, dict):
            for item in value.values(): collect(item)
        elif isinstance(value, list):
            for item in value: collect(item)
        elif isinstance(value, str) and value.startswith("/"):
            for path in glob.glob(value):
                if Path(path).is_file(): files[path] = sha(path)
    collect(config)
    return files


def preflight():
    from librelane.config import Config
    from librelane.flows import Flow
    meta = Config.get_meta("/input/config.json")
    flow = Flow.factory.get(meta.flow).Substitute(meta.substituting_steps)
    resolved, _ = Config.load("/input/config.json", flow.get_all_config_variables(flow),
        pdk_root="/assets/pdk", pdk="ihp-sg13cmos5l", design_dir="/output")
    resolved = json.loads(resolved.dumps())
    require(screen.normalize(resolved) == screen.normalize(read("/input/reference-resolved.json")),
            "full run differs from exact accepted resolved configuration")
    require(sha("/input/config.json") == screen.CONFIG_HASH, "accepted configuration bytes changed")
    steps = [step.id for step in flow.Steps]
    require(len(steps) == 80, "full flow definition changed")
    version, openroad = capture(["python3", "-m", "librelane", "--version"]), capture(["openroad", "-version"])
    require(version.startswith("LibreLane v3.1.0.dev3") and openroad == screen.OPENROAD, "runtime differs")
    save("/output/preflight-resolved.json", resolved)
    save("/output/preflight.json", {"schema": "buscraft-identity-full-preflight-v1", "status": "passed",
        "steps": steps, "resolved_file_sha256": resolved_inputs(resolved), "librelane": version,
        "openroad": openroad, "config_sha256": sha("/input/config.json"), "errors": [],
        "resolved_config_changes": {}, "physical_steps_executed": False})


def launch(args):
    output, prior = args.output.resolve(), args.screen.resolve()
    require(ROOT / "build" in output.parents and not output.exists(), "choose fresh output under build/")
    result = read(prior / "result.json")
    require(result["variant"] == "candidate" and result["status"] == "observed" and
            result["baseline_commit"] == BASELINE, "candidate preliminary screen unavailable")
    for name, digest in result["artifacts"].items():
        require(sha(prior / name) == digest, "screen evidence changed: " + name)
    sources = result["source_sha256"]
    require(all(sha(ROOT / name) == digest for name, digest in sources.items()), "candidate RTL changed")
    require(capture(["git", "rev-parse", "HEAD"], ROOT) == BASELINE, "candidate base changed")
    main, assets = args.main.resolve(), args.assets.resolve()
    initial = screen.main_identity(main)
    require(initial["head"] == BASELINE, "production main HEAD changed")
    pdk, tt = assets / "build/physical-closure-tools/pdk", assets / "build/tt-support-tools"
    require(capture(["git", "rev-parse", "HEAD"], tt) == screen.TT and
        not capture(["git", "status", "--porcelain"], tt), "cached TT assets differ")
    require((pdk / "ihp-sg13cmos5l/SOURCES").read_text().strip() == "IHP-Open-PDK " + screen.PDK, "PDK differs")
    docker = [str(args.docker.resolve()), "--host", "unix://" + str(args.socket.resolve())]
    image = json.loads(capture(docker + ["image", "inspect", IMAGE]))[0]
    require(image["Id"] == IMAGE and image["Architecture"] == "arm64", "runtime image differs")
    output.mkdir(parents=True)
    inputs = output / "input"
    shutil.copytree(prior / "input", inputs)
    for source, name in ((Path(__file__), "full.py"),
                         (ROOT / "experiments/identity_physical/FULL_PLAN.md", "FULL_PLAN.md"),
                         (ROOT / "tools/check_physical_reports.py", "check_physical_reports.py"),
                         (ROOT / "experiments/hardware_physical/audit.py", "audit_helpers.py")):
        shutil.copyfile(source, inputs / name)
    for path in inputs.iterdir(): path.chmod(0o444)
    save(output / "input-sha256.json", {path.name: sha(path) for path in inputs.iterdir() if path.is_file()})
    save(output / "main-before.json", initial)
    save(output / "image-inspect.json", image)
    common = docker + ["run", "--pull", "never", "--network", "none", "--cpus", "4",
        "--mount", f"type=bind,source={pdk},target=/assets/pdk,readonly",
        "--mount", f"type=bind,source={tt},target=/assets/tt,readonly",
        "--mount", f"type=bind,source={output},target=/output",
        "--mount", f"type=bind,source={inputs},target=/input,readonly",
        "--mount", f"type=bind,source={inputs},target=/output/input,readonly",
        "--workdir", "/output", "--entrypoint", "python3"]
    preflight_command = common + ["--rm", IMAGE, "/input/full.py", "--container-preflight"]
    with (output / "preflight.log").open("x") as log:
        process = subprocess.run(preflight_command, stdout=log, stderr=subprocess.STDOUT)
    save(output / "preflight-execution.json", {"argv": preflight_command, "returncode": process.returncode})
    require(process.returncode == 0, "full preflight failed; retained log")
    name = "buscraft-identity-" + hashlib.sha256(str(output).encode()).hexdigest()[:12]
    command = common + ["--detach", "--name", name, IMAGE, "-m", "librelane", "--manual-pdk",
        "--pdk-root", "/assets/pdk", "--pdk", "ihp-sg13cmos5l", "--design-dir", "/output",
        "--run-tag", "candidate", "--jobs", "4", "--condensed", "/input/config.json"]
    prepared = {"schema": "buscraft-identity-full-preparation-v1", "status": "prepared_and_preflight_passed",
        "prepared_utc": now(), "baseline_commit": BASELINE, "source_commit": BASELINE,
        "candidate_rtl_sha256": sources, "source_screen": str(prior), "source_screen_result_sha256": sha(prior / "result.json"),
        "image": IMAGE, "docker": docker, "flow_command": command, "preflight_command": preflight_command,
        "fresh_synthesis": True, "initial_state_imported": False, "config_sha256": screen.CONFIG_HASH,
        "main": str(main), "assets": str(assets), "network": "none", "optimization_profile": "setup-margin-2ns",
        "absolute_io_budgets_ns": 10, "clock_period_ns": 25, "step_count": 80}
    save(output / "preparation.json", prepared)
    process = subprocess.run(command, text=True, capture_output=True)
    save(output / "process.json", {"command": command, "started_utc": now(), "returncode": process.returncode,
        "stdout": process.stdout, "stderr": process.stderr})
    require(process.returncode == 0, "launch failed; retained process receipt")
    print(json.dumps({"status": "launched", "container_id": process.stdout.strip(), "output": str(output)}))


def collect(args):
    output = args.output.resolve()
    prepared, process = read(output / "preparation.json"), read(output / "process.json")
    docker, cid = prepared["docker"], process["stdout"].strip()
    require(process["returncode"] == 0 and process["command"] == prepared["flow_command"], "launch receipt differs")
    info = json.loads(capture(docker + ["inspect", cid]))[0]
    expected = prepared["flow_command"]
    require(info["Id"] == cid and info["Image"] == IMAGE and info["HostConfig"]["NetworkMode"] == "none"
        and info["HostConfig"]["NanoCpus"] == 4000000000 and info["Path"] == "python3"
        and info["Args"] == expected[expected.index(IMAGE) + 1:] and info["Config"]["WorkingDir"] == "/output",
        "container binding differs")
    intended = {"/output": (str(output), True), "/input": (str(output / "input"), False),
        "/output/input": (str(output / "input"), False),
        "/assets/pdk": (str(Path(prepared["assets"]) / "build/physical-closure-tools/pdk"), False),
        "/assets/tt": (str(Path(prepared["assets"]) / "build/tt-support-tools"), False)}
    require(len(info["Mounts"]) == len(intended), "container mount count differs")
    for mount in info["Mounts"]:
        require(mount["Type"] == "bind" and intended.get(mount["Destination"]) == (mount["Source"], mount["RW"]),
                "container mount differs")
    state = info["State"]
    # Python 3.9 accepts microseconds, while Docker reports nanoseconds.
    timestamp = re.sub(r"(\.\d{6})\d+", r"\1", state["StartedAt"])
    started = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    elapsed = (datetime.now(timezone.utc) - started).total_seconds()
    run = output / "runs/candidate"
    phases = sorted(p.name for p in run.iterdir() if p.is_dir() and p.name[:2].isdigit()) if run.exists() else []
    status = {"status": state["Status"], "phase": phases[-1] if phases else "startup", "elapsed_seconds": elapsed}
    if state["Running"]:
        print(json.dumps(status)); return
    if (output / "completion.json").exists():
        print(json.dumps(read(output / "completion.json"))); return
    (output / "flow.log").write_bytes(subprocess.check_output(docker + ["logs", cid], stderr=subprocess.STDOUT))
    unchanged = all(sha(output / "input" / name) == digest for name, digest in read(output / "input-sha256.json").items())
    current_main = screen.main_identity(Path(prepared["main"]))
    save(output / "main-after.json", current_main)
    passed = state["ExitCode"] == 0 and not state["OOMKilled"] and not state["Error"]
    passed &= unchanged and current_main == read(output / "main-before.json")
    save(output / "container-inspect.json", info)
    completion = {"schema": "buscraft-identity-full-completion-v1", "status": "passed" if passed else "failed",
        "exit_code": state["ExitCode"], "image": IMAGE, "container_id": cid, "state": state,
        "elapsed_seconds": elapsed, "finished_utc": now(), "phases": phases, "inputs_unchanged": unchanged,
        "main_unchanged": current_main == read(output / "main-before.json"), "flow_log_sha256": sha(output / "flow.log"),
        "container_inspect_sha256": sha(output / "container-inspect.json"),
        "candidate_matches_checkout": all(sha(ROOT / name) == digest for name, digest in prepared["candidate_rtl_sha256"].items()),
        "scope": "Flow exit only; independent all-corner metrics and official layout precheck still required"}
    save(output / "completion.json", completion)
    print(json.dumps({**status, "status": completion["status"], "exit_code": state["ExitCode"]}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("launch", "collect"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--screen", type=Path)
    parser.add_argument("--assets", type=Path, default=ROOT.parent / "protocol-emulator-asic")
    parser.add_argument("--main", type=Path, default=ROOT.parent / "protocol-emulator-submission")
    parser.add_argument("--docker", type=Path, default=Path("/Applications/Docker.app/Contents/Resources/bin/docker"))
    parser.add_argument("--socket", type=Path, default=Path.home() / ".docker/run/docker.sock")
    args = parser.parse_args()
    if args.action == "launch": require(args.screen is not None, "supply candidate screen")
    (launch if args.action == "launch" else collect)(args)


if __name__ == "__main__":
    if sys.argv[1:] == ["--container-preflight"]: preflight()
    else: main()
