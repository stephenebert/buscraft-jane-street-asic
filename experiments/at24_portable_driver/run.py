#!/usr/bin/env python3
"""Check a complete portable AT24 driver via documented callbacks and RTL pins.

Exit 0: three behavioral contracts pass; 1: observed regression;
2: unsupported input, compile/runtime failure or invalid/incomplete evidence.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
HERE = "experiments/at24_portable_driver/"
IMAGE = "sha256:2fbd68977bceccd743a0b95d69bd5724f2841938afe0c20fb9c6ffbaf9f6c003"
INPUTS = tuple(HERE + name for name in ("README.md", "sources.json", "run.py", "bridge.c", "bench.py", "audit.py")) + (
    "tools/audit_eeprom_breakpoint_traces.py", "tools/at24_candidate_contract.py",
    "experiments/eeprom_breakpoint.py", "test/test_eeprom_breakpoint.py",
    "test/test_programmable_output.py", "tools/protocol_program.py", "tools/uart_program.py",
    "test/tb.v", "src/project.v", "src/programmable_output.v",
)
CASE_IDS = ("instant_ready", "normal_busy", "permanently_busy")
LIMITS = [
    "Complete portable C library with documented callbacks; not a Zephyr kernel or target CPU.",
    "Only one-byte offset-3/address-0x50 write/read and bounded 0..10 ms callback delays.",
    "2 ms modeled programming after observed wire STOP; not general AT24-family qualification.",
    "Host-assisted digital RTL frontend; no hardware, silicon, comparative advantage or novelty claim.",
    "Scripted paired model choice, not a human productivity or interactive usability study.",
]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n")


def source_pins():
    return json.loads((ROOT / HERE / "sources.json").read_text())


def verified_cache(directory):
    pins = source_pins()
    for name, expected in pins["files"].items():
        if sha(directory / name) != expected:
            raise ValueError("Pinned upstream source mismatch: " + name)
    return pins


def build_driver(output, candidate, cache):
    pins = verified_cache(cache)
    output.mkdir()
    source = output / "candidate.c"
    source.write_bytes(candidate.read_bytes())
    header = output / "driver_at24cxx.h"
    header.write_bytes((cache / "src/driver_at24cxx.h").read_bytes())
    (output / "LICENSE.MIT").write_bytes((cache / "LICENSE").read_bytes())
    bridge = output / "bridge.c"
    bridge.write_bytes((ROOT / HERE / "bridge.c").read_bytes())
    (output / "ATTRIBUTION.txt").write_text(
        "Base driver: LibDriver AT24CXX, Shifeng Li / LibDriver, MIT.\n"
        "The complete supplied candidate.c is compiled as its own translation unit.\n"
        "Candidate modifications, if any, are user-supplied and not attributed to LibDriver.\n"
        "bridge.c is this project's Apache-2.0 callback adapter.\n"
        "Upstream revision: " + pins["revision"] + "\n")
    compiler = Path(shutil.which("cc")).resolve()
    binary = output / "at24-portable"
    command = [str(compiler), "-std=c99", "-O0", "-Wall", "-Wextra", "-Werror",
               "-I", str(output), str(source), str(bridge), "-o", str(binary)]
    record = dict(upstream=pins, complete_translation_unit=True, helper_extraction=False,
                  candidate_sha256=sha(source),
                  matches_upstream=sha(source) == pins["files"]["src/driver_at24cxx.c"],
                  compile_command=command, compiler_sha256=sha(compiler),
                  compiler_version=subprocess.check_output([str(compiler), "--version"], text=True),
                  inputs={name: sha(output / name) for name in ("candidate.c", "driver_at24cxx.h", "bridge.c", "LICENSE.MIT")})
    save(output / "manifest.json", record)
    compiled = subprocess.run(command, capture_output=True, text=True, timeout=30)
    (output / "compiler.log").write_text(compiled.stdout + compiled.stderr)
    record.update(compile_returncode=compiled.returncode)
    if compiled.returncode == 0:
        record["binary_sha256"] = sha(binary)
    save(output / "manifest.json", record)
    if compiled.returncode:
        raise RuntimeError("Whole driver compilation failed; compiler.log preserved")
    return record


def render(report, path):
    lines = ["# Whole portable AT24 driver result", "", "**" + report["status"] + "**", "",
             "Candidate SHA-256: `" + report["candidate_sha256"] + "`", "",
             "| Condition | Verdict | Read return | Byte | Requested delay (ms) |", "|---|---|---:|---:|---|"]
    for case in report.get("cases", []):
        lines.append("| %s | %s | %s | 0x%02X | %s |" % (
            case["case_id"], "pass" if case["passed"] else "regression", case["final"]["read_ret"],
            case["final"]["read_byte"], ", ".join(str(d["requested_ms"]) for d in case["delays"])))
    for case in report.get("cases", []):
        for reason in case["failures"]:
            lines.append("\n" + case["case_id"] + ": " + reason)
    if report.get("error"):
        lines += ["", "Error: " + report["error"]]
    lines += ["", "## Scope", ""] + ["- " + item for item in LIMITS]
    path.write_text("\n".join(lines) + "\n")


def inside(args):
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    report = dict(schema="at24-portable-driver-v1", status="incomplete", limits=LIMITS,
                  candidate_sha256=sha(args.candidate),
                  source_sha256={name: sha(ROOT/name) for name in INPUTS})
    save(output / "report.json", report)
    code = 2
    try:
        report["driver"] = build_driver(output / "driver", args.candidate, args.source_cache)
        driver_hashes = {str(p.relative_to(output)): sha(p) for p in (output / "driver").rglob("*") if p.is_file()}
        makefile = output / "Makefile"
        makefile.write_text("\n".join([
            "SIM = icarus", "TOPLEVEL_LANG = verilog", "TOPLEVEL = tb",
            "COCOTB_TEST_MODULES = experiments.at24_portable_driver.bench",
            "VERILOG_SOURCES = " + " ".join(str(ROOT/name) for name in
                                           ("src/programmable_output.v", "src/project.v", "test/tb.v")),
            "COMPILE_ARGS += -g2012", "include $(shell cocotb-config --makefiles)/Makefile.sim", "",
        ]))
        env = os.environ.copy()
        for key in ("COCOTB_TESTCASE", "TESTCASE", "COCOTB_TEST_FILTER", "GATES", "VERILOG_SOURCES",
                    "SIM_BUILD", "COCOTB_RESULTS_FILE", "COCOTB_TEST_MODULES", "MODULE", "TOPLEVEL", "SIM"):
            env.pop(key, None)
        env.update(PYTHONPATH=os.pathsep.join((str(ROOT), str(ROOT/"test"))),
                   PORTABLE_AT24_OUTPUT=str(output), COCOTB_RANDOM_SEED="20261002",
                   PYTHONUNBUFFERED="1", PYTHONDONTWRITEBYTECODE="1")
        xml = output / "results.xml"
        command = ["make", "-C", str(output), "-f", str(makefile), "sim", "PYTHON="+sys.executable,
                   "COCOTB_RESULTS_FILE="+str(xml), "SIM_BUILD="+str(output/"sim_build"),
                   "CMD=/opt/oss-cad-suite/bin/iverilog", "ICARUS_BIN_DIR=/opt/reviewer/icarus-bin"]
        report["simulation_command"] = command
        start = time.monotonic()
        with (output/"simulation.log").open("w") as log:
            process = subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            try:
                process.wait(timeout=600)
            except (subprocess.TimeoutExpired, KeyboardInterrupt):
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
                raise RuntimeError("Simulation timeout/interruption; retained partial evidence")
        report["elapsed_seconds"] = round(time.monotonic()-start, 3)
        tests = list(ET.parse(xml).iter("testcase"))
        if (process.returncode != 0 or len(tests) != 1
                or tests[0].get("name") != "portable_at24_public_pin_regression"
                or tests[0].get("classname") != "experiments.at24_portable_driver.bench"
                or any(tests[0].find(tag) is not None for tag in ("failure", "error", "skipped"))):
            raise RuntimeError("Complete expected cocotb suite did not pass")
        rows = json.loads((output/"observations.json").read_text())
        if tuple(row["spec"]["id"] for row in rows) != CASE_IDS:
            raise RuntimeError("Missing, extra or reordered case identities")
        sys.path.insert(0, str(ROOT))
        from experiments.at24_portable_driver.audit import audit_case, corruption_controls
        traces = [json.loads((output/row["trace"]).read_text()) for row in rows]
        report["cases"] = [audit_case(row, trace) for row, trace in zip(rows, traces)]
        report["audit_controls"] = corruption_controls(rows, traces)
        report["positive_checks"] = sum(case["checks"] for case in report["cases"])
        report["inputs_unchanged"] = report["source_sha256"] == {name: sha(ROOT/name) for name in INPUTS}
        report["driver_unchanged"] = driver_hashes == {name: sha(output/name) for name in driver_hashes}
        report["candidate_unchanged"] = sha(args.candidate) == report["candidate_sha256"]
        verified_cache(args.source_cache)
        if not all(report[key] for key in ("inputs_unchanged", "driver_unchanged", "candidate_unchanged")):
            raise RuntimeError("An immutable input changed during the run")
        passed = all(case["passed"] for case in report["cases"])
        report["status"], code = ("passed", 0) if passed else ("rejected", 1)
    except Exception as error:
        report.update(status="error", error=str(error))
    report["exit_code"] = code
    report["artifacts"] = {str(p.relative_to(output)): sha(p) for p in output.rglob("*")
                           if p.is_file() and p.name not in ("report.json", "summary.md") and "sim_build" not in p.parts}
    save(output/"report.json", report)
    render(report, output/"summary.md")
    print(json.dumps(dict(status=report["status"], exit_code=code, error=report.get("error"))), flush=True)
    return code


def host(args):
    output = args.output.resolve()
    if ROOT/"build" not in output.parents or not output.name.startswith("at24-portable-driver-"):
        raise ValueError("Use a fresh build/at24-portable-driver-* output directory")
    output.mkdir(parents=True, exist_ok=False)
    upstream = output/"upstream"
    upstream.mkdir()
    pins = source_pins()
    for name, expected in pins["files"].items():
        if args.source_cache:
            payload = (args.source_cache/name).read_bytes()
        else:
            url = "https://raw.githubusercontent.com/libdriver/at24cxx/"+pins["revision"]+"/"+name
            payload = urllib.request.urlopen(url, timeout=30).read()
        if hashlib.sha256(payload).hexdigest() != expected:
            raise ValueError("Upstream source hash mismatch: "+name)
        target = upstream/name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
    candidate = args.candidate.resolve(strict=True) if args.candidate else upstream/"src/driver_at24cxx.c"
    copied = output/"candidate.c"
    copied.write_bytes(candidate.read_bytes())
    source = output/"source"
    source.mkdir()
    for name in INPUTS:
        target = source/name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT/name).read_bytes())
    (source/"build").mkdir()
    socket = Path.home()/".docker/run/docker.sock"
    if not socket.exists():
        raise RuntimeError("Expected local Docker Unix socket is unavailable")
    docker = ["docker", "--host", "unix://"+str(socket)]
    image = json.loads(subprocess.check_output(docker+["image", "inspect", args.image], text=True, timeout=10))[0]
    if image["Architecture"] != "arm64" or image["Os"] != "linux":
        raise RuntimeError("Expected cached Linux ARM64 reviewer runtime")
    save(output/"container-image.json", image)
    target = "/work/build/portable-output"
    command = docker+["create", "--pull", "never", "--platform", "linux/arm64", "--init",
        "--user", "%d:%d" % (os.getuid(), os.getgid()), "--network", "none", "--read-only",
        "--tmpfs", "/tmp:rw,nosuid,nodev,size=512m,mode=1777",
        "--tmpfs", "/work/build:rw,nosuid,nodev,size=512m,mode=1777",
        "--mount", "type=bind,source=%s,target=/work,readonly" % source,
        "--mount", "type=bind,source=%s,target=%s" % (output,target),
        "--mount", "type=bind,source=%s,target=%s/source,readonly" % (source,target),
        "--mount", "type=bind,source=%s,target=%s/upstream,readonly" % (upstream,target),
        "--mount", "type=bind,source=%s,target=%s/candidate.c,readonly" % (copied,target),
        "--workdir", "/work", "--env", "PYTHONDONTWRITEBYTECODE=1", "--env", "PYTHONUNBUFFERED=1",
        "--entrypoint", "/usr/local/bin/python3", image["Id"], "/work/"+HERE+"run.py", "--inside",
        "--candidate", target+"/candidate.c", "--source-cache", target+"/upstream", "--output", target+"/result"]
    identifier = subprocess.check_output(command, text=True).strip()
    launch = dict(container_id=identifier, command=command, image_id=image["Id"],
                  candidate_path=str(candidate), candidate_sha256=sha(copied),
                  source_revision=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                  source_sha256={name: sha(source/name) for name in INPUTS},
                  identity="Copied file hashes, including uncommitted new experiment files; Git HEAD is context only.")
    save(output/"host-launch.json", launch)
    save(output/"container-config.json", json.loads(subprocess.check_output(docker+["inspect", identifier], text=True)))
    try:
        print("Running whole driver "+sha(copied)[:12]+"; "+str(output), flush=True)
        with (output/"container.log").open("w") as log:
            subprocess.run(docker+["start", "--attach", identifier], stdout=log, stderr=subprocess.STDOUT, timeout=660)
    finally:
        state = json.loads(subprocess.check_output(docker+["inspect", identifier], text=True))[0]
        if state["State"]["Running"]:
            subprocess.run(docker+["stop", "--time", "5", identifier], check=True, stdout=subprocess.DEVNULL)
            state = json.loads(subprocess.check_output(docker+["inspect", identifier], text=True))[0]
        save(output/"container-final.json", state)
        subprocess.run(docker+["rm", identifier], check=True, stdout=subprocess.DEVNULL)
    path = output/"result/report.json"
    report = json.loads(path.read_text()) if path.exists() else {}
    code = state["State"]["ExitCode"]
    bound = (launch["source_sha256"] == {name: sha(source/name) for name in INPUTS}
             == report.get("source_sha256")
             and launch["candidate_sha256"] == sha(copied) == report.get("candidate_sha256"))
    original_unchanged = launch["source_sha256"] == {name: sha(ROOT/name) for name in INPUTS}
    if code not in (0,1,2) or code != report.get("exit_code") or not bound or not original_unchanged:
        code = 2
    save(output/"host-finish.json", dict(exit_code=code, container_exit_code=state["State"]["ExitCode"],
                                      inputs_bound=bound, original_sources_unchanged=original_unchanged,
                                      removed=True, report_sha256=sha(path) if path.exists() else None))
    print(json.dumps(dict(status=report.get("status","error"), exit_code=code, error=report.get("error"))), flush=True)
    return code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, help="Complete external driver C source; default pinned upstream")
    parser.add_argument("--source-cache", type=Path, help="Offline exact upstream source/header/license directory")
    parser.add_argument("--image", default=IMAGE)
    parser.add_argument("--inside", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        return inside(args) if args.inside else host(args)
    except (Exception, KeyboardInterrupt) as error:
        print("Portable driver gate error: "+str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
