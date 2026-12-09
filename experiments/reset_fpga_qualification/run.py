#!/usr/bin/env python3
"""Offline qualification of the isolated reset candidate through unchanged FPGA adapters."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import time

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CANDIDATE_SHA = "d761b29cf37bff2ba279a21dd6c356adc9a19d249278ea2dc0afb794e704904c"
SOURCES = ["src/project.v", "src/programmable_output.v", "fpga/protocol_fpga.v",
           "fpga/tb_protocol_fpga.v", "experiments/reset_compat/run.py",
           "experiments/reset_fpga_qualification/run.py",
           "experiments/reset_fpga_qualification/startup_tasks.vh",
           "experiments/reset_fpga_qualification/README.md", "LICENSE", "NOTICE",
           "demo/eeprom-pico/host.c", "demo/eeprom-pico/host_main.c",
           "demo/eeprom-bringup/host_bringup_main.c", "demo/eeprom-bringup/probe_main.c"]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def save(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def run(output, suite, build_image):
    output.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    report = dict(schema="isolated-reset-fpga-qualification-v1", status="incomplete",
                  source_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                  candidate_promoted=False, production_edited=False, commands=[], simulations={},
                  limitations=["Finite digital pin simulation; no board, analog PLL/pads, CDC MTBF or external GPIO timing measurement.",
                               "Optional ECP5 placement/routing is not CMOS5L ASIC physical signoff.",
                               "Pico startup review and ideal-clock replay do not execute the firmware on a board.",
                               "Existing production FPGA image and all Pico firmware remain unchanged."])
    save(output / "report.json", report)
    try:
        sources = SOURCES + [str(p.relative_to(ROOT)) for p in sorted((ROOT / "fpga/ulx3s").iterdir()) if p.is_file()]
        initial = {name: sha(ROOT / name) for name in sources}
        snapshot = output / "snapshot"
        for name in sources:
            target = snapshot / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((ROOT / name).read_bytes())
        report["source_sha256"] = initial
        derive = module(snapshot / "experiments/reset_compat/run.py", "derive_reset_candidate")
        for name, expected in derive.BASELINE.items():
            require(initial[name] == expected, "Frozen baseline differs: " + name)
        candidate = output / "candidate-project.v"
        candidate.write_text(derive.derive_candidate((snapshot / "src/project.v").read_text()))
        require(sha(candidate) == CANDIDATE_SHA, "Unexpected derived candidate identity")
        report["candidate_sha256"] = sha(candidate)
        compiler, runtime = suite / "bin/iverilog", suite / "libexec/vvp"
        report["tool_sha256"] = {str(p): sha(p) for p in (compiler, runtime, suite / "libexec/iverilog")}

        def execute(name, argv, folder, timeout=120):
            argv = list(map(str, argv))
            log = folder / (name + ".log")
            report["commands"].append(dict(name=name, argv=argv, cwd=str(folder), log=str(log.relative_to(output))))
            save(output / "report.json", report)
            with log.open("x") as stream:
                result = subprocess.run(argv, cwd=folder, stdout=stream, stderr=subprocess.STDOUT, timeout=timeout)
            return result.returncode, log.read_text()

        generic = snapshot / "fpga/protocol_fpga.v"
        ulx = snapshot / "fpga/ulx3s/ulx3s_io.v"
        generic_bench = snapshot / "fpga/tb_protocol_fpga.v"
        ulx_bench = snapshot / "fpga/ulx3s/tb_ulx3s_io.v"

        def simulate(name, top, core, wrapper, bench, expected_count=None, failure=None, expected_cases=()):
            folder = output / name
            folder.mkdir()
            binary = folder / "simulation.vvp"
            rc, log = execute("compile", [compiler, "-g2012", "-s", top, "-o", binary,
                snapshot / "src/programmable_output.v", core, wrapper, bench], folder)
            require(rc == 0, "Compilation failed: " + name)
            rc, log = execute("simulation", [runtime, binary], folder)
            terminal = re.search(r"^PASS: (?:ULX3S public I/O integration|FPGA wrapper electrical resolution, loader and feedback) \((\d+) checks\)$", log, re.MULTILINE)
            cases = re.findall(r"^CASE (\S+) PASS$", log, re.MULTILINE)
            if failure:
                accepted = rc != 0 and failure in log and "timed out" not in log and terminal is None
            else:
                accepted = rc == 0 and terminal is not None and (expected_count is None or int(terminal[1]) == expected_count) and cases == list(expected_cases)
            item = dict(returncode=rc, accepted=accepted, checks=int(terminal[1]) if terminal else None,
                        expected_failure=failure, log_sha256=sha(folder / "simulation.log"),
                        core_sha256=sha(core), wrapper_sha256=sha(wrapper), bench_sha256=sha(bench),
                        cases=cases, binary_sha256=sha(binary), compile_log_sha256=sha(folder / "compile.log"))
            report["simulations"][name] = item
            save(output / "report.json", report)
            print(("PASS " if accepted else "FAIL ") + name, flush=True)
            require(accepted, "Simulation result differs; first failure preserved: " + name)
            return item

        original = snapshot / "src/project.v"
        baseline_generic = simulate("baseline-generic-unchanged", "tb_protocol_fpga", original, generic, generic_bench, 342)
        simulate("candidate-generic-unchanged", "tb_protocol_fpga", candidate, generic, generic_bench, baseline_generic["checks"])
        simulate("baseline-ulx3s-unchanged", "tb_ulx3s_io", original, ulx, ulx_bench, 358)
        simulate("candidate-ulx3s-unchanged", "tb_ulx3s_io", candidate, ulx, ulx_bench, 358)

        extended = output / "tb_ulx3s_startup.v"
        text = ulx_bench.read_text()
        anchor = '        $display("PASS: ULX3S public I/O integration (%0d checks)", checks);'
        require(text.count(anchor) == 1 and text.count("    initial begin\n        #1;") == 1, "Unexpected unchanged bench anchors")
        tasks = (snapshot / "experiments/reset_fpga_qualification/startup_tasks.vh").read_text()
        text = text.replace("    initial begin\n        #1;", tasks + "\n    initial begin\n        #1;")
        text = text.replace(anchor, "        startup_boundary;\n        pico_startup_timing;\n" + anchor)
        require(text.count("        #1000000;") == 1, "Unexpected global watchdog anchor")
        text = text.replace("        #1000000;", "        #5000000;")
        extended.write_text(text)
        report["extended_bench_sha256"] = sha(extended)
        simulate("candidate-ulx3s-startup", "tb_ulx3s_io", candidate, ulx, extended, 877,
                 expected_cases=("startup_boundary", "pico_startup_timing"))

        bad_async = output / "bad-synchronous-wrapper.v"
        before = "always @(posedge clk20 or posedge hold_reset) begin"
        require(ulx.read_text().count(before) == 1, "Async wrapper mutation anchor differs")
        bad_async.write_text(ulx.read_text().replace(before, "always @(posedge clk20) begin"))
        simulate("candidate-bad-synchronous-wrapper", "tb_ulx3s_io", candidate, bad_async, ulx_bench,
                 failure="Reset/lock mask failed: ready=1")
        text = ulx.read_text()
        for pad, bit in (("sda", 4), ("scl", 5)):
            before = f"assign {pad} = (ready && core_enable[{bit}] && !core_output[{bit}]) ? 1'b0 : 1'bz;"
            after = f"assign {pad} = (ready && core_enable[{bit}]) ? core_output[{bit}] : 1'bz;"
            require(text.count(before) == 1, "Open-drain mutation anchor differs")
            text = text.replace(before, after)
        bad_pushpull = output / "bad-pushpull-wrapper.v"
        bad_pushpull.write_text(text)
        simulate("candidate-bad-pushpull-wrapper", "tb_ulx3s_io", candidate, bad_pushpull, ulx_bench,
                 failure="Pads: expected SCL/SDA 00, got xx")

        report["startup_contract"] = dict(wrapper_ready_edge=3, candidate_internal_release_edge=5,
            first_probe_rising_edge=13, ready_is_exported_board_pin=False,
            pico_reset_assert_us=10, pico_wait_after_reset_us=5, pico_data_setup_us=1,
            pico_wait_after_reset_core_cycles_at_20mhz=100,
            interpretation="No wrapper or Pico production change needed under documented stable-lock startup. ready qualifies wrapper reset, not completion of the candidate's two additional release edges. The public probe and Pico 5 us wait occur later. This timing review does not prove PLL lock before firmware release.")

        if build_image:
            builder = module(snapshot / "fpga/ulx3s/build.py", "unchanged_ulx3s_report_checker")
            lock = json.loads((snapshot / "fpga/ulx3s/runtime-lock.json").read_text())
            entries, tree = builder.suite_inventory(suite)
            save(output / "suite-files.json", entries)
            require(tree == lock["installed_tree_sha256"], "Installed FPGA tool tree differs from pinned lock")
            build = output / "fpga-build"
            build.mkdir()
            quote = lambda p: '"' + str(p).replace("\\", "\\\\").replace('"', '\\"') + '"'
            rtl = [snapshot / "src/programmable_output.v", candidate, ulx,
                   snapshot / "fpga/ulx3s/ulx3s_pll.v", snapshot / "fpga/ulx3s/ulx3s_top.v"]
            script = build / "synth.ys"
            script.write_text("read_verilog " + " ".join(map(quote, rtl)) + "\n" +
                              "synth_ecp5 -top ulx3s_top -json " + quote(build / "synth.json") + "\ncheck -assert\nstat\n")
            rc, _ = execute("synthesis", [suite / "bin/yosys", "-s", script], build)
            require(rc == 0, "Candidate ECP5 synthesis failed")
            rc, _ = execute("nextpnr", [suite / "bin/nextpnr-ecp5", "--85k", "--package", "CABGA381", "--speed", "6",
                "--json", build / "synth.json", "--lpf", snapshot / "fpga/ulx3s/ulx3s.lpf", "--freq", "20", "--seed", "1",
                "--textcfg", build / "routed.config", "--write", build / "routed.json",
                "--report", build / "timing.json", "--detailed-timing-report"], build)
            require(rc == 0, "Candidate ECP5 route failed")
            package_map = json.loads((suite / "share/trellis/database/ECP5/LFE5U-85F/iodb.json").read_text())["packages"]["CABGA381"]
            audit = builder.check_reports(build, json.loads((snapshot / "fpga/ulx3s/pin-map.json").read_text()), package_map)
            rc, _ = execute("ecppack", [suite / "bin/ecppack", "--compress", build / "routed.config", build / "candidate-eeprom-ulx3s.bit"], build)
            require(rc == 0 and (build / "candidate-eeprom-ulx3s.bit").stat().st_size > 1000, "Candidate FPGA packing failed")
            rc, test_log = execute("report-checker-tests", [sys.executable, snapshot / "fpga/ulx3s/test_build.py",
                "--build-dir", build, "--suite", suite, "-v"], build)
            require(rc == 0 and "Ran 10 tests" in test_log and "\nOK\n" in test_log, "Unchanged report acceptance tests failed")
            _, final_tree = builder.suite_inventory(suite)
            require(tree == final_tree, "FPGA tool tree changed during run")
            report["fpga_build"] = dict(audit=audit, runtime_tree_sha256=tree,
                bitstream_sha256=sha(build / "candidate-eeprom-ulx3s.bit"), report_acceptance_tests=10,
                artifact_sha256={str(p.relative_to(build)): sha(p) for p in sorted(build.rglob("*")) if p.is_file()})
        require(initial == {name: sha(ROOT / name) for name in sources}, "Source changed during qualification")
        require(sha(candidate) == CANDIDATE_SHA, "Candidate changed during qualification")
        report.update(status="passed", inputs_unchanged=True)
    except Exception as exc:
        report.update(status="failed", error=str(exc))
        raise
    finally:
        report["elapsed_seconds"] = time.monotonic() - started
        save(output / "report.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--suite", type=Path, default=ROOT / "build/tools/oss-cad-suite")
    parser.add_argument("--build-image", action="store_true")
    args = parser.parse_args()
    run(args.output.resolve(), args.suite.resolve(), args.build_image)
