#!/usr/bin/env python3
"""Qualify the isolated reset candidate without editing production or tests."""

import argparse
import difflib
import hashlib
import importlib.metadata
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
CANDIDATE_SHA = "d761b29cf37bff2ba279a21dd6c356adc9a19d249278ea2dc0afb794e704904c"
FROZEN = {
    "src/project.v": "0219e0b86b9f9b606421147f8954c1590280523e5dc7bb503e81b0ba85f6d1d8",
    "src/programmable_output.v": "c8301dd599873c0a52191b9777cffdf721e52d1c5760f30e5cb931a39f891f7a",
    "test/test_programmable_output.py": "ecdc61a6e0a7bcda484a41c68ac3ad11b19184766434047f989ff6fb320afd76",
    "test/test_protocol_io.py": "2e9584d42bfed7ba78171908fd674053ab305f2e91dd190050e328ffbe0efb62",
    "test/test_eeprom_breakpoint.py": "687c60a83d871fa8489ef5e1db0874b429bba03e9a56f33682e202e22e2789c8",
    "test/tb.v": "81a34c4aeff0a7c68e8d7282dc19ffd03ac11956e2cfe92b0eab86a2875e871f",
    "experiments/reset_compat/run.py": "c56a1ba1f3538a8cf59a47e8c17ddef83c08223bb2bb70ed6053c0f847e784bf",
}
INPUTS = tuple(FROZEN) + (
    "tools/uart_program.py", "tools/protocol_program.py",
    "tools/protocol_host.py", "experiments/eeprom_breakpoint.py",
    "experiments/at24_driver_source.py", "experiments/at24_driver_shim.c",
    "tools/check_eeprom_breakpoint.py", "experiments/reset_qualification/run.py",
    "experiments/reset_qualification/test_startup_boundary.py",
    "experiments/reset_qualification/README.md",
)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def replace_once(text, old, new):
    require(text.count(old) == 1, "Copied harness anchor changed: " + old)
    return text.replace(old, new)


def adapt_pins(original):
    """Express only the specified two-edge external reset-release contract."""
    text = replace_once(original, "        self.memory = {}\n",
                        "        self.memory = {}\n        self.reset_release_edges = 0\n")
    text = replace_once(text,
        "            reset = not self._value(self.dut.rst_n)\n"
        "            enabled = self._value(self.dut.ena) and not reset\n",
        "            raw_reset = not self._value(self.dut.rst_n)\n"
        "            # Public contract: core is reset on the first two release edges.\n"
        "            reset = raw_reset or self.reset_release_edges < 2\n"
        "            self.reset_release_edges = (0 if raw_reset else\n"
        "                                        min(2, self.reset_release_edges + 1))\n"
        "            output_masked = (raw_reset or self.reset_release_edges < 2\n"
        "                             or not self._value(self.dut.ena))\n"
        "            enabled = self._value(self.dut.ena) and not reset\n")
    text = replace_once(text,
        "                assert self._value(self.dut.uio_oe) == 0\n"
        "                assert self._value(self.dut.uio_out) == self._value(self.dut.uo_out) == 0\n",
        "                if output_masked:\n"
        "                    assert self._value(self.dut.uio_oe) == 0\n"
        "                    assert self._value(self.dut.uio_out) == self._value(self.dut.uo_out) == 0\n"
        "                else:\n"
        "                    # At edge two, outputs expose the freshly reset idle state.\n"
        "                    assert self._value(self.dut.uio_oe) == 8\n"
        "                    assert self._value(self.dut.uio_out) == 0x10\n"
        "                    assert self._value(self.dut.uo_out) == 0\n")
    return text


def tests_in(name):
    text = (ROOT / "test" / (name + ".py")).read_text()
    return [(name, match) for match in re.findall(r"@cocotb\.test\(\)\nasync def (\w+)\(", text)]


def run(output, driver_sources):
    require(output.parent == ROOT / "build" and output.name.startswith("reset-protocol-"),
            "Use a fresh build/reset-protocol-* directory")
    output.mkdir(exist_ok=False)
    report_path = output / "report.json"
    report = dict(schema="isolated-reset-protocol-qualification-v1", status="incomplete", runs={},
        production_edited=False, candidate_promoted=False,
        source_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        limitations=["Digital RTL only, without pad delays, SDF, metastability or physical measurements.",
                     "Copied pin model has an explicit two-edge reset-release contract; ISA and wire checks are unchanged.",
                     "REQ must remain zero through reset and the two release edges; data must meet the existing bundled-data contract.",
                     "The EEPROM experiment uses native source-extracted C helpers and platform shims, not target-CPU execution."])
    save(report_path, report)
    began = time.monotonic()
    try:
        for name, expected in FROZEN.items():
            require(sha(ROOT / name) == expected, "Frozen input differs: " + name)
        inputs = {name: sha(ROOT / name) for name in INPUTS}
        report["inputs"] = inputs
        for name in INPUTS:
            copied = output / "input-snapshot" / name
            copied.parent.mkdir(parents=True, exist_ok=True)
            copied.write_bytes((ROOT / name).read_bytes())
        report["python"] = sys.version
        report["cocotb"] = importlib.metadata.version("cocotb")
        sys.path.insert(0, str(ROOT))
        from experiments.reset_compat.run import derive_candidate
        source_dir = output / "sources"
        source_dir.mkdir()
        candidate = source_dir / "candidate-project.v"
        candidate.write_text(derive_candidate((ROOT / "src/project.v").read_text()))
        require(sha(candidate) == CANDIDATE_SHA, "Candidate bytes differ")
        report["candidate_sha256"] = sha(candidate)
        harness = {}
        for kind in ("original", "qualified"):
            folder = output / (kind + "-harness")
            folder.mkdir()
            for name in ("test_programmable_output.py", "test_protocol_io.py", "test_eeprom_breakpoint.py"):
                text = (ROOT / "test" / name).read_text()
                if kind == "qualified" and name == "test_programmable_output.py":
                    text = adapt_pins(text)
                (folder / name).write_text(text)
            (folder / "test_startup_boundary.py").write_bytes((HERE / "test_startup_boundary.py").read_bytes())
            harness[kind] = folder
        original = (harness["original"] / "test_programmable_output.py").read_text()
        qualified = (harness["qualified"] / "test_programmable_output.py").read_text()
        (output / "harness-contract.diff").write_text("".join(difflib.unified_diff(
            original.splitlines(True), qualified.splitlines(True), fromfile="original-Pins", tofile="qualified-Pins")))
        report["derived_sha256"] = {str(p.relative_to(output)): sha(p)
            for directory in (source_dir, *harness.values()) for p in directory.iterdir()}
        suite = ROOT / "build/tools/oss-cad-suite"
        report["tools"] = {str(path): sha(path) for path in
            (suite / "bin/iverilog", suite / "libexec/iverilog", suite / "libexec/vvp")}

        def simulate(name, source, model, modules, expected, *, negative=False, extra_env=None):
            folder = output / name
            folder.mkdir()
            makefile, log, xml = [folder / item for item in ("Makefile", "simulation.log", "results.xml")]
            makefile.write_text("\n".join([
                "SIM = icarus", "TOPLEVEL_LANG = verilog", "TOPLEVEL = tb",
                "COCOTB_TEST_MODULES = " + ",".join(modules),
                "VERILOG_SOURCES = " + " ".join(map(str, (ROOT / "src/programmable_output.v", source, ROOT / "test/tb.v"))),
                "COMPILE_ARGS += -g2012", "include $(shell cocotb-config --makefiles)/Makefile.sim", "",
            ]))
            env = os.environ.copy()
            for key in ("COCOTB_TESTCASE", "TESTCASE", "COCOTB_TEST_FILTER", "GATES", "VERILOG_SOURCES",
                        "SIM_BUILD", "COCOTB_RESULTS_FILE", "COCOTB_TEST_MODULES", "MODULE", "TOPLEVEL", "SIM", "PYTHONHOME"):
                env.pop(key, None)
            env.update(PATH=str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", ""),
                PYTHONPATH=os.pathsep.join((str(harness[model]), str(ROOT))),
                COCOTB_RANDOM_SEED="20260928", PYTHONUNBUFFERED="1", PYTHONDONTWRITEBYTECODE="1")
            env.update(extra_env or {})
            command = ["make", "-C", str(folder), "-f", str(makefile), "sim",
                "PYTHON=" + sys.executable, "COCOTB_RESULTS_FILE=" + str(xml),
                "SIM_BUILD=" + str(folder / "sim_build"), "CMD=" + str(suite / "bin/iverilog"),
                "ICARUS_BIN_DIR=" + str(suite / "libexec")]
            report["runs"][name] = dict(status="running", command=command, source_sha256=sha(source),
                                          harness=model, modules=modules)
            save(report_path, report)
            started, timed_out = time.monotonic(), False
            with log.open("x") as stream:
                process = subprocess.Popen(command, cwd=ROOT, env=env, stdout=stream,
                                           stderr=subprocess.STDOUT, start_new_session=True)
                try:
                    process.wait(timeout=900)
                except (subprocess.TimeoutExpired, KeyboardInterrupt):
                    timed_out = True
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
            rows = list(ET.parse(xml).iter("testcase")) if xml.is_file() else []
            identities = [(row.get("classname"), row.get("name")) for row in rows]
            failures = [row for row in rows if row.find("failure") is not None]
            errors = [row for row in rows if row.find("error") is not None or row.find("skipped") is not None]
            if negative:
                # Each unmodified test must fail at its first post-release OE check.
                accepted = (process.returncode != 0 and len(failures) == len(expected)
                    and all("assert (0 & 15) == 8" in row.find("failure").get("error_msg", "") for row in failures))
            else:
                accepted = process.returncode == 0 and not failures
            accepted = accepted and identities == expected and not errors and not timed_out
            report["runs"][name].update(status="expected_failure" if negative and accepted else "passed" if accepted else "failed",
                accepted=accepted, returncode=process.returncode, timed_out=timed_out,
                elapsed_seconds=time.monotonic() - started, tests=[dict(classname=a, name=b) for a, b in identities],
                failures=len(failures), log_sha256=sha(log), xml_sha256=sha(xml) if xml.exists() else None)
            save(report_path, report)
            print(name + ": " + report["runs"][name]["status"], flush=True)
            require(accepted, "Qualification failed: " + name)
            return folder

        modules = ["test_programmable_output", "test_protocol_io"]
        expected = sum((tests_in(name) for name in modules), [])
        require(len(expected) == 15, "Protocol group inventory differs")
        simulate("baseline-original-contract", ROOT / "src/project.v", "original", modules, expected)
        simulate("candidate-original-contract", candidate, "original", modules, expected, negative=True)
        simulate("candidate-qualified-contract", candidate, "qualified", modules, expected)
        boundary = simulate("candidate-host-boundary", candidate, "qualified", ["test_startup_boundary"],
                            [("test_startup_boundary", "host_request_at_reset_release_boundary")])
        rows = re.findall(r"^HOST_BOUNDARY command=(\d) idle_edges=(\d) PASS$",
                          (boundary / "simulation.log").read_text(), re.M)
        require(rows == [(str(cmd), str(delay)) for delay in (0, 1, 7) for cmd in range(4)],
                "Host boundary inventory incomplete")
        report["host_boundary_cases"] = 12
        from experiments.at24_driver_source import build_drivers
        drivers = build_drivers(output / "drivers", source_dir=driver_sources)
        driver_hashes = {str(p.relative_to(output)): sha(p) for p in (output / "drivers").rglob("*") if p.is_file()}
        report["drivers"] = drivers
        eeprom = output / "candidate-eeprom"
        simulate("candidate-eeprom", candidate, "qualified", ["test_eeprom_breakpoint"],
                 [("test_eeprom_breakpoint", "eeprom_breakpoint_public_pin_gate")],
                 extra_env={"EEPROM_BREAKPOINT_OUTPUT": str(eeprom / "metrics.json"),
                            "EEPROM_BREAKPOINT_DRIVERS": str(output / "drivers/manifest.json")})
        observed = json.loads((eeprom / "metrics.json").read_text())
        from tools.check_eeprom_breakpoint import expected_ids
        cases, comparisons = observed["cases"], observed["comparisons"]
        require(observed["status"] == "passed" and len(cases) == 18
                and {row["id"] for row in cases} == expected_ids()
                and all(row["passed"] is True for row in cases), "EEPROM matrix incomplete")
        require(len(comparisons) == 8 and all(row["equal"] is True for row in comparisons)
                and {row["paired"] for row in comparisons} == {name for name in expected_ids() if name.startswith("paired_")},
                "EEPROM comparison inventory incomplete")
        require(all(sha(output / name) == digest for name, digest in driver_hashes.items()), "Driver changed during simulation")
        require(all(sha(ROOT / name) == digest for name, digest in inputs.items()), "Source changed during simulation")
        require(all(sha(output / name) == digest for name, digest in report["derived_sha256"].items()), "Derived source changed")
        report.update(status="passed", inputs_unchanged=True, drivers_unchanged=True,
            eeprom_cases=18, eeprom_comparisons=8, eeprom_firmware=observed["firmware"],
            eeprom_metrics_note="Original harness scope string says unchanged RTL; this run substitutes the exact-hash candidate recorded above.")
    except Exception as exc:
        report.update(status="failed", error=str(exc))
        raise
    finally:
        report["elapsed_seconds"] = time.monotonic() - began
        report["artifacts"] = {str(p.relative_to(output)): sha(p) for p in output.rglob("*")
            if p.is_file() and p != report_path and "__pycache__" not in p.parts}
        save(report_path, report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--driver-source-dir", type=Path, required=True,
                        help="Pinned local Zephyr source cache; this experiment never downloads")
    args = parser.parse_args()
    run(args.output.resolve(), args.driver_source_dir.resolve())


if __name__ == "__main__":
    main()
