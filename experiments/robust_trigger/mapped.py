#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Replay the unchanged robust 84-case native matrix on the audited CMOS5L netlist.

Only the routed netlist, three pinned PDK models and a public-port wrapper are
compiled. FUNCTIONAL/SIM, zero-delay, no SDF: this is not silicon validation.
Physical provenance checks and notices are adapted from the preserved original
experiments/mcp23017_autonomous/mapped.py launcher. Every attempt is retained.
"""
import argparse
import hashlib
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
IMAGE = "sha256:2865102e90dd6dcb7295bb74f0a0d6f486e33621f386987c1ffb97dad970e80f"
PLAN_SHA = "9de9c1c701de2488504257006c74116369d40b550a8807a20c34e71c1d98d01b"
BENCH_SHA = "04fc8c994d013f060902aa727e69b9db2d036afd1eaec77186b99978ddac25e4"
REFERENCE_SHA = "bc770f7273ba92be77dd05ee77837b98ba1302389955b43996891fedff4acb88"
NATIVE_AUDIT_SHA = "fecacdbf3fac1c9e1a0ed8ede8120bdfb7c844984c06c861e660d66f4e80db47"
LIMITS = [
 "Functional mapped-cell replay with FUNCTIONAL/SIM; no SDF or extracted delays.",
 "No analog pads, board, physical MCP23017, metastability or manufactured-silicon validation.",
 "Isolated resolved-wire prefix, then unchanged bounded peer and native handler excerpts with explicit shims; not a complete Linux kernel.",
 "Exact equality for 84 frozen cases is not general RTL/netlist equivalence or overall comparative superiority.",
]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2) + "\n")


NETLIST_SHA = "54b9607839f302b6cd075b8f638a54decf3c5d0062532b8bc0339e8d1264ec30"

PHYSICAL_COMMIT = "2e23f1196f7674fc398c9fd864e2e290b8e9252c"

PHYSICAL_AUDIT_SHA = "511ca7c26e98dac71dc18eeae70a673afbddd6af2cda29a53a8c1dd391f4e60a"

PDK_SHA = {
    "sg13cmos5l_stdcell/verilog/sg13cmos5l_stdcell.v": "b0adbc84c8f78feb01c3d8d9d55e9818ee6502347d336f3a1f846e6a5d64e0a2",
    "sg13cmos5l_stdcell/verilog/sg13cmos5l_udp.v": "5491a3edf7468792b5222e7abe057e0583a407c01b2086d4fd44a55b6cf88055",
    "sg13cmos5l_io/verilog/sg13cmos5l_io.v": "204e15c480c16215bbf3eec9edba94104924a28fb81075ed63041f907c514ff9",
}

PDK_LICENSE_SHA = "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4"

PDK_REVISION = "2bbec755dc67ca3db0261c3d6163e15735d66710"

def read(path):
    return json.loads(Path(path).read_text())

def write_notices(output, pdk_root):
    """Keep complete redistribution terms with copied functional cell models."""
    license_path = pdk_root.resolve() / "LICENSE"
    require(digest(license_path) == PDK_LICENSE_SHA, "PDK license identity changed")
    models = {}
    for relative, expected in PDK_SHA.items():
        copied = output / "compiled" / Path(relative).name
        require(digest(copied) == expected, "Copied PDK model changed: " + relative)
        models[str(copied.relative_to(output))] = dict(
            sha256=expected, source_path="ihp-sg13cmos5l/libs.ref/" + relative,
            source_url="https://github.com/IHP-GmbH/IHP-Open-PDK/blob/" +
            PDK_REVISION + "/ihp-sg13cmos5l/libs.ref/" + relative)
    notices = output / "redistribution-notices"
    notices.mkdir(exist_ok=False)
    (notices / "LICENSE.Apache-2.0").write_bytes(license_path.read_bytes())
    (notices / "ATTRIBUTION.txt").write_text(
        "Redistribution notices prepared by the mapped launcher before simulation.\n"
        "These notice files are not compiled Verilog inputs.\n\n"
        "The three unchanged functional cell-model files under ../compiled/ are\n"
        "Copyright 2024 IHP PDK Authors, licensed under Apache License 2.0.\n"
        "Original copyright/license headers remain intact. See LICENSE.Apache-2.0\n"
        "for complete terms and manifest.json for exact source paths and hashes.\n"
        "Source: https://github.com/IHP-GmbH/IHP-Open-PDK/tree/" + PDK_REVISION + "\n\n"
        "The generated netlist is this project's unchanged October 1 physical\n"
        "implementation; its identity is bound by the physical reference.\n"
        "tb_gate.v is a project-authored public-port simulation wrapper.\n\n"
        "Native Linux driver excerpts and executables are GPL-2.0-only. Their\n"
        "complete source, unchanged excerpts, shim and license are retained\n"
        "separately under ../native/ and ../upstream/.\n")
    manifest = dict(schema="mcp23017-autonomous-mapped-notices-v1", pdk_revision=PDK_REVISION,
                    compiled_input=False, models=models,
                    files={str(p.relative_to(output)): digest(p) for p in notices.iterdir()})
    save(notices / "manifest.json", manifest)
    return dict(path="redistribution-notices/manifest.json",
                sha256=digest(notices / "manifest.json"))


def local_docker_host(value):
    url = urlsplit(value)
    if (not value.startswith("unix:///") or url.scheme != "unix" or url.netloc
            or not url.path.startswith("/") or url.query or url.fragment or "\x00" in url.path):
        raise argparse.ArgumentTypeError("Docker host must be unix:///absolute/socket/path")
    return value


def docker_command(host):
    if host is None:
        desktop = Path.home() / ".docker/run/docker.sock"
        socket = desktop if desktop.exists() else Path("/var/run/docker.sock")
        host = "unix://" + str(socket)
    return ["docker", "--host", local_docker_host(host)]


def prepare(args):
    from experiments.robust_trigger.native_audit import audit
    reference = args.rtl_reference.resolve(strict=True)
    previous = read(args.rtl_audit)
    require(previous["status"] == "passed" and previous["passed_cases"] == 84 and
            previous["implementation"] == "ours", "Reference must have a passed 84-case audit")
    require(digest(ROOT / HERE / "native_audit.py") == NATIVE_AUDIT_SHA == previous["auditor_sha256"],
            "Reference auditor identity changed")
    for name, expected in previous["artifact_sha256"].items():
        path = (reference / name).resolve()
        require(path.is_relative_to(reference) and digest(path) == expected,
                "RTL reference artifact changed: " + name)
    require(digest(reference / "observations.json") == REFERENCE_SHA,
            "Expected the corrected fixed-epoch RTL observation reference")
    current = audit(reference)
    require(current["status"] == "passed" and current["results"] == previous["results"],
            "Independent reference re-audit differs")
    names = [HERE + "/" + n for n in ("native_bench.py", "stimulus.py", "plan.json")]
    names += ["experiments/mcp23017_autonomous/" + n for n in
              ("bench.py", "peer.py", "native.py", "shim.c", "program.py", "audit.py")]
    names += ["test/test_programmable_output.py", "tools/protocol_program.py", "tools/uart_program.py", "LICENSE"]
    ref_manifest = read(reference / "source-manifest.json")
    for name in names:
        require(digest(ROOT / name) == ref_manifest[name], "Runtime fixture changed: " + name)
    require(digest(ROOT / HERE / "native_bench.py") == BENCH_SHA, "Fixed-epoch bench changed")
    require(digest(ROOT / HERE / "plan.json") == PLAN_SHA, "Frozen plan changed")
    names += [HERE + "/mapped.py", "experiments/mcp23017_autonomous/tb_gate.v"]
    physical = read(args.physical_reference)
    require(physical["status"] == "passed" and physical["tested_commit"] == PHYSICAL_COMMIT,
            "Wrong physical flow reference")
    physical_path = ROOT / physical["physical_audit"]["path"]
    require(digest(physical_path) == physical["physical_audit"]["sha256"] == PHYSICAL_AUDIT_SHA,
            "Physical audit identity changed")
    record = read(physical_path)
    require(record == physical["physical_audit"]["results"] and record["status"] == "passed",
            "Physical reference and audit differ")
    require(record["clock_period_ns"] == 50 and record["pdk_and_flow"]["PDK"] == "ihp-sg13cmos5l",
            "Unexpected physical target or clock")
    products = [p for p in record["layout_product_comparisons"] if p["kind"] == "netlist"]
    require(len(products) == 1 and products[0]["byte_identical"], "Missing mapped product identity")
    for kind in ("flow", "submission"):
        item = products[0][kind]
        require(item["sha256"] == NETLIST_SHA and digest(ROOT / item["path"]) == NETLIST_SHA,
                "Physical product changed")
    physical_inputs = {}
    for item in record["inputs"]:
        require(digest(ROOT / item["path"]) == item["tested_sha256"],
                "Physical input changed: " + item["path"])
        physical_inputs[item["path"]] = item["tested_sha256"]
    require(digest(args.netlist) == NETLIST_SHA, "Expected exact audited final netlist")
    compiled = {"netlist.v": args.netlist.resolve(),
                "tb_gate.v": ROOT / "experiments/mcp23017_autonomous/tb_gate.v"}
    for name, expected in PDK_SHA.items():
        path = args.pdk_root.resolve() / "ihp-sg13cmos5l/libs.ref" / name
        require(digest(path) == expected, "PDK model changed: " + name)
        compiled[path.name] = path
    require(digest(args.pdk_root.resolve() / "LICENSE") == PDK_LICENSE_SHA,
            "PDK license changed")
    require(len(compiled) == 5, "Unexpected compilation inventory")
    matrix = read(reference / "matrix.json")
    require(matrix["implementation"] == "ours" and len(matrix["cases"]) == 84 and
            len(matrix["program"]["engines"]) == 1 and
            len(matrix["program"]["engines"][0]["words"]) == 61,
            "Unexpected reference matrix/program")
    return names, compiled, physical_path, physical_inputs


def inside(output, cache, timeout):
    from experiments.mcp23017_autonomous.native import build
    build(cache, output / "native")
    compiled = ["sg13cmos5l_stdcell.v", "sg13cmos5l_udp.v", "sg13cmos5l_io.v", "netlist.v", "tb_gate.v"]
    sources = ["/compiled/" + name for name in compiled]
    make = output / "Makefile"
    make.write_text("\n".join([
        "SIM=icarus", "TOPLEVEL_LANG=verilog", "TOPLEVEL=tb",
        "COCOTB_TEST_MODULES=experiments.robust_trigger.native_bench",
        "VERILOG_SOURCES=" + " ".join(sources),
        "COMPILE_ARGS += -g2012 -DFUNCTIONAL -DSIM",
        "include $(shell cocotb-config --makefiles)/Makefile.sim", ""]))
    env = os.environ.copy()
    for key in ("COCOTB_TESTCASE", "TESTCASE", "COCOTB_TEST_FILTER", "GATES", "VERILOG_SOURCES",
                "SIM_BUILD", "COCOTB_RESULTS_FILE", "COCOTB_TEST_MODULES", "MODULE", "TOPLEVEL", "SIM",
                "COMPILE_ARGS", "EXTRA_ARGS", "SIM_ARGS", "PLUSARGS", "MAKEFLAGS", "MFLAGS",
                "MAKEOVERRIDES", "PYTHONOPTIMIZE", "PYTHONHOME"):
        env.pop(key, None)
    env.update(PYTHONPATH=os.pathsep.join((str(ROOT), str(ROOT / "test"))),
               ROBUST_NATIVE_OUTPUT=str(output), COCOTB_RANDOM_SEED="20261003")
    xml = output / "results.xml"
    command = ["make", "-C", str(output), "-f", str(make), "sim", "PYTHON=" + sys.executable,
               "COCOTB_RESULTS_FILE=" + str(xml), "SIM_BUILD=" + str(output / "sim_build"),
               "CMD=/opt/oss-cad-suite/bin/iverilog", "ICARUS_BIN_DIR=/opt/reviewer/icarus-bin"]
    with (output / "simulation.log").open("x") as log:
        proc = subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=timeout)
    cases = list(ET.parse(xml).iter("testcase")) if xml.exists() else []
    passed = (proc.returncode == 0 and len(cases) == 1 and
              cases[0].get("name") == "robust_native_matrix" and not any(
                  cases[0].find(tag) is not None for tag in ("failure", "error", "skipped")))
    save(output / "execution.json", dict(command=command, returncode=proc.returncode,
         status="simulation_complete" if passed else "execution_failed", suite_passed=passed,
         cases=84, implementation="routed-netlist-functional-no-sdf",
         compiled_verilog_sources=sources, behavioral_asic_compiled=False, sdf_annotated=False))
    require(passed, "Mapped suite did not complete; inspect simulation.log")


def run(args):
    from experiments.mcp23017_autonomous.native import SOURCES, validate
    output = args.output.resolve()
    require(ROOT / "build" in output.parents and output.name.startswith("robust-trigger-mapped-"),
            "Use a new build/robust-trigger-mapped-* output")
    require(not output.exists(), "Output directory already exists")
    validate(args.source_cache)
    names, compiled, physical_path, physical_inputs = prepare(args)
    reference = args.rtl_reference.resolve()
    ref_names = ("matrix.json", "plan.json", "gate-plan.json", "qualification-audit.json", "qualification-firmware.json")
    original = {str(ROOT / name): digest(ROOT / name) for name in names}
    original.update({str(path): digest(path) for path in compiled.values()})
    original.update({str(ROOT / name): value for name, value in physical_inputs.items()})
    original.update({str(physical_path): digest(physical_path),
                     str(args.physical_reference.resolve()): digest(args.physical_reference),
                     str(args.rtl_audit.resolve()): digest(args.rtl_audit),
                     str(args.pdk_root.resolve() / "LICENSE"): PDK_LICENSE_SHA})
    original.update({str(reference / name): digest(reference / name)
                     for name in ref_names + ("observations.json", "source-manifest.json")})
    original.update({str(args.source_cache / name): digest(args.source_cache / name)
                     for name in [x[0] for x in SOURCES.values()] + ["Linux-GPL-2.0.txt"]})
    output.mkdir(parents=True)
    report = dict(schema="robust-trigger-mapped-v1", status="incomplete", limits=LIMITS,
        cases=84, words=61, netlist_sha256=NETLIST_SHA, physical_tested_commit=PHYSICAL_COMMIT,
        sdf_annotated=False, physical_hardware_tested=False, behavioral_asic_compiled=False,
        rtl_reference=str(reference), rtl_reference_observations_sha256=REFERENCE_SHA,
        input_sha256=original)
    save(output / "report.json", report)
    try:
        source = output / "source"
        for name in names:
            dest = source / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, dest)
        save(output / "source-manifest.json", {name: digest(ROOT / name) for name in names})
        for name in ref_names:
            shutil.copyfile(reference / name, output / name)
        ref_dir = output / "reference"
        ref_dir.mkdir()
        shutil.copyfile(args.rtl_audit, ref_dir / "native-audit.json")
        shutil.copyfile(reference / "source-manifest.json", ref_dir / "source-manifest.json")
        cells = output / "compiled"
        cells.mkdir()
        for name, path in compiled.items():
            shutil.copyfile(path, cells / name)
        save(output / "compiled-manifest.json", {name: digest(cells / name) for name in compiled})
        report["redistribution_notices"] = write_notices(output, args.pdk_root)
        provenance = output / "physical-reference"
        provenance.mkdir()
        shutil.copyfile(args.physical_reference, provenance / "hosted.json")
        shutil.copyfile(physical_path, provenance / "audit.json")
        save(provenance / "physical-inputs.json", physical_inputs)
        upstream = output / "upstream"
        upstream.mkdir()
        for name in [x[0] for x in SOURCES.values()] + ["Linux-GPL-2.0.txt"]:
            shutil.copyfile(args.source_cache / name, upstream / name)
        docker = docker_command(args.docker_host)
        image = json.loads(subprocess.check_output(docker + ["image", "inspect", args.image], text=True))[0]
        require(image["Architecture"] == "arm64" and image["Os"] == "linux" and image["Id"] == args.image,
                "Use an already-local immutable Linux ARM64 runtime image ID")
        save(output / "image.json", image)
        command = docker + ["run", "--rm", "--pull", "never", "--platform", "linux/arm64", "--init",
            "--user", "%d:%d" % (os.getuid(), os.getgid()), "--network", "none", "--read-only",
            "--tmpfs", "/tmp:rw,nosuid,nodev,size=512m,mode=1777",
            "--mount", "type=bind,source=%s,target=/work,readonly" % source,
            "--mount", "type=bind,source=%s,target=/compiled,readonly" % cells,
            "--mount", "type=bind,source=%s,target=/upstream,readonly" % upstream,
            "--mount", "type=bind,source=%s,target=/out" % output, "--workdir", "/work",
            "--env", "PYTHONDONTWRITEBYTECODE=1", "--entrypoint", "/usr/local/bin/python3", image["Id"],
            "/work/" + HERE + "/mapped.py", "--inside", "--output", "/out", "--source-cache", "/upstream",
            "--timeout", str(args.timeout)]
        save(output / "command.json", command)
        save(output / "status.json", dict(status="running", cases=84, scope="routed-netlist-functional-no-sdf"))
        with (output / "container.log").open("x") as log:
            proc = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=args.timeout + 120)
        unchanged = all(digest(Path(name)) == value for name, value in original.items())
        save(output / "finish.json", dict(returncode=proc.returncode, sources_unchanged=unchanged))
        require(proc.returncode == 0 and unchanged, "Mapped runtime or source preservation failed")
        observed = output / "observations.json"
        comparison = dict(byte_identical=observed.read_bytes() == (reference / "observations.json").read_bytes(),
                          json_equal=read(observed) == read(reference / "observations.json"),
                          actual_sha256=digest(observed), reference_sha256=REFERENCE_SHA)
        require(comparison["byte_identical"] and comparison["json_equal"],
                "Mapped observations differ from unchanged RTL reference")
        report.update(rtl_comparison=comparison, status="simulation_and_equality_passed")
        save(output / "report.json", report)
        save(output / "status.json", dict(status="awaiting_independent_mapped_audit", cases=84,
             scope="routed-netlist-functional-no-sdf"))
    except Exception as error:
        report.update(status="failed", error=repr(error))
        save(output / "status.json", dict(status="failed", error=repr(error)))
    save(output / "completion.json", report)
    print(json.dumps({key: report[key] for key in ("status", "cases", "words", "error") if key in report}))
    return int(report["status"] != "simulation_and_equality_passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-cache", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--rtl-reference", type=Path, default=ROOT / "build/robust-trigger-native-ours-02")
    parser.add_argument("--rtl-audit", type=Path, default=ROOT / "build/robust-trigger-independent-native-02/ours-audit.json")
    parser.add_argument("--netlist", type=Path, default=ROOT / "build/hosted-ci-retry-20261001/gds/GDS_logs/runs/wokwi/final/nl/tt_um_stephen_ebert_protocol.nl.v")
    parser.add_argument("--pdk-root", type=Path, default=ROOT / "build/physical-closure-tools/pdk")
    parser.add_argument("--physical-reference", type=Path, default=ROOT / "results/hosted_ci_retry_20261001.json")
    parser.add_argument("--docker-host", type=local_docker_host)
    parser.add_argument("--image", default=IMAGE, help="Already-local immutable Linux ARM64 runtime image ID")
    parser.add_argument("--timeout", type=int, default=5400)
    parser.add_argument("--inside", action="store_true")
    args = parser.parse_args()
    args.source_cache = args.source_cache.resolve(strict=True)
    require(args.timeout > 0, "Timeout must be positive")
    if args.inside:
        inside(args.output, args.source_cache, args.timeout)
        return 0
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
