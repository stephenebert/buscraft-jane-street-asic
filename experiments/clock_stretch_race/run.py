#!/usr/bin/env python3
"""Run the frozen CPU-only matrix using the cached local reviewer container."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
HERE = "experiments/clock_stretch_race"
IMAGE = "sha256:2fbd68977bceccd743a0b95d69bd5724f2841938afe0c20fb9c6ffbaf9f6c003"
INPUTS = ("src/project.v", "src/programmable_output.v", "test/test_programmable_output.py",
          "tools/uart_program.py", "tools/protocol_program.py") + tuple(
              HERE + "/" + p for p in ("README.md", "tb.v", "bench.py", "program.py", "run.py"))


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def save(p, obj):
    p.write_text(json.dumps(obj, indent=2) + "\n")


def inside(output, cache):
    manifest = json.loads((cache / "manifest.json").read_text())
    for path, entry in manifest["files"].items():
        assert sha(cache / path) == entry["sha256"], path
    rows = []
    for revision in ("old", "fixed"):
        dst = output / revision
        dst.mkdir()
        rtl = cache / revision / "rtl/verilog"
        make = dst / "Makefile"
        make.write_text("\n".join([
            "SIM = icarus", "TOPLEVEL_LANG = verilog", "TOPLEVEL = tb",
            "COCOTB_TEST_MODULES = experiments.clock_stretch_race.bench",
            "VERILOG_SOURCES = " + " ".join(str(p) for p in (
                ROOT/"src/programmable_output.v", ROOT/"src/project.v",
                rtl/"i2c_master_bit_ctrl.v", ROOT/HERE/"tb.v")),
            "COMPILE_ARGS += -g2012 -I" + str(rtl),
            "include $(shell cocotb-config --makefiles)/Makefile.sim", ""]))
        env = os.environ.copy()
        for key in ("COCOTB_TESTCASE", "TESTCASE", "COCOTB_TEST_FILTER", "GATES", "VERILOG_SOURCES",
                    "SIM_BUILD", "COCOTB_RESULTS_FILE", "COCOTB_TEST_MODULES", "MODULE", "TOPLEVEL", "SIM"):
            env.pop(key, None)
        env.update(PYTHONPATH=os.pathsep.join((str(ROOT), str(ROOT/"test"))),
                   STRETCH_OUTPUT=str(dst), COCOTB_RANDOM_SEED="20261003")
        xml = dst / "results.xml"
        cmd = ["make", "-C", str(dst), "-f", str(make), "sim", "PYTHON="+sys.executable,
               "COCOTB_RESULTS_FILE="+str(xml), "SIM_BUILD="+str(dst/"sim_build"),
               "CMD=/opt/oss-cad-suite/bin/iverilog", "ICARUS_BIN_DIR=/opt/reviewer/icarus-bin"]
        with (dst/"simulation.log").open("w") as log:
            process = subprocess.run(cmd, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=300)
        tests = list(ET.parse(xml).iter("testcase")) if xml.exists() else []
        passed = process.returncode == 0 and len(tests) == 1 and not any(
            tests[0].find(tag) is not None for tag in ("failure", "error", "skipped"))
        rows.append(dict(revision=revision, command=cmd, returncode=process.returncode, suite_passed=passed))
        save(output/"execution.json", rows)
        if not passed:
            raise RuntimeError(revision + " simulation did not finish the required suite")
    return 0


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--source-cache", required=True, type=Path,
                   help="Explicit offline Freecores cache with manifest.json and original old/fixed RTL")
    p.add_argument("--inside", action="store_true")
    args = p.parse_args()
    output = args.output.resolve()
    cache = args.source_cache.resolve(strict=True)
    if args.inside:
        return inside(output, cache)
    if ROOT/"build" not in output.parents or not output.name.startswith("clock-stretch-race-"):
        raise ValueError("Use a fresh build/clock-stretch-race-* output")
    output.mkdir(parents=True, exist_ok=False)
    manifest_path = cache/"manifest.json"
    if not manifest_path.is_file():
        raise ValueError("Freecores source cache lacks manifest.json: " + str(cache))
    upstream_manifest = json.loads(manifest_path.read_text())
    assert upstream_manifest["revision"] == {
        "old": "48d70f0d7bff743b258832ec728bec203c431bd6",
        "fixed": "8d3edbcfeec0689b4cd354c9987c1e48bd5dfb6e"}
    upstream = output/"upstream"
    upstream.mkdir()
    (upstream/"manifest.json").write_bytes(manifest_path.read_bytes())
    for name, entry in upstream_manifest["files"].items():
        relative = Path(name)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("Invalid cached source path")
        source = cache/relative
        if not source.is_file() or sha(source) != entry["sha256"]:
            raise ValueError("Missing or mismatched original upstream file: " + str(source))
        dest = upstream/relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(source.read_bytes())
    hashes = {path: sha(ROOT/path) for path in INPUTS}
    save(output/"source-manifest.json", hashes)
    runtime_source = output/"source"
    runtime_source.mkdir()
    for name in INPUTS:
        dest = runtime_source/name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes((ROOT/name).read_bytes())
    docker = ["docker", "--host", "unix://"+str(Path.home()/".docker/run/docker.sock")]
    image = json.loads(subprocess.check_output(docker+["image", "inspect", IMAGE], text=True))[0]
    assert image["Architecture"] == "arm64" and image["Os"] == "linux"
    save(output/"image.json", image)
    target = "/out"
    cmd = docker + ["run", "--rm", "--pull", "never", "--platform", "linux/arm64", "--init",
        "--user", "%d:%d" % (os.getuid(), os.getgid()), "--network", "none", "--read-only",
        "--tmpfs", "/tmp:rw,nosuid,nodev,size=512m,mode=1777",
        "--mount", "type=bind,source=%s,target=/work,readonly" % runtime_source,
        "--mount", "type=bind,source=%s,target=/upstream,readonly" % upstream,
        "--mount", "type=bind,source=%s,target=%s" % (output,target), "--workdir", "/work",
        "--env", "PYTHONDONTWRITEBYTECODE=1", "--entrypoint", "/usr/local/bin/python3",
        IMAGE, "/work/"+HERE+"/run.py", "--inside", "--output", target,
        "--source-cache", "/upstream"]
    save(output/"command.json", cmd)
    with (output/"container.log").open("w") as log:
        proc = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=660)
    unchanged = hashes == {path: sha(ROOT/path) for path in INPUTS}
    save(output/"finish.json", dict(returncode=proc.returncode, sources_unchanged=unchanged))
    return proc.returncode if unchanged else 2


if __name__ == "__main__":
    raise SystemExit(main())
