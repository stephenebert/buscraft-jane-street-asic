#!/usr/bin/env python3
"""Run complete protocol and reset regressions on an explicit candidate netlist.

Functional cell models, no SDF or physical timing claims. No production edits.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from experiments.reset_qualification.run import CANDIDATE_SHA, FROZEN, INPUTS, adapt_pins, tests_in
from experiments.reset_compat.run import expected_cases
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'test'))
from prehardware_reset.run import PDK_SHA


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def run(output, netlist, expected_hash, pdk, physical_preparation, netlist_stage):
    require(output.parent == ROOT / "build" and output.name.startswith("reset-protocol-gates-"),
            "Use a fresh build/reset-protocol-gates-* directory")
    output.mkdir(exist_ok=False)
    report_path = output / "report.json"
    report = dict(schema="reset-candidate-mapped-protocol-v1", status="incomplete", runs={},
        source_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        netlist=str(netlist), netlist_sha256=expected_hash, netlist_stage=netlist_stage,
        final_export_identity_required=netlist_stage != "final", production_edited=False, candidate_promoted=False,
        scope="Functional mapped candidate netlist: all 15 protocol groups, 12 host boundary cases, 24 reset matrix cases.",
        limitations=["No SDF, analog pads, metastability, minimum pulse width or recovery/removal simulation.",
                     "Reset Pin model explicitly allows two release edges; ISA and protocol peer assertions are unchanged.",
                     "The exact netlist must independently be tied to the physical run; these simulations do not establish physical closure."])
    started = time.monotonic()
    save(report_path, report)
    try:
        for name, digest in FROZEN.items():
            require(sha(ROOT / name) == digest, "Frozen input differs: " + name)
        require(sha(netlist) == expected_hash, "Netlist hash differs")
        preparation = json.loads(physical_preparation.read_text())
        require(preparation["input_sha256"]["input/project.v"] == CANDIDATE_SHA,
                "Physical input is not the qualified candidate")
        require(preparation["fresh_synthesis"] is True
                and preparation["initial_state_imported"] is False
                and preparation["old_netlist_or_placement_imported"] is False,
                "Expected a fresh physical flow")
        require(netlist.is_relative_to(physical_preparation.parent), "Netlist is outside supplied physical run")
        if netlist_stage == "final":
            require(netlist.parent.name == "nl" and netlist.parent.parent.name == "final",
                    "Expected final exported netlist path")
        else:
            require(netlist.parent.name == "53-openroad-fillinsertion",
                    "Expected declared routed/fill netlist stage")
            report["limitations"].append("This routed/fill netlist awaits byte-identity verification against final/nl export; physical flow may still be running.")
        physical_inputs = []
        for name, digest in preparation["input_sha256"].items():
            path = physical_preparation.parent / name
            require(sha(path) == digest, "Physical input hash differs: " + name)
            physical_inputs.append(path)
        report["physical_preparation_sha256"] = sha(physical_preparation)
        report["physical_candidate_sha256"] = CANDIDATE_SHA
        model_root = pdk / "ihp-sg13cmos5l/libs.ref"
        models = [model_root / name for name in PDK_SHA]
        for name, digest in PDK_SHA.items():
            require(sha(model_root / name) == digest, "PDK model hash differs: " + name)
        sources = [ROOT / name for name in INPUTS]
        sources += [Path(__file__).resolve(), ROOT / "test/prehardware_reset/run.py",
                    ROOT / "experiments/reset_compat/tb_compat.v", netlist, *models,
                    physical_preparation, *physical_inputs]
        before = {str(p): sha(p) for p in sources}
        report["inputs"] = before
        for p in sources:
            try:
                relative = p.relative_to(ROOT)
            except ValueError:
                relative = Path("external") / p.name
            destination = output / "input-snapshot" / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(p.read_bytes())
        harness = output / "qualified-harness"
        harness.mkdir()
        for name in ("test_programmable_output.py", "test_protocol_io.py"):
            original = (ROOT / "test" / name).read_text()
            (harness / name).write_text(adapt_pins(original) if name == "test_programmable_output.py" else original)
        (harness / "test_startup_boundary.py").write_bytes((HERE / "test_startup_boundary.py").read_bytes())
        report["harness_sha256"] = {str(p.relative_to(output)): sha(p) for p in harness.iterdir()}
        suite = ROOT / "build/tools/oss-cad-suite"
        compiler, runtime = suite / "bin/iverilog", suite / "libexec/vvp"
        report["tools"] = {str(p): sha(p) for p in (compiler, runtime, suite / "libexec/iverilog")}

        def execute(name, command, env=None, timeout=900):
            directory = output / name
            directory.mkdir(exist_ok=True)
            command = list(map(str, command))
            report["runs"][name] = dict(command=command, status="running")
            save(report_path, report)
            timed_out = False
            began = time.monotonic()
            with (directory / "simulation.log").open("x") as stream:
                process = subprocess.Popen(command, cwd=directory, env=env, stdout=stream,
                                           stderr=subprocess.STDOUT, start_new_session=True)
                try:
                    process.wait(timeout=timeout)
                except (subprocess.TimeoutExpired, KeyboardInterrupt):
                    timed_out = True
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
            item = report["runs"][name]
            item.update(returncode=process.returncode, timed_out=timed_out,
                        elapsed_seconds=time.monotonic() - began,
                        log_sha256=sha(directory / "simulation.log"))
            require(not timed_out and process.returncode == 0, "Command failed: " + name)
            return item

        directory = output / "protocol-and-host"
        directory.mkdir()
        makefile, xml = directory / "Makefile", directory / "results.xml"
        modules = ["test_programmable_output", "test_protocol_io", "test_startup_boundary"]
        expected = sum((tests_in(name) for name in modules[:2]), [])
        require(len(expected) == 15, "Protocol inventory changed")
        expected += [("test_startup_boundary", "host_request_at_reset_release_boundary")]
        makefile.write_text("\n".join([
            "SIM = icarus", "TOPLEVEL_LANG = verilog", "TOPLEVEL = tb",
            "COCOTB_TEST_MODULES = " + ",".join(modules),
            "VERILOG_SOURCES = " + " ".join(map(str, [*models, netlist, ROOT / "test/tb.v"])),
            "COMPILE_ARGS += -g2012 -DFUNCTIONAL -DSIM",
            "include $(shell cocotb-config --makefiles)/Makefile.sim", "",
        ]))
        env = os.environ.copy()
        for key in ("COCOTB_TESTCASE", "TESTCASE", "COCOTB_TEST_FILTER", "GATES", "VERILOG_SOURCES",
                    "SIM_BUILD", "COCOTB_RESULTS_FILE", "COCOTB_TEST_MODULES", "MODULE", "TOPLEVEL", "SIM", "PYTHONHOME"):
            env.pop(key, None)
        env.update(PATH=str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", ""),
                   PYTHONPATH=os.pathsep.join((str(harness), str(ROOT))),
                   COCOTB_RANDOM_SEED="20260928", PYTHONUNBUFFERED="1", PYTHONDONTWRITEBYTECODE="1")
        command = ["make", "-f", str(makefile), "sim", "PYTHON=" + sys.executable,
            "COCOTB_RESULTS_FILE=" + str(xml), "SIM_BUILD=" + str(directory / "sim_build"),
            "CMD=" + str(compiler), "ICARUS_BIN_DIR=" + str(suite / "libexec")]
        item = execute("protocol-and-host", command, env)
        tests = list(ET.parse(xml).iter("testcase"))
        require([(t.get("classname"), t.get("name")) for t in tests] == expected
                and not any(t.find(tag) is not None for t in tests for tag in ("error", "failure", "skipped")),
                "Mapped protocol inventory or verdict differs")
        host_cases = re.findall(r"^HOST_BOUNDARY command=(\d) idle_edges=(\d) PASS$",
                               (directory / "simulation.log").read_text(), re.M)
        require(host_cases == [(str(cmd), str(delay)) for delay in (0, 1, 7) for cmd in range(4)],
                "Mapped host boundary cases incomplete")
        item.update(status="passed", protocol_groups=15, host_boundary_cases=12,
                    tests=[dict(classname=a, name=b) for a, b in expected], xml_sha256=sha(xml))
        save(report_path, report)
        print("mapped protocol groups 15/15 and host boundary cases 12/12 passed", flush=True)

        compile_dir = output / "reset-compile"
        compile_dir.mkdir()
        binary = compile_dir / "simulation.vvp"
        item = execute("reset-compile", [compiler, "-g2012", "-DFUNCTIONAL", "-DSIM", "-s", "tb_compat",
            "-o", binary, *models, netlist, ROOT / "experiments/reset_compat/tb_compat.v"], timeout=60)
        item.update(status="passed", binary_sha256=sha(binary))
        for mode, name in ((0, "reset-full-matrix"), (1, "reset-default-sdk")):
            item = execute(name, [runtime, binary, "+mode=" + str(mode)], timeout=60)
            log = (output / name / "simulation.log").read_text()
            cases = re.findall(r"^CASE (\S+) PASS$", log, re.M)
            terminal = re.search(r"^PASS reset_compat checks=(\d+) cases=(\d+)$", log, re.M)
            require(terminal is not None and cases == expected_cases(mode) and int(terminal[2]) == len(cases),
                    "Mapped reset case inventory or verdict differs: " + name)
            item.update(status="passed", cases=cases, checks=int(terminal[1]))
            print(name + " passed", flush=True)
        require(all(sha(Path(name)) == digest for name, digest in before.items()), "Input changed during replay")
        require(all(sha(output / name) == digest for name, digest in report["harness_sha256"].items()), "Harness changed")
        report.update(status="passed", inputs_unchanged=True)
    except Exception as exc:
        report.update(status="failed", error=str(exc))
        raise
    finally:
        report["elapsed_seconds"] = time.monotonic() - started
        report["artifacts"] = {str(p.relative_to(output)): sha(p) for p in output.rglob("*")
            if p.is_file() and p != report_path and "__pycache__" not in p.parts}
        save(report_path, report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--netlist", type=Path, required=True)
    parser.add_argument("--netlist-sha256", required=True)
    parser.add_argument("--netlist-stage", choices=("final", "routed-fill"), default="final")
    parser.add_argument("--physical-preparation", type=Path, required=True,
                        help="Preparation manifest for the fresh flow containing this final netlist")
    parser.add_argument("--pdk-root", type=Path, default=ROOT / "build/physical-closure-tools/pdk")
    args = parser.parse_args()
    run(args.output.resolve(), args.netlist.resolve(), args.netlist_sha256, args.pdk_root.resolve(),
        args.physical_preparation.resolve(), args.netlist_stage)


if __name__ == "__main__":
    main()
