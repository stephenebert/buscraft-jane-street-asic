#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Run the frozen causal-link matrix locally with offline immutable inputs.

Success here means execution completed. The independent auditor evaluates
causal adequacy and the directed-intervention comparator separately.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
HERE = "experiments/causal_link"
ORIGINAL = "experiments/mcp23017_autonomous"
IMAGE = "sha256:2865102e90dd6dcb7295bb74f0a0d6f486e33621f386987c1ffb97dad970e80f"
INPUTS = ("src/project.v", "src/programmable_output.v", "test/test_programmable_output.py",
          "tools/uart_program.py", "tools/protocol_program.py", "LICENSE") + tuple(
              ORIGINAL + "/" + name for name in
              ("program.py", "bench.py", "peer.py", "tb.v", "native.py", "shim.c", "audit.py")) + tuple(
              HERE + "/" + name for name in ("plan.json", "bench.py", "run.py"))


def save(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inside(output, cache):
    from experiments.mcp23017_autonomous.native import build
    build(cache, output / "native")
    make = output / "Makefile"
    make.write_text("\n".join([
        "SIM = icarus", "TOPLEVEL_LANG = verilog", "TOPLEVEL = tb",
        "COCOTB_TEST_MODULES = experiments.causal_link.bench",
        "VERILOG_SOURCES = " + " ".join(str(ROOT / name) for name in (
            "src/programmable_output.v", "src/project.v", ORIGINAL + "/tb.v")),
        "COMPILE_ARGS += -g2012", "include $(shell cocotb-config --makefiles)/Makefile.sim", ""]))
    env = os.environ.copy()
    for key in ("COCOTB_TESTCASE", "TESTCASE", "COCOTB_TEST_FILTER", "GATES", "VERILOG_SOURCES",
                "SIM_BUILD", "COCOTB_RESULTS_FILE", "COCOTB_TEST_MODULES", "MODULE", "TOPLEVEL", "SIM"):
        env.pop(key, None)
    env.update(PYTHONPATH=os.pathsep.join((str(ROOT), str(ROOT / "test"))),
               CAUSAL_LINK_OUTPUT=str(output), CAUSAL_LINK_NATIVE=str(output / "native"),
               CAUSAL_LINK_PLAN=str(ROOT / HERE / "plan.json"), COCOTB_RANDOM_SEED="20261004")
    xml = output / "results.xml"
    command = ["make", "-C", str(output), "-f", str(make), "sim", "PYTHON=" + sys.executable,
               "COCOTB_RESULTS_FILE=" + str(xml), "SIM_BUILD=" + str(output / "sim_build"),
               "CMD=/opt/oss-cad-suite/bin/iverilog", "ICARUS_BIN_DIR=/opt/reviewer/icarus-bin"]
    with (output / "simulation.log").open("w") as log:
        proc = subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=900)
    cases = list(ET.parse(xml).iter("testcase")) if xml.exists() else []
    passed = proc.returncode == 0 and len(cases) == 1 and not any(
        cases[0].find(tag) is not None for tag in ("failure", "error", "skipped"))
    save(output / "execution.json", dict(command=command, returncode=proc.returncode,
        suite_passed=passed, scope="execution completion only; causal conclusions require independent audit"))
    if not passed:
        raise RuntimeError("Frozen matrix did not complete; inspect retained simulation.log")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source-cache", type=Path, required=True)
    parser.add_argument("--inside", action="store_true")
    args = parser.parse_args()
    output, cache = args.output.resolve(), args.source_cache.resolve(strict=True)
    sys.path.insert(0, str(ROOT))
    from experiments.mcp23017_autonomous.native import SOURCES, validate
    validate(cache)
    if args.inside:
        inside(output, cache)
        return 0
    if ROOT / "build" not in output.parents or not output.name.startswith("causal-link-"):
        raise ValueError("Use a new build/causal-link-* output directory")
    hashes = {name: digest(ROOT / name) for name in INPUTS}
    output.mkdir(parents=True, exist_ok=False)
    source = output / "source"
    for name in INPUTS:
        destination = source / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes((ROOT / name).read_bytes())
    save(output / "source-manifest.json", hashes)
    (output / "plan.json").write_bytes((ROOT / HERE / "plan.json").read_bytes())
    upstream = output / "upstream"
    upstream.mkdir()
    for name in [entry[0] for entry in SOURCES.values()] + ["Linux-GPL-2.0.txt"]:
        (upstream / name).write_bytes((cache / name).read_bytes())
    docker = ["docker", "--host", "unix://" + str(Path.home() / ".docker/run/docker.sock")]
    image = json.loads(subprocess.check_output(docker + ["image", "inspect", IMAGE], text=True))[0]
    assert image["Architecture"] == "arm64" and image["Os"] == "linux"
    save(output / "image.json", image)
    command = docker + ["run", "--rm", "--pull", "never", "--platform", "linux/arm64", "--init",
        "--user", "%d:%d" % (os.getuid(), os.getgid()), "--network", "none", "--read-only",
        "--tmpfs", "/tmp:rw,nosuid,nodev,size=512m,mode=1777",
        "--mount", "type=bind,source=%s,target=/work,readonly" % source,
        "--mount", "type=bind,source=%s,target=/upstream,readonly" % upstream,
        "--mount", "type=bind,source=%s,target=/out" % output, "--workdir", "/work",
        "--env", "PYTHONDONTWRITEBYTECODE=1", "--entrypoint", "/usr/local/bin/python3", IMAGE,
        "/work/" + HERE + "/run.py", "--inside", "--output", "/out", "--source-cache", "/upstream"]
    save(output / "command.json", command)
    with (output / "container.log").open("w") as log:
        proc = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=960)
    unchanged = hashes == {name: digest(ROOT / name) for name in INPUTS}
    save(output / "finish.json", dict(returncode=proc.returncode, sources_unchanged=unchanged,
        causal_audit="not performed by runner"))
    return proc.returncode if unchanged else 2


if __name__ == "__main__":
    raise SystemExit(main())
