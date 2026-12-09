#!/usr/bin/env python3
"""Run or control one fresh, interactive public-pin EEPROM RTL simulation.

`run` executes inside the existing offline reviewer runtime. `status` and
`command` need only the host Python standard library and a shared output path.
Wall-clock reading/thinking never advances simulated device time. Both arms
have the same observations, selectable predicates and response guards.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import uuid
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_IMAGE = "sha256:2fbd68977bceccd743a0b95d69bd5724f2841938afe0c20fb9c6ffbaf9f6c003"
INPUTS = (
    "tools/live_eeprom_session.py", "test/test_live_eeprom_session.py",
    "test/test_eeprom_breakpoint.py", "experiments/eeprom_breakpoint.py",
    "experiments/at24_driver_source.py", "experiments/at24_driver_shim.c",
    "tools/protocol_program.py", "tools/uart_program.py",
    "test/test_programmable_output.py", "test/tb.v", "src/project.v",
    "src/programmable_output.v", "demo/reviewer/vvp-base-python.sh",
)
HOLDS = ("none", "all", "first_address_after_write", "disagreement", "index")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, value):
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(path)


def run(args):
    output = args.output.resolve()
    if ROOT / "build" not in output.parents:
        raise ValueError("Use a fresh output directory below the repository build/")
    if args.hold == "index" and args.hold_index is None:
        raise ValueError("--hold index requires a one-based --hold-index")
    if output.exists() and any(p.name not in ("host-launch.json", "container-config.json", "container-image.json")
                               for p in output.iterdir()):
        raise ValueError("Refusing to overwrite an existing session")
    output.mkdir(parents=True, exist_ok=True)
    (output / "commands").mkdir()
    (output / "replies").mkdir()
    sources = {name: sha(ROOT / name) for name in INPUTS}
    config = dict(arm=args.arm, driver=args.driver, policy=args.policy,
                  hold=args.hold or ("disagreement" if args.arm == "semantic"
                                     else "first_address_after_write"),
                  hold_index=args.hold_index, sleep_ms=args.sleep_ms,
                  busy_forever=args.busy_forever, timeout_seconds=args.timeout,
                  device_time="Only explicit cycles and simulated bus operations advance time.")
    write_json(output / "config.json", config)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    report = dict(schema="live-eeprom-session-v1", status="starting", config=config,
                  source_revision=revision, source_sha256=sources,
                  source_identity="Exact file hashes include new/uncommitted harness code.",
                  limitations=["Native extracted C helpers plus shims, not a Zephyr board.",
                               "Digital public-pin RTL; no analog or SDF timing.",
                               "Human wall time is not device time or productivity evidence.",
                               "Both arms can use the same response predicate and freshness guard."])
    write_json(output / "report.json", report)
    sys.path.insert(0, str(ROOT))
    from experiments.at24_driver_source import build_drivers
    # Explicit cache required: this entry point has no network fallback.
    manifest = build_drivers(output / "drivers", source_dir=args.driver_source_dir.resolve())
    write_json(output / "drivers" / "manifest.json", manifest)
    driver_hashes = {str(p.relative_to(output)): sha(p) for p in (output / "drivers").rglob("*")
                     if p.is_file()}
    makefile = output / "Makefile"
    makefile.write_text("\n".join([
        "SIM = icarus", "TOPLEVEL_LANG = verilog", "TOPLEVEL = tb",
        "COCOTB_TEST_MODULES = test_live_eeprom_session",
        "VERILOG_SOURCES = " + " ".join(str(ROOT / name) for name in
                                        ("src/programmable_output.v", "src/project.v", "test/tb.v")),
        "COMPILE_ARGS += -g2012", "include $(shell cocotb-config --makefiles)/Makefile.sim", "",
    ]))
    env = os.environ.copy()
    for key in ("COCOTB_TESTCASE", "TESTCASE", "COCOTB_TEST_FILTER", "GATES",
                "VERILOG_SOURCES", "SIM_BUILD", "COCOTB_RESULTS_FILE",
                "COCOTB_TEST_MODULES", "MODULE", "TOPLEVEL", "SIM"):
        env.pop(key, None)
    env.update(PYTHONPATH=os.pathsep.join((str(ROOT), str(ROOT / "test"))),
               LIVE_EEPROM_OUTPUT=str(output), COCOTB_RANDOM_SEED="20261002",
               PYTHONUNBUFFERED="1", PYTHONDONTWRITEBYTECODE="1")
    xml = output / "results.xml"
    command = ["make", "-C", str(output), "-f", str(makefile), "sim", "PYTHON=" + sys.executable,
               "COCOTB_RESULTS_FILE=" + str(xml), "SIM_BUILD=" + str(output / "sim_build"),
               "CMD=" + str(args.iverilog), "ICARUS_BIN_DIR=" + str(args.icarus_bin_dir)]
    report.update(status="running", command=command, driver_sha256=driver_hashes)
    write_json(output / "report.json", report)
    started = time.monotonic()
    timed_out = False
    with (output / "simulation.log").open("w") as log:
        process = subprocess.Popen(command, cwd=ROOT, env=env, stdout=log,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        try:
            process.wait(timeout=args.timeout + 120)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            timed_out = True
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
    try:
        tests = list(ET.parse(xml).iter("testcase"))
    except (OSError, ET.ParseError):
        tests = []
    xml_ok = (len(tests) == 1 and tests[0].get("name") == "live_eeprom_public_pin_session"
              and tests[0].get("classname") == "test_live_eeprom_session"
              and not any(tests[0].find(tag) is not None for tag in ("failure", "error", "skipped")))
    result_path = output / "result.json"
    result = json.loads(result_path.read_text()) if result_path.exists() else None
    unchanged = sources == {name: sha(ROOT / name) for name in INPUTS}
    drivers_unchanged = all(sha(output / name) == digest for name, digest in driver_hashes.items())
    passed = (process.returncode == 0 and xml_ok and unchanged and drivers_unchanged
              and not timed_out and result is not None and result.get("safety_checks_passed") is True)
    report.update(status="completed" if passed else "failed", result=result,
                  xml_passed=xml_ok, sources_unchanged=unchanged, drivers_unchanged=drivers_unchanged,
                  returncode=process.returncode, timed_out=timed_out,
                  elapsed_wall_seconds=time.monotonic() - started)
    report["artifacts"] = {str(p.relative_to(output)): sha(p) for p in output.rglob("*")
                           if p.is_file() and p.name != "report.json" and "sim_build" not in p.parts}
    write_json(output / "report.json", report)
    print(json.dumps(dict(status=report["status"], report=str(output / "report.json"))))
    return 0 if passed else 1


def status(args):
    path = args.output / "state.json"
    report = args.output / "report.json"
    if not path.exists() or (report.exists() and json.loads(report.read_text()).get("status") == "failed"):
        path = report
    print(path.read_text(), end="")
    return 0


def docker_command():
    socket = Path.home() / ".docker/run/docker.sock"
    if not socket.exists():
        socket = Path("/var/run/docker.sock")
    if not socket.exists():
        raise RuntimeError("Start local Docker Desktop; no local Docker socket is available")
    return ["docker", "--host", "unix://" + str(socket)]


def start(args):
    """Host wrapper: use a cached local image, then return the first live state."""
    output = args.output.resolve()
    if ROOT / "build" not in output.parents:
        raise ValueError("Use a fresh output below this repository's build/")
    output.mkdir(parents=True, exist_ok=False)
    docker = docker_command()
    image = json.loads(subprocess.check_output(docker + ["image", "inspect", args.image], text=True))
    if len(image) != 1 or image[0].get("Architecture") != "arm64" or image[0].get("Os") != "linux":
        raise RuntimeError("The cached reviewer runtime must be Linux ARM64")
    write_json(output / "container-image.json", image)
    command = docker + ["create", "--pull", "never", "--platform", "linux/arm64", "--init",
                        "--user", "%d:%d" % (os.getuid(), os.getgid()), "--network", "none", "--read-only",
                        "--tmpfs", "/tmp:rw,nosuid,nodev,size=512m,mode=1777",
                        "--tmpfs", "/work/build:rw,nosuid,nodev,size=512m,mode=1777",
                        "--mount", "type=bind,source=%s,target=/work,readonly" % ROOT,
                        "--mount", "type=bind,source=%s,target=/work/build/live-output" % output,
                        "--workdir", "/work", "--env", "PYTHONDONTWRITEBYTECODE=1",
                        "--env", "PYTHONUNBUFFERED=1", "--env", "GIT_CONFIG_NOSYSTEM=1",
                        "--env", "GIT_CONFIG_GLOBAL=/dev/null", "--env", "GIT_OPTIONAL_LOCKS=0",
                        "--env", "GIT_CONFIG_COUNT=1", "--env", "GIT_CONFIG_KEY_0=safe.directory",
                        "--env", "GIT_CONFIG_VALUE_0=/work"]
    source_cache = "/opt/reviewer/eeprom-sources"
    if args.driver_source_dir:
        source_cache = "/input-cache"
        command += ["--mount", "type=bind,source=%s,target=/input-cache,readonly" % args.driver_source_dir.resolve()]
    command += ["--entrypoint", "/usr/local/bin/python3", image[0]["Id"],
                "/work/tools/live_eeprom_session.py", "run", "--output", "/work/build/live-output",
                "--arm", args.arm, "--driver", args.driver, "--policy", args.policy,
                "--sleep-ms", str(args.sleep_ms), "--timeout", str(args.timeout),
                "--driver-source-dir", source_cache]
    if args.hold:
        command += ["--hold", args.hold]
    if args.hold_index is not None:
        command += ["--hold-index", str(args.hold_index)]
    if args.busy_forever:
        command += ["--busy-forever"]
    identifier = subprocess.check_output(command, text=True).strip()
    write_json(output / "host-launch.json", dict(container_id=identifier, command=command,
                                                 image_id=image[0]["Id"], source=str(ROOT),
                                                 docker_endpoint=docker[2], output=str(output)))
    config = json.loads(subprocess.check_output(docker + ["inspect", identifier], text=True))
    write_json(output / "container-config.json", config)
    subprocess.run(docker + ["start", identifier], check=True, stdout=subprocess.DEVNULL)
    deadline = time.monotonic() + args.wait
    next_inspect = 0
    while time.monotonic() < deadline:
        state = output / "state.json"
        if state.exists():
            value = json.loads(state.read_text())
            if value["status"] in ("paused", "finished", "aborted"):
                print(json.dumps(value, indent=2))
                return 0
        report = output / "report.json"
        if report.exists() and json.loads(report.read_text()).get("status") == "failed":
            print(report.read_text(), end="")
            return 1
        if time.monotonic() >= next_inspect:
            current = json.loads(subprocess.check_output(docker + ["inspect", identifier], text=True))[0]
            if not current["State"]["Running"]:
                logs = subprocess.run(docker + ["logs", identifier], capture_output=True, check=True)
                (output / "startup-container.log").write_bytes(logs.stdout + logs.stderr)
                print(json.dumps(dict(status="failed", exit_code=current["State"]["ExitCode"],
                                      output=str(output), log=str(output / "startup-container.log"))))
                return 1
            next_inspect = time.monotonic() + 2
        time.sleep(.1)
    print(json.dumps(dict(status="starting", output=str(output), container_id=identifier)))
    return 0


def finish(args):
    """Capture exit/logs and remove only this session's completed container."""
    output = args.output.resolve()
    launch = json.loads((output / "host-launch.json").read_text())
    docker = docker_command()
    if launch["docker_endpoint"] != docker[2]:
        raise RuntimeError("Local Docker endpoint changed since the session started")
    identifier = launch["container_id"]
    deadline = time.monotonic() + args.wait
    while True:
        record = json.loads(subprocess.check_output(docker + ["inspect", identifier], text=True))
        if not record[0]["State"]["Running"]:
            break
        if time.monotonic() >= deadline:
            raise RuntimeError("Session is still running; continue or abort it before finish")
        time.sleep(.1)
    write_json(output / "container-final.json", record)
    logs = subprocess.run(docker + ["logs", identifier], capture_output=True, check=True)
    (output / "container.log").write_bytes(logs.stdout + logs.stderr)
    subprocess.run(docker + ["rm", identifier], check=True, stdout=subprocess.DEVNULL)
    report_path = output / "report.json"
    report = json.loads(report_path.read_text()) if report_path.exists() else {}
    success = record[0]["State"]["ExitCode"] == 0 and report.get("status") == "completed"
    receipt = dict(container_id=identifier, exit_code=record[0]["State"]["ExitCode"],
                   report_sha256=sha(report_path) if report_path.exists() else None,
                   status="completed" if success else "failed", removed=True,
                   artifacts={p.name: sha(p) for p in (output / "container-final.json",
                                                       output / "container.log")})
    write_json(output / "host-finish.json", receipt)
    print(json.dumps(receipt, indent=2))
    return 0 if success else 1


def command(args):
    output = args.output.resolve()
    state = json.loads((output / "state.json").read_text())
    if state.get("status") != "paused":
        raise ValueError("Commands require a currently paused response")
    identifier = str(time.time_ns()) + "_" + uuid.uuid4().hex
    record = dict(id=identifier, action=args.action)
    if args.action in ("continue", "refresh"):
        record["proposal_id"] = (args.proposal_id if args.proposal_id is not None
                                 else state["observation"]["proposal"]["identifier"])
    if args.action == "continue":
        record["select"] = args.select
    if args.action == "advance":
        record["cycles"] = args.cycles
    if args.action == "abort":
        record["reason"] = args.reason
    write_json(output / "commands" / (identifier + ".json"), record)
    reply = output / "replies" / (identifier + ".json")
    deadline = time.monotonic() + args.wait
    while time.monotonic() < deadline:
        if reply.exists():
            print(reply.read_text(), end="")
            return 0
        time.sleep(.05)
    raise TimeoutError("Command remains recorded; no reply arrived within the wait bound")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="operation", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--output", type=Path, required=True)
    common.add_argument("--arm", choices=("generic", "semantic"), required=True)
    common.add_argument("--driver", choices=("old", "fixed"), required=True)
    common.add_argument("--policy", choices=("instant", "busy"), default="busy")
    common.add_argument("--hold", choices=HOLDS)
    common.add_argument("--hold-index", type=int)
    common.add_argument("--sleep-ms", type=int, choices=(1, 5), default=5)
    common.add_argument("--busy-forever", action="store_true")
    common.add_argument("--timeout", type=int, default=1800)
    runner = sub.add_parser("run", parents=[common])
    runner.add_argument("--driver-source-dir", type=Path, required=True)
    runner.add_argument("--iverilog", type=Path, default=Path("/opt/oss-cad-suite/bin/iverilog"))
    runner.add_argument("--icarus-bin-dir", type=Path, default=Path("/opt/reviewer/icarus-bin"))
    runner.set_defaults(function=run)
    starter = sub.add_parser("start", parents=[common])
    starter.add_argument("--driver-source-dir", type=Path)
    starter.add_argument("--image", default=DEFAULT_IMAGE)
    starter.add_argument("--wait", type=float, default=60)
    starter.set_defaults(function=start)
    finisher = sub.add_parser("finish")
    finisher.add_argument("--output", type=Path, required=True)
    finisher.add_argument("--wait", type=float, default=60)
    finisher.set_defaults(function=finish)
    reader = sub.add_parser("status")
    reader.add_argument("--output", type=Path, required=True)
    reader.set_defaults(function=status)
    sender = sub.add_parser("command")
    sender.add_argument("--output", type=Path, required=True)
    sender.add_argument("--action", choices=("inspect", "advance", "refresh", "continue", "abort"), required=True)
    sender.add_argument("--select", choices=("instant", "busy"))
    sender.add_argument("--proposal-id", type=int)
    sender.add_argument("--cycles", type=int, default=0)
    sender.add_argument("--reason", default="operator abort")
    sender.add_argument("--wait", type=float, default=60)
    sender.set_defaults(function=command)
    args = parser.parse_args()
    return args.function(args)


if __name__ == "__main__":
    sys.exit(main())
