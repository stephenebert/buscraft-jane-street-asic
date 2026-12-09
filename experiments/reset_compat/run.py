#!/usr/bin/env python3
"""Derive and falsify an isolated reset compatibility candidate; no promotion."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BASELINE = {
    "src/project.v": "0219e0b86b9f9b606421147f8954c1590280523e5dc7bb503e81b0ba85f6d1d8",
    "src/programmable_output.v": "c8301dd599873c0a52191b9777cffdf721e52d1c5760f30e5cb931a39f891f7a",
}
QUALIFIER = '''    // Experimental async assertion with a two-edge synchronous release.
    // ena remains independent: disabling preserves program validity.
    (* async_reg = "true" *) reg [1:0] reset_release;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) reset_release <= 2'b00;
        else reset_release <= {reset_release[0], 1'b1};
    end
    wire qualified_rst_n = rst_n && reset_release[1];

'''


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def expected_cases(mode):
    if mode == 1:
        return ["initial_sampled_startup", "default_sdk_stopped_clock_recovery"]
    cases = ["initial_sampled_startup"]
    cases += [f"stopped_reset_program{program}_{phase}_phase{offset}"
              for program in (0, 1) for phase in ("low", "high") for offset in (3, 11, 19)]
    for program in (0, 1):
        cases += [f"repeated_reset_program{program}", f"sampled_reset_program{program}",
                  f"sampled_enable_retains_program{program}", f"unsampled_enable_retains_state{program}"]
    return cases + ["reset_then_enable_release", "enable_then_reset_release", "inflight_request_and_staged_byte_discarded"]


def derive_candidate(original):
    # Explicit exact-count anchors fail closed if the frozen source changes.
    before = '    (* async_reg = "true" *) reg request_meta, request_sync;'
    require(original.count(before) == 1, "Qualifier insertion anchor differs")
    replacements = {
        "ena && rst_n": "ena && qualified_rst_n",
        ".rst_n(rst_n)": ".rst_n(qualified_rst_n)",
        "if (!rst_n || !ena)": "if (!qualified_rst_n || !ena)",
    }
    expected_counts = (4, 1, 1)
    result = original
    for (needle, replacement), expected in zip(replacements.items(), expected_counts):
        require(result.count(needle) == expected, "Candidate substitution count differs: " + needle)
        result = result.replace(needle, replacement)
    return result.replace(before, QUALIFIER + before)


def run(output, suite, synthesis):
    output.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    report = dict(schema="isolated-reset-compatibility-v1", status="incomplete", runs={}, compiles={}, commands=[],
                  source_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                  production_source_edited=False, candidate_promoted=False,
                  scope="Finite public-pin digital RTL reset compatibility experiment on an exact-hash baseline.",
                  limitations=["RTL only; no mapped simulation, SDF, recovery/removal, metastability or physical signoff.",
                               "Two rising edges after raw reset release precede normal host traffic; REQ must be zero during startup.",
                               "Known retained running/paused state is exercised, not analog power-up or arbitrary board ownership.",
                               "Minimum raw reset pulse width and release synchronizer placement require actual library/physical verification.",
                               "Existing FPGA wrapper/protocol suites and complete synthesis/routing are not requalified by this experiment.",
                               "Generic synthesis statistics do not establish target-cell area, routed timing or silicon behavior."],
                  expected_candidate_cases=expected_cases(0))
    save(output / "report.json", report)
    try:
        compiler, runtime = suite / "bin/iverilog", suite / "libexec/vvp"
        for path in (compiler, runtime):
            require(path.is_file(), "Required local tool missing: " + str(path))
        for name, expected in BASELINE.items():
            require(sha(ROOT / name) == expected, "Frozen source identity differs: " + name)
        sources = [ROOT / name for name in BASELINE]
        sources += [HERE / "tb_compat.v", HERE / "run.py", HERE / "README.md", ROOT / "test/prehardware_reset/tb_reset.v"]
        inputs = {str(path): sha(path) for path in sources}
        report.update(input_sha256=inputs, baseline_sha256=BASELINE,
                      tools={str(path): sha(path) for path in (compiler, runtime, suite / "libexec/iverilog")})
        original = (ROOT / "src/project.v").read_text()
        candidate = output / "candidate-project.v"
        candidate.write_text(derive_candidate(original))
        synchronous = output / "synchronous-capture-control.v"
        synchronous.write_text(candidate.read_text().replace("always @(posedge clk or negedge rst_n)", "always @(posedge clk)"))
        report["derived_sources"] = {
            "candidate": {"path": candidate.name, "sha256": sha(candidate),
                          "change": "Two async-reset qualifier flops; qualified reset gates core, loader, request processing and all outputs. ena unchanged."},
            "synchronous_capture_control": {"path": synchronous.name, "sha256": sha(synchronous),
                          "change": "Candidate with raw reset assertion sampled synchronously: cannot capture a stopped-clock pulse."},
        }
        frozen_derived = {path: sha(path) for path in (candidate, synchronous)}

        def execute(command, folder, log, timeout=60):
            command = list(map(str, command))
            report["commands"].append(command)
            save(output / "report.json", report)
            with (folder / log).open("x") as stream:
                result = subprocess.run(command, cwd=folder, stdout=stream, stderr=subprocess.STDOUT, timeout=timeout)
            return result.returncode

        def compile_variant(name, source, bench, top):
            folder = output / ("compile-" + name)
            folder.mkdir()
            binary = folder / "simulation.vvp"
            result = execute([compiler, "-g2012", "-s", top, "-o", binary, source,
                              ROOT / "src/programmable_output.v", bench], folder, "compile.log")
            report["compiles"][name] = dict(returncode=result, log_sha256=sha(folder / "compile.log"))
            require(result == 0, "Compile failed: " + name)
            report["compiles"][name]["binary_sha256"] = sha(binary)
            return binary

        def replay(name, binary, mode=0, failure=None, baseline_suite=False):
            folder = output / name
            folder.mkdir()
            result = execute([runtime, binary, f"+mode={mode}"], folder, "simulation.log", 30)
            log = (folder / "simulation.log").read_text()
            cases = re.findall(r"^CASE (\S+) PASS$", log, re.MULTILINE)
            marker = "public_pin_reset" if baseline_suite else "reset_compat"
            terminal = re.search(rf"^PASS {marker} checks=(\d+) cases=(\d+)$", log, re.MULTILINE)
            if failure:
                accepted = result != 0 and re.search(r"^FATAL: .*: " + failure + r"(?: |$)", log, re.MULTILINE) is not None and terminal is None and "BENCH_GLOBAL_TIMEOUT" not in log
            elif baseline_suite:
                expected = ["initial_sampled_startup"]
                expected += [f"reset_program{p}_{phase}_phase{offset}" for p in (0, 1) for phase in ("low", "high") for offset in (3, 11, 19)]
                for p in (0, 1):
                    expected += [f"enable_retains_program{p}", f"unsampled_reset_retains_program{p}_then_recovery", f"unsampled_enable_retains_program{p}_then_recovery"]
                expected += ["reset_then_enable_release_parked_low", "enable_then_reset_release_parked_low"]
                accepted = result == 0 and terminal is not None and cases == expected and int(terminal[2]) == len(cases)
            else:
                accepted = result == 0 and terminal is not None and cases == expected_cases(mode) and int(terminal[2]) == len(cases)
            item = dict(accepted=accepted, expected="specific_rejection" if failure else "pass",
                        returncode=result, mode=mode, required_failure=failure, cases=cases,
                        checks=int(terminal[1]) if terminal else None, log_sha256=sha(folder / "simulation.log"))
            wave = folder / "public-pins.vcd"
            if wave.is_file():
                item["waveform_sha256"] = sha(wave)
            report["runs"][name] = item
            save(output / "report.json", report)
            print(("PASS " if accepted else "FAIL ") + name, flush=True)

        baseline = compile_variant("baseline", ROOT / "src/project.v", HERE / "tb_compat.v", "tb_compat")
        qualified = compile_variant("candidate", candidate, HERE / "tb_compat.v", "tb_compat")
        faulty = compile_variant("synchronous-control", synchronous, HERE / "tb_compat.v", "tb_compat")
        historical = compile_variant("baseline-contract", ROOT / "src/project.v", ROOT / "test/prehardware_reset/tb_reset.v", "tb_reset")
        replay("baseline-existing-contract", historical, baseline_suite=True)
        failure = "DEFAULT_SDK_STOPPED_CLOCK_RESET_REQUIRED"
        replay("baseline-default-sdk", baseline, 1, failure)
        replay("candidate-default-sdk", qualified, 1)
        replay("candidate-full-matrix", qualified)
        replay("synchronous-capture-control", faulty, 1, failure)
        require(len(report["runs"]) == 5 and all(item["accepted"] for item in report["runs"].values()),
                "A required positive case or negative control failed; inspect preserved output")

        if synthesis:
            yosys = suite / "bin/yosys"
            require(yosys.is_file(), "Requested local Yosys missing")
            report["tools"][str(yosys)] = sha(yosys)
            report["tools"][str(suite / "libexec/yosys")] = sha(suite / "libexec/yosys")
            report["generic_synthesis"] = {}
            for name, source in (("baseline", ROOT / "src/project.v"), ("candidate", candidate)):
                folder = output / ("synthesis-" + name)
                folder.mkdir()
                script = folder / "synthesis.ys"
                script.write_text(f'read_verilog "{source}" "{ROOT / "src/programmable_output.v"}"\n'
                                  'hierarchy -check -top tt_um_stephen_ebert_protocol\n'
                                  'proc\nopt\nmemory\nopt\ntechmap\nopt\ncheck\n'
                                  'tee -o stat.json stat -json\nwrite_json generic.json\n')
                result = execute([yosys, "-s", script], folder, "synthesis.log", 120)
                require(result == 0, "Generic synthesis failed: " + name)
                stat = json.loads((folder / "stat.json").read_text())
                report["generic_synthesis"][name] = dict(returncode=result, design=stat["design"],
                    script_sha256=sha(script), log_sha256=sha(folder / "synthesis.log"),
                    netlist_sha256=sha(folder / "generic.json"))
            before = report["generic_synthesis"]["baseline"]["design"]
            after = report["generic_synthesis"]["candidate"]["design"]
            report["generic_synthesis"]["cell_count_delta"] = after["num_cells"] - before["num_cells"]
        require(all(sha(Path(name)) == expected for name, expected in inputs.items()), "An input changed during experiment")
        require(all(sha(path) == expected for path, expected in frozen_derived.items()), "A generated candidate changed during experiment")
        report.update(inputs_unchanged=True, status="passed")
    except Exception as exc:
        report.update(status="failed", error=str(exc))
        raise
    finally:
        report["elapsed_seconds"] = time.monotonic() - started
        save(output / "report.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--suite", type=Path, default=ROOT / "build/tools/oss-cad-suite")
    parser.add_argument("--generic-synthesis", action="store_true")
    args = parser.parse_args()
    run(args.output.resolve(), args.suite.resolve(), args.generic_synthesis)


if __name__ == "__main__":
    main()
