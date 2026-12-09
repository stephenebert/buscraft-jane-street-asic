#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Run the frozen conditional 84-case native gate in a local offline container.

Requires a passed independent qualification receipt for the exact firmware.
Uses a bus-isolated resolved-wire prefix followed by the unchanged coupled MCP
peer; this does not claim that MCP generated prefix responses. No reset or host
write occurs across that handoff. Audit acceptance is a separate operation.
"""
import argparse
import hashlib
import itertools
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
HERE = "experiments/robust_trigger"
PLAN_SHA = "9de9c1c701de2488504257006c74116369d40b550a8807a20c34e71c1d98d01b"
IMAGE = "protocol-emulator-reviewer:autonomous-v4-arm64"
def local_docker_host(value):
    url = urlsplit(value)
    if (not value.startswith("unix:///") or url.scheme != "unix" or url.netloc
            or not url.path.startswith("/") or url.query or url.fragment or "\x00" in url.path):
        raise argparse.ArgumentTypeError("Docker host must be unix:///absolute/socket/path")
    return value


def docker_command(host=None):
    """Select the local Desktop socket or standard Unix socket explicitly."""
    if host is None:
        desktop = Path.home() / ".docker/run/docker.sock"
        socket = desktop if desktop.exists() else Path("/var/run/docker.sock")
        host = "unix://" + str(socket)
    return ["docker", "--host", local_docker_host(host)]


def resolve_image(docker, requested):
    """Resolve an already-local tag once, then execute only the immutable ID."""
    if requested.startswith("sha256:"):
        identity = requested
    else:
        values = subprocess.check_output(docker + ["image", "ls", "--no-trunc", "--filter",
            "reference=" + requested, "--format", "{{.ID}}"], text=True).splitlines()
        identities = set(values)
        if len(identities) != 1:
            raise ValueError("Runtime image must resolve to exactly one already-local ID")
        identity = identities.pop()
    image = json.loads(subprocess.check_output(docker + ["image", "inspect", identity], text=True))[0]
    if image["Architecture"] != "arm64" or image["Os"] != "linux":
        raise ValueError("This receipt requires a Linux ARM64 reviewer runtime")
    if image["Id"] != identity:
        raise ValueError("Runtime identity changed during resolution")
    return image


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2) + "\n")


def inside(output, cache):
    from experiments.mcp23017_autonomous.native import build
    build(cache, output / "native")
    matrix = json.loads((output / "matrix.json").read_text())
    sources = (["src/programmable_output.v", "src/project.v"] if matrix["implementation"] == "ours" else
               ["vendor/src/tt_um_protocol_emulator.v", "vendor/src/tempo_core.v", "vendor/src/tempo_fifo.v"])
    top = "tt_um_stephen_ebert_protocol" if matrix["implementation"] == "ours" else "tt_um_protocol_emulator"
    (output / "tb.v").write_text("`timescale 1ps/1ps\nmodule tb;\nreg clk,rst_n,ena;reg[7:0]ui_in,uio_in;wire[7:0]uo_out,uio_out,uio_oe;\n" + top + " dut(.*);\nendmodule\n")
    make = output / "Makefile"
    make.write_text("\n".join(["SIM=icarus", "TOPLEVEL_LANG=verilog", "TOPLEVEL=tb",
        "COCOTB_TEST_MODULES=experiments.robust_trigger.native_bench",
        "VERILOG_SOURCES=" + " ".join(str(ROOT / s) for s in sources) + " " + str(output / "tb.v"),
        "COMPILE_ARGS += -g2012", "include $(shell cocotb-config --makefiles)/Makefile.sim", ""]))
    env = os.environ.copy()
    for key in ("COCOTB_TESTCASE", "TESTCASE", "COCOTB_TEST_FILTER", "GATES", "VERILOG_SOURCES",
                "SIM_BUILD", "COCOTB_RESULTS_FILE", "COCOTB_TEST_MODULES", "MODULE", "TOPLEVEL", "SIM"):
        env.pop(key, None)
    env.update(PYTHONPATH=os.pathsep.join((str(ROOT), str(ROOT / "test"))),
               ROBUST_NATIVE_OUTPUT=str(output), COCOTB_RANDOM_SEED="20261003")
    xml = output / "results.xml"
    command = ["make", "-C", str(output), "-f", str(make), "sim", "PYTHON=" + sys.executable,
        "COCOTB_RESULTS_FILE=" + str(xml), "SIM_BUILD=" + str(output / "sim_build"),
        "CMD=/opt/oss-cad-suite/bin/iverilog", "ICARUS_BIN_DIR=/opt/reviewer/icarus-bin"]
    with (output / "simulation.log").open("w") as log:
        result = subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=1800)
    cases = list(ET.parse(xml).iter("testcase")) if xml.exists() else []
    passed = result.returncode == 0 and len(cases) == 1 and not any(
        cases[0].find(tag) is not None for tag in ("failure", "error", "skipped"))
    save(output / "execution.json", dict(status="simulation_complete" if passed else "execution_failed",
        implementation=matrix["implementation"], cases=84, command=command,
        compiled_sources=sources, returncode=result.returncode, suite_passed=passed,
        scope="Bus-isolated resolved-wire prefix then unchanged coupled native peer; no state reset"))
    if not passed:
        raise RuntimeError("Inspect retained simulation.log and observations.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--implementation", choices=["ours", "tempo"], required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source-cache", type=Path, required=True)
    parser.add_argument("--qualification", type=Path)
    parser.add_argument("--qualification-audit", type=Path)
    parser.add_argument("--inside", action="store_true")
    parser.add_argument("--docker-host", type=local_docker_host, help="Absolute local unix:// Docker socket; defaults to detected local socket")
    parser.add_argument("--image", default=IMAGE, help="Already-local runtime image tag or immutable ID")
    args = parser.parse_args()
    output, cache = args.output.resolve(), args.source_cache.resolve(strict=True)
    if args.inside:
        inside(output, cache)
        return 0
    from experiments.mcp23017_autonomous.native import SOURCES, validate
    validate(cache)
    assert digest(ROOT / HERE / "plan.json") == PLAN_SHA
    assert args.qualification is not None and args.qualification_audit is not None
    qualified = args.qualification.resolve(strict=True)
    audit_path = args.qualification_audit.resolve(strict=True)
    audit = json.loads(audit_path.read_text())
    assert audit["status"] == "passed" and audit["passed_cases"] == 112 and audit["failed_cases"] == 0
    assert audit["implementation"] == args.implementation and audit["plan_sha256"] == PLAN_SHA
    for key, filename in (("observations_sha256", "observations.json"), ("firmware_sha256", "firmware.json"),
                          ("source_manifest_sha256", "source-manifest.json"), ("bench_sha256", "bench.v")):
        assert audit[key] == digest(qualified / filename), filename
    plan = json.loads((ROOT / HERE / "plan.json").read_text())
    firmware = json.loads((qualified / "firmware.json").read_text())["mcp"]
    recipe = next(r for r in plan["recipes"] if r["id"] == "mcp")
    cases = [dict(id=f"{args.implementation}-{prefix}-{variant}-h{half}-p{phase}",
                  implementation=args.implementation, prefix=prefix, variant=variant,
                  condition="during_intfb", half_period_clocks=half // 50000, phase_ns=phase // 1000)
        for prefix, variant, half, phase in itertools.product(plan["prefixes"], SOURCES,
            plan["controller_half_period_ps"], plan["source_phase_ps"])]
    assert len(cases) == 84
    if ROOT / "build" not in output.parents or not output.name.startswith("robust-trigger-native-"):
        raise ValueError("Use a fresh build/robust-trigger-native-* directory")
    output.mkdir(parents=True, exist_ok=False)
    save(output / "matrix.json", dict(implementation=args.implementation, recipe=recipe,
        program=firmware, cases=cases, scope="Identical isolated wire-prefix/idle-handoff fixture for both cores"))
    shutil.copyfile(ROOT / HERE / "plan.json", output / "plan.json")
    shutil.copyfile(audit_path, output / "qualification-audit.json")
    shutil.copyfile(qualified / "firmware.json", output / "qualification-firmware.json")
    names = [HERE + "/" + n for n in ("native_gate.py", "native_bench.py", "stimulus.py", "plan.json")]
    names += ["experiments/mcp23017_autonomous/" + n for n in ("bench.py", "peer.py", "native.py", "shim.c", "program.py", "audit.py")]
    names += ["test/test_programmable_output.py", "tools/protocol_program.py", "tools/uart_program.py", "LICENSE"]
    source_map = {n: ROOT / n for n in names}
    if args.implementation == "ours":
        for n in ("src/project.v", "src/programmable_output.v"):
            source_map[n] = ROOT / n
    else:
        for n in ("src/tt_um_protocol_emulator.v", "src/tempo_core.v", "src/tempo_fifo.v", "LICENSE"):
            source_map["vendor/" + n] = qualified / "source/vendor" / n
    manifest = {n: digest(p) for n, p in source_map.items()}
    qualified_manifest = json.loads((qualified / "source-manifest.json").read_text())
    for n in manifest:
        if n.startswith("src/") or n.startswith("vendor/"):
            assert manifest[n] == qualified_manifest[n], "qualified RTL changed: " + n
    for n, p in source_map.items():
        destination = output / "source" / n
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, destination)
    save(output / "source-manifest.json", manifest)
    save(output / "gate-plan.json", dict(status="declared_before_execution", plan_sha256=PLAN_SHA,
        implementation=args.implementation, clock_hz=20000000 if args.implementation == "ours" else 50000000,
        controller_step_ps=50000, qualification_audit_sha256=digest(audit_path),
        controller_phase_rule="First tick at or after request idle on arm_command_end_ps+1+source_phase_ps modulo50000ps; subsequent ticks every50000ps",
        qualification_firmware_sha256=digest(qualified / "firmware.json"),
        program_sha256=firmware["program_sha256"], cases=84,
        fixture="Preconstruct unchanged peer once before arm; replay bus-isolated resolved-wire prefix; connect at idle without state reset; unchanged native handlers and coupled peer thereafter"))
    upstream = output / "upstream"
    upstream.mkdir()
    for name in [row[0] for row in SOURCES.values()] + ["Linux-GPL-2.0.txt"]:
        shutil.copyfile(cache / name, upstream / name)
    docker = docker_command(args.docker_host)
    image = resolve_image(docker, args.image)
    save(output / "image.json", image)
    command = docker + ["run", "--rm", "--pull", "never", "--platform", "linux/arm64", "--init",
        "--user", f"{os.getuid()}:{os.getgid()}", "--network", "none", "--read-only",
        "--tmpfs", "/tmp:rw,nosuid,nodev,size=512m,mode=1777",
        "--mount", f"type=bind,source={output / 'source'},target=/work,readonly",
        "--mount", f"type=bind,source={upstream},target=/upstream,readonly",
        "--mount", f"type=bind,source={output},target=/out", "--workdir", "/work",
        "--env", "PYTHONDONTWRITEBYTECODE=1", "--entrypoint", "/usr/local/bin/python3", image["Id"],
        "/work/" + HERE + "/native_gate.py", "--inside", "--implementation", args.implementation,
        "--output", "/out", "--source-cache", "/upstream"]
    save(output / "command.json", command)
    save(output / "status.json", dict(status="running", cases=84, implementation=args.implementation))
    with (output / "container.log").open("w") as log:
        result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=1860)
    unchanged = manifest == {n: digest(p) for n, p in source_map.items()}
    save(output / "finish.json", dict(returncode=result.returncode, sources_unchanged=unchanged))
    save(output / "status.json", dict(status="awaiting_independent_audit" if not result.returncode and unchanged else "execution_failed",
                                    cases=84, implementation=args.implementation))
    return result.returncode if unchanged else 2


if __name__ == "__main__":
    raise SystemExit(main())
