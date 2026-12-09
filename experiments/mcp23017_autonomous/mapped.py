#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Replay the frozen autonomous matrix on the exact audited CMOS5L netlist.

Mapped-cell functional simulation only. No SDF, pad model or silicon claim.
Uses the unchanged native driver, peer, program, bench and independent auditor.
Every attempt gets a new directory; previous results are never overwritten.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.mcp23017_autonomous.run import IMAGE, INPUTS, HERE, digest, save
from experiments.mcp23017_autonomous.audit import audit, require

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
EXTRA_INPUTS = (HERE + "/mapped.py", HERE + "/tb_gate.v")
LIMITS = [
    "Functional mapped-cell replay with FUNCTIONAL/SIM, without SDF or extracted delay annotation.",
    "No analog pads, board, physical MCP23017, metastability or manufactured-silicon validation.",
    "Unchanged bounded digital peer and native handler excerpts with transport, mutex and shared-IRQ shims; not a complete Linux kernel.",
    "Exact equality for 36 frozen cases is not general RTL/netlist equivalence or comparative debugging superiority.",
]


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


def prepare(args):
    """Reject unrelated mapped products and changed fixtures before simulation."""
    reference = args.rtl_reference.resolve(strict=True)
    hashes = {name: digest(ROOT / name) for name in INPUTS}
    require(read(reference / "source-manifest.json") == hashes,
            "Current runtime inputs differ from the exact RTL reference")
    previous = read(reference / "audit.json")
    require(previous["passed"] and previous["cases"] == 36,
            "RTL reference does not have a passed 36-case audit")
    # Verify retained raw evidence, not merely its saved success flag.
    for name, expected in previous["artifacts"].items():
        path = (reference / name).resolve()
        require(path.is_relative_to(reference) and digest(path) == expected,
                "RTL reference artifact changed: " + name)
    current_audit = audit(reference)
    require(current_audit["results"] == previous["results"], "RTL independent audit changed")
    require(digest(args.netlist) == NETLIST_SHA, "Expected the exact audited final netlist")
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
            "Unexpected physical target/clock")
    products = [p for p in record["layout_product_comparisons"] if p["kind"] == "netlist"]
    require(len(products) == 1 and products[0]["byte_identical"], "Missing mapped product identity")
    for kind in ("flow", "submission"):
        item = products[0][kind]
        require(item["sha256"] == NETLIST_SHA, "Physical product hash differs")
        require(digest(ROOT / item["path"]) == NETLIST_SHA, "Physical product file changed")
    physical_inputs = {}
    for item in record["inputs"]:
        require(digest(ROOT / item["path"]) == item["tested_sha256"],
                "Physical input changed: " + item["path"])
        physical_inputs[item["path"]] = item["tested_sha256"]
    compiled = {"netlist.v": args.netlist.resolve(), "tb_gate.v": ROOT / HERE / "tb_gate.v"}
    for name, expected in PDK_SHA.items():
        model = args.pdk_root.resolve() / "ihp-sg13cmos5l/libs.ref" / name
        require(digest(model) == expected, "PDK model changed: " + name)
        compiled[model.name] = model
    require(digest(args.pdk_root.resolve() / "LICENSE") == PDK_LICENSE_SHA,
            "PDK license identity changed")
    require(len(compiled) == 5, "Unexpected compilation inventory")
    return hashes, compiled, physical_path, physical_inputs


def inside(output, cache):
    from experiments.mcp23017_autonomous.native import build
    build(cache, output / "native")
    compiled = ["sg13cmos5l_stdcell.v", "sg13cmos5l_udp.v", "sg13cmos5l_io.v",
                "netlist.v", "tb_gate.v"]
    sources = ["/compiled/" + name for name in compiled]
    make = output / "Makefile"
    make.write_text("\n".join([
        "SIM = icarus", "TOPLEVEL_LANG = verilog", "TOPLEVEL = tb",
        "COCOTB_TEST_MODULES = experiments.mcp23017_autonomous.bench",
        "VERILOG_SOURCES = " + " ".join(sources),
        "COMPILE_ARGS += -g2012 -DFUNCTIONAL -DSIM",
        "include $(shell cocotb-config --makefiles)/Makefile.sim", ""]))
    env = os.environ.copy()
    for key in ("COCOTB_TESTCASE", "TESTCASE", "COCOTB_TEST_FILTER", "GATES", "VERILOG_SOURCES",
                "SIM_BUILD", "COCOTB_RESULTS_FILE", "COCOTB_TEST_MODULES", "MODULE", "TOPLEVEL", "SIM",
                "COMPILE_ARGS", "EXTRA_ARGS", "SIM_ARGS", "PLUSARGS", "MAKEFLAGS", "MFLAGS",
                "MAKEOVERRIDES", "PYTHONOPTIMIZE", "PYTHONHOME"):
        env.pop(key, None)
    env.update(PYTHONPATH=os.pathsep.join((str(ROOT), str(ROOT / "test"))),
               AUTONOMOUS_OUTPUT=str(output), AUTONOMOUS_NATIVE=str(output / "native"),
               AUTONOMOUS_PLAN=str(ROOT / HERE / "plan.json"), COCOTB_RANDOM_SEED="20261003")
    xml = output / "results.xml"
    command = ["make", "-C", str(output), "-f", str(make), "sim", "PYTHON=" + sys.executable,
               "COCOTB_RESULTS_FILE=" + str(xml), "SIM_BUILD=" + str(output / "sim_build"),
               "CMD=/opt/oss-cad-suite/bin/iverilog", "ICARUS_BIN_DIR=/opt/reviewer/icarus-bin"]
    with (output / "simulation.log").open("x") as log:
        proc = subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=1500)
    cases = list(ET.parse(xml).iter("testcase")) if xml.exists() else []
    passed = (proc.returncode == 0 and len(cases) == 1 and
              cases[0].get("name") == "autonomous_irq_race" and not any(
                  cases[0].find(tag) is not None for tag in ("failure", "error", "skipped")))
    save(output / "execution.json", dict(command=command, returncode=proc.returncode,
         suite_passed=passed, implementation="routed-netlist-functional-no-sdf",
         compiled_verilog_sources=sources, behavioral_asic_compiled=False, sdf_annotated=False))
    require(passed, "Mapped suite did not complete; inspect simulation.log")


def run(args):
    from experiments.mcp23017_autonomous.native import SOURCES, validate
    output = args.output.resolve()
    require(ROOT / "build" in output.parents and output.name.startswith("mcp-autonomous-mapped-"),
            "Use a new build/mcp-autonomous-mapped-* output")
    require(not output.exists(), "Output directory already exists")
    validate(args.source_cache)
    hashes, compiled, physical_path, physical_inputs = prepare(args)
    original = {str(path): digest(path) for path in compiled.values()}
    original.update({str(ROOT / name): digest(ROOT / name) for name in INPUTS + EXTRA_INPUTS})
    original.update({str(ROOT / name): value for name, value in physical_inputs.items()})
    original.update({str(physical_path): digest(physical_path),
                     str(args.physical_reference.resolve()): digest(args.physical_reference)})
    original[str(args.pdk_root.resolve() / "LICENSE")] = PDK_LICENSE_SHA
    output.mkdir(parents=True)
    report = dict(schema="mcp23017-autonomous-mapped-v1", status="incomplete", limits=LIMITS,
                  cases=36, netlist_sha256=NETLIST_SHA, physical_tested_commit=PHYSICAL_COMMIT,
                  sdf_annotated=False, physical_hardware_tested=False,
                  rtl_reference=str(args.rtl_reference.resolve()), input_sha256=original)
    save(output / "report.json", report)
    try:
        source = output / "source"
        for name in INPUTS + EXTRA_INPUTS:
            dest = source / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes((ROOT / name).read_bytes())
        save(output / "source-manifest.json", hashes)
        save(output / "mapped-source-manifest.json", {n: digest(ROOT / n) for n in EXTRA_INPUTS})
        (output / "plan.json").write_bytes((ROOT / HERE / "plan.json").read_bytes())
        cells = output / "compiled"
        cells.mkdir()
        for name, path in compiled.items():
            (cells / name).write_bytes(path.read_bytes())
        save(output / "compiled-manifest.json", {name: digest(cells / name) for name in compiled})
        report["redistribution_notices"] = write_notices(output, args.pdk_root)
        provenance = output / "physical-reference"
        provenance.mkdir()
        (provenance / "hosted.json").write_bytes(args.physical_reference.read_bytes())
        (provenance / "audit.json").write_bytes(physical_path.read_bytes())
        save(provenance / "physical-inputs.json", physical_inputs)
        upstream = output / "upstream"
        upstream.mkdir()
        for name in [x[0] for x in SOURCES.values()] + ["Linux-GPL-2.0.txt"]:
            (upstream / name).write_bytes((args.source_cache / name).read_bytes())
        docker = ["docker", "--host", "unix://" + str(Path.home() / ".docker/run/docker.sock")]
        image = json.loads(subprocess.check_output(docker + ["image", "inspect", IMAGE], text=True))[0]
        require(image["Architecture"] == "arm64" and image["Os"] == "linux", "Wrong cached image platform")
        save(output / "image.json", image)
        command = docker + ["run", "--rm", "--pull", "never", "--platform", "linux/arm64", "--init",
            "--user", "%d:%d" % (os.getuid(), os.getgid()), "--network", "none", "--read-only",
            "--tmpfs", "/tmp:rw,nosuid,nodev,size=512m,mode=1777",
            "--mount", "type=bind,source=%s,target=/work,readonly" % source,
            "--mount", "type=bind,source=%s,target=/compiled,readonly" % cells,
            "--mount", "type=bind,source=%s,target=/upstream,readonly" % upstream,
            "--mount", "type=bind,source=%s,target=/out" % output, "--workdir", "/work",
            "--env", "PYTHONDONTWRITEBYTECODE=1", "--entrypoint", "/usr/local/bin/python3", IMAGE,
            "/work/" + HERE + "/mapped.py", "--inside", "--output", "/out", "--source-cache", "/upstream"]
        save(output / "command.json", command)
        with (output / "container.log").open("x") as log:
            proc = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=1560)
        unchanged = all(digest(Path(name)) == value for name, value in original.items())
        save(output / "finish.json", dict(returncode=proc.returncode, sources_unchanged=unchanged))
        require(proc.returncode == 0 and unchanged, "Mapped runtime or source preservation failed")
        observed = output / "observations.json"
        reference = args.rtl_reference.resolve() / "observations.json"
        comparison = dict(byte_identical=observed.read_bytes() == reference.read_bytes(),
                          json_equal=read(observed) == read(reference),
                          actual_sha256=digest(observed), reference_sha256=digest(reference))
        require(comparison["byte_identical"] and comparison["json_equal"],
                "Mapped observations differ from unchanged RTL reference")
        report.update(rtl_comparison=comparison, status="simulation_and_equality_passed")
        save(output / "report.json", report)
        receipt = audit(output)
        save(output / "audit.json", receipt)
        report.update(status="passed", decoded_register_reads=receipt["decoded_register_reads"],
                      public_pin_rows=receipt["public_pin_rows"], corruption_controls=receipt["corruption_controls"],
                      audit_sha256=digest(output / "audit.json"))
    except Exception as error:
        report.update(status="failed", error=repr(error))
    # The base pin auditor hashes report.json. Keep the pre-audit report immutable
    # and publish final completion separately so that its artifact binding stays valid.
    save(output / "completion.json", report)
    print(json.dumps({key: report[key] for key in
          ("status", "cases", "decoded_register_reads", "public_pin_rows", "error") if key in report}))
    return int(report["status"] != "passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-cache", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--rtl-reference", type=Path, default=ROOT / "build/mcp-autonomous-rtl-01")
    parser.add_argument("--netlist", type=Path, default=ROOT / "build/hosted-ci-retry-20261001/gds/GDS_logs/runs/wokwi/final/nl/tt_um_stephen_ebert_protocol.nl.v")
    parser.add_argument("--pdk-root", type=Path, default=ROOT / "build/physical-closure-tools/pdk")
    parser.add_argument("--physical-reference", type=Path, default=ROOT / "results/hosted_ci_retry_20261001.json")
    parser.add_argument("--inside", action="store_true")
    args = parser.parse_args()
    args.source_cache = args.source_cache.resolve(strict=True)
    if args.inside:
        inside(args.output, args.source_cache)
        return 0
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
