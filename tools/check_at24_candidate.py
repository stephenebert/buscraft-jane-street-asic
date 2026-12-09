#!/usr/bin/env python3
"""Check local AT24 helper edits using the offline public-pin RTL fixture.

Exit 0: all four contracts pass. Exit 1: observed behavioral regression.
Exit 2: unsupported input, build/runtime error, or incomplete/invalid evidence.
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
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_IMAGE = "sha256:2fbd68977bceccd743a0b95d69bd5724f2841938afe0c20fb9c6ffbaf9f6c003"
INPUTS = (
    "tools/check_at24_candidate.py", "tools/at24_candidate_contract.py",
    "tools/audit_eeprom_breakpoint_traces.py", "experiments/at24_candidate_source.py",
    "experiments/at24_driver_source.py", "experiments/at24_driver_shim.c",
    "experiments/eeprom_breakpoint.py", "test/test_at24_candidate_rtl.py",
    "test/test_eeprom_breakpoint.py", "test/test_programmable_output.py",
    "tools/protocol_program.py", "tools/uart_program.py", "test/tb.v",
    "src/project.v", "src/programmable_output.v",
)
CASE_IDS = ("instant_ready", "normal_wakeup", "delayed_wakeup", "permanently_busy")
LIMITS = [
    "Three isolated native C helpers and platform shims; not a full Zephyr build or target CPU.",
    "Only edits inside the three supported helpers of the pinned driver are accepted.",
    "One-byte write/read at address 0x50, offset 3, value 0xCA; 2 ms modeled programming.",
    "Requested sleeps must be 1 ms; fixture supplies 1 or 5 ms wake-up under a 13.1 ms core budget.",
    "Host-assisted bounded I2C frontend with scripted model selection; no physical measurement.",
    "Pass means these four contracts hold, not general driver correctness or superior debugging.",
]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def render(report, path):
    lines = ["# AT24 candidate regression result", "", "**" + report["status"] + "**", "",
             "Candidate SHA-256: `" + report["candidate_sha256"] + "`", "",
             "| Condition | Result | Read return | Read attempts |", "|---|---|---:|---:|"]
    for row in report.get("cases", []):
        observed = row.get("observed", {})
        final = observed.get("native_final") or {}
        lines.append("| %s | %s | %s | %s |" % (row["case_id"], row["verdict"],
                     final.get("read_ret", "n/a"), final.get("read_attempts", "n/a")))
    for row in report.get("cases", []):
        if row.get("failures"):
            lines += ["", "## " + row["case_id"], ""]
            lines += ["- " + failure["message"] for failure in row["failures"]]
    lines += ["", "Use the delayed-wakeup trace to inspect whether an error return occurs after",
              "the device has finished programming but before the driver makes another attempt.",
              "The permanently-busy case checks that the helper still reports failure.",
              "The first model disagreement and independently decoded bus traffic are in report.json.",
              "", "## Scope", ""] + ["- " + limit for limit in LIMITS]
    if report.get("error"):
        lines += ["", "Error: " + report["error"]]
    path.write_text("\n".join(lines) + "\n")


def inside(args):
    output = args.output.resolve()
    if ROOT / "build" not in output.parents:
        raise ValueError("Output must be a fresh directory below build/")
    output.mkdir(parents=True, exist_ok=False)
    report = dict(schema="at24-candidate-regression-v1", status="incomplete", limits=LIMITS,
                  candidate_sha256=sha(args.candidate),
                  source_sha256={name: sha(ROOT / name) for name in INPUTS})
    write(output / "report.json", report)
    exit_code = 2
    try:
        sys.path.insert(0, str(ROOT))
        from experiments.at24_candidate_source import build_candidate
        from tools.at24_candidate_contract import assess_case
        manifest = build_candidate(output / "drivers", args.candidate, args.driver_source_dir)
        report["driver_manifest"] = manifest
        before = {str(p.relative_to(output)): sha(p) for p in (output / "drivers").rglob("*")
                  if p.is_file()}
        makefile = output / "Makefile"
        makefile.write_text("\n".join([
            "SIM = icarus", "TOPLEVEL_LANG = verilog", "TOPLEVEL = tb",
            "COCOTB_TEST_MODULES = test_at24_candidate_rtl",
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
                   AT24_CANDIDATE_OUTPUT=str(output), COCOTB_RANDOM_SEED="20261002",
                   PYTHONUNBUFFERED="1", PYTHONDONTWRITEBYTECODE="1")
        xml = output / "results.xml"
        command = ["make", "-C", str(output), "-f", str(makefile), "sim", "PYTHON=" + sys.executable,
                   "COCOTB_RESULTS_FILE=" + str(xml), "SIM_BUILD=" + str(output / "sim_build"),
                   "CMD=/opt/oss-cad-suite/bin/iverilog", "ICARUS_BIN_DIR=/opt/reviewer/icarus-bin"]
        report["command"] = command
        started = time.monotonic()
        with (output / "simulation.log").open("w") as log:
            process = subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT,
                                       start_new_session=True)
            try:
                process.wait(timeout=600)
            except (subprocess.TimeoutExpired, KeyboardInterrupt):
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
                raise RuntimeError("Simulation exceeded its wall-time budget or was interrupted")
        report["elapsed_seconds"] = round(time.monotonic() - started, 3)
        tests = list(ET.parse(xml).iter("testcase"))
        if not (process.returncode == 0 and len(tests) == 1
                and tests[0].get("name") == "candidate_at24_public_pin_regression"
                and tests[0].get("classname") == "test_at24_candidate_rtl"
                and not any(tests[0].find(tag) is not None for tag in ("failure", "error", "skipped"))):
            raise RuntimeError("Simulation did not complete the candidate suite; see simulation.log")
        rows = json.loads((output / "observations.json").read_text())
        if tuple(row["spec"]["id"] for row in rows) != CASE_IDS:
            raise RuntimeError("Missing, reordered, or extra candidate conditions")
        report["cases"] = [assess_case(row["spec"], json.loads((output / row["trace"]).read_text()),
                                      row["runtime"]) for row in rows]
        report["sources_unchanged"] = report["source_sha256"] == {
            name: sha(ROOT / name) for name in INPUTS}
        report["drivers_unchanged"] = all(sha(output / name) == digest for name, digest in before.items())
        report["candidate_unchanged"] = sha(args.candidate) == report["candidate_sha256"]
        if not all(report[name] for name in ("sources_unchanged", "drivers_unchanged", "candidate_unchanged")):
            raise RuntimeError("An input or compiled artifact changed during execution")
        if any(row["verdict"] == "execution_or_evidence_failure" for row in report["cases"]):
            report["status"] = "error"
        elif all(row["passed"] for row in report["cases"]):
            report["status"], exit_code = "passed", 0
        else:
            report["status"], exit_code = "rejected", 1
    except Exception as error:
        report.update(status="error", error=str(error))
    report["exit_code"] = exit_code
    report["artifacts"] = {str(p.relative_to(output)): sha(p) for p in output.rglob("*")
                           if p.is_file() and p.name not in ("report.json", "summary.md")
                           and "sim_build" not in p.parts}
    write(output / "report.json", report)
    render(report, output / "summary.md")
    print(json.dumps(dict(status=report["status"], exit_code=exit_code)), flush=True)
    return exit_code


def host(args):
    output = args.output.resolve()
    candidate = args.candidate.resolve(strict=True)
    if ROOT / "build" not in output.parents:
        raise ValueError("Use a fresh output below this repository's build/")
    output.mkdir(parents=True, exist_ok=False)
    source = output / "source"
    source.mkdir()
    for name in INPUTS:
        destination = source / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes((ROOT / name).read_bytes())
    (source / "build").mkdir()
    copied = output / "candidate.c"
    copied.write_bytes(candidate.read_bytes())
    socket = Path.home() / ".docker/run/docker.sock"
    if not socket.exists():
        socket = Path("/var/run/docker.sock")
    if not socket.exists():
        raise RuntimeError("Start local Docker Desktop; a local Unix socket is required")
    docker = ["docker", "--host", "unix://" + str(socket)]
    image = json.loads(subprocess.check_output(docker + ["image", "inspect", args.image], text=True))[0]
    if image["Architecture"] != "arm64" or image["Os"] != "linux":
        raise RuntimeError("Use the pinned Linux ARM64 reviewer runtime")
    write(output / "container-image.json", image)
    command = docker + ["create", "--pull", "never", "--platform", "linux/arm64", "--init",
                        "--user", "%d:%d" % (os.getuid(), os.getgid()), "--network", "none", "--read-only",
                        "--tmpfs", "/tmp:rw,nosuid,nodev,size=512m,mode=1777",
                        "--tmpfs", "/work/build:rw,nosuid,nodev,size=512m,mode=1777",
                        "--mount", "type=bind,source=%s,target=/work,readonly" % source,
                        "--mount", "type=bind,source=%s,target=/input/candidate.c,readonly" % copied,
                        "--mount", "type=bind,source=%s,target=/work/build/candidate-output" % output,
                        "--mount", "type=bind,source=%s,target=/work/build/candidate-output/source,readonly" % source,
                        "--mount", "type=bind,source=%s,target=/work/build/candidate-output/candidate.c,readonly" % copied,
                        "--workdir", "/work", "--env", "PYTHONDONTWRITEBYTECODE=1",
                        "--env", "PYTHONUNBUFFERED=1"]
    source_cache = "/opt/reviewer/eeprom-sources"
    if args.driver_source_dir:
        source_cache = "/input-cache"
        command += ["--mount", "type=bind,source=%s,target=/input-cache,readonly" % args.driver_source_dir.resolve()]
    command += ["--entrypoint", "/usr/local/bin/python3", image["Id"],
                "/work/tools/check_at24_candidate.py", "--inside", "--candidate", "/input/candidate.c",
                "--output", "/work/build/candidate-output/result", "--driver-source-dir", source_cache]
    identifier = subprocess.check_output(command, text=True).strip()
    launch = dict(container_id=identifier, command=command, image_id=image["Id"],
                  candidate_path=str(candidate), candidate_sha256=sha(copied),
                  source_revision=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                  source_sha256={name: sha(source / name) for name in INPUTS},
                  identity="Exact copied file hashes; working files may differ from Git HEAD.")
    write(output / "host-launch.json", launch)
    write(output / "container-config.json", json.loads(subprocess.check_output(docker + ["inspect", identifier], text=True)))
    try:
        print("Testing candidate " + sha(copied)[:12] + "; evidence: " + str(output), flush=True)
        with (output / "container.log").open("w") as log:
            subprocess.run(docker + ["start", "--attach", identifier], stdout=log,
                           stderr=subprocess.STDOUT, timeout=660)
    finally:
        state = json.loads(subprocess.check_output(docker + ["inspect", identifier], text=True))[0]
        if state["State"]["Running"]:
            subprocess.run(docker + ["stop", "--time", "5", identifier], check=True, stdout=subprocess.DEVNULL)
            state = json.loads(subprocess.check_output(docker + ["inspect", identifier], text=True))[0]
        write(output / "container-final.json", state)
        subprocess.run(docker + ["rm", identifier], check=True, stdout=subprocess.DEVNULL)
    result_path = output / "result/report.json"
    report = json.loads(result_path.read_text()) if result_path.exists() else {}
    code = state["State"]["ExitCode"]
    unchanged = launch["source_sha256"] == {name: sha(source / name) for name in INPUTS}
    bound = (report.get("source_sha256") == launch["source_sha256"] and unchanged
             and report.get("candidate_sha256") == launch["candidate_sha256"] == sha(copied))
    if code not in (0, 1, 2) or report.get("exit_code") != code or not bound:
        code = 2
    write(output / "host-finish.json", dict(exit_code=code, container_exit_code=state["State"]["ExitCode"],
                                            removed=True, inputs_bound=bound,
                                            report_sha256=sha(result_path) if result_path.exists() else None))
    print("Result: " + report.get("status", "error") + "; " + str(output / "result/summary.md"))
    return code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--image", default=DEFAULT_IMAGE, help="Locally cached reviewer image (never pulled)")
    parser.add_argument("--driver-source-dir", type=Path, help="Verified offline old/fixed sources and Apache license")
    parser.add_argument("--inside", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        return inside(args) if args.inside else host(args)
    except (Exception, KeyboardInterrupt) as error:
        print("Candidate check error: " + str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
