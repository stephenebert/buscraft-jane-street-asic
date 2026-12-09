#!/usr/bin/env python3
"""Finite public-pin reset/enable replay on frozen RTL and stored official gates.

No synthesis/ASIC flow, SDF, network, device access or production-source edit.
Negative controls must fail at their specific public-pin obligation.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
NETLIST_SHA = "b9cdad824e2026a3916c9d1f4341c7d049ea027857007eaf964ce50f7e117b06"
RTL_SHA = {
    "src/project.v": "0219e0b86b9f9b606421147f8954c1590280523e5dc7bb503e81b0ba85f6d1d8",
    "src/programmable_output.v": "c8301dd599873c0a52191b9777cffdf721e52d1c5760f30e5cb931a39f891f7a",
}
PDK_SHA = {
    "sg13cmos5l_stdcell/verilog/sg13cmos5l_stdcell.v": "b0adbc84c8f78feb01c3d8d9d55e9818ee6502347d336f3a1f846e6a5d64e0a2",
    "sg13cmos5l_stdcell/verilog/sg13cmos5l_udp.v": "5491a3edf7468792b5222e7abe057e0583a407c01b2086d4fd44a55b6cf88055",
    "sg13cmos5l_io/verilog/sg13cmos5l_io.v": "204e15c480c16215bbf3eec9edba94104924a28fb81075ed63041f907c514ff9",
}
NETLIST = ROOT / "build/physical-closure-ci/run-35976958169/GDS_logs/runs/wokwi/final/nl/tt_um_stephen_ebert_protocol.nl.v"
PDK = ROOT / "build/physical-closure-tools/pdk"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def case_ids():
    names = ["initial_sampled_startup"]
    names += ["reset_program%d_%s_phase%d" % (program, phase, offset)
              for program in (0, 1) for phase in ("low", "high") for offset in (3, 11, 19)]
    for program in (0, 1):
        names += ["enable_retains_program%d" % program,
                  "unsampled_reset_retains_program%d_then_recovery" % program,
                  "unsampled_enable_retains_program%d_then_recovery" % program]
    return names + ["reset_then_enable_release_parked_low", "enable_then_reset_release_parked_low"]


def run(output, suite, netlist, pdk):
    output.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    report = dict(schema="prehardware-public-pin-reset-v1", status="incomplete", runs={}, compiles={},
                  source_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                  scope="Finite digital public-pin obligations on unchanged ASIC RTL and official mapped netlist, zero-delay without SDF.",
                  limitations=["No analog pads, metastability, recovery/removal or physical timing model.",
                               "Sampled low/high phases are finite; clock must be parked LOW before release in the declared contract.",
                               "The default-board sequence is replayed from known retained state, not an analog power-up model.",
                               "No device access, synthesis, routing or changes to existing production sources."],
                  expected_positive_cases=case_ids(), commands=[])
    save(output / "report.json", report)
    try:
        compiler, runtime = suite / "bin/iverilog", suite / "libexec/vvp"
        for path in (compiler, runtime, netlist):
            require(path.is_file(), "Required local input unavailable: " + str(path))
        rtl = [ROOT / name for name in RTL_SHA]
        for name, expected in RTL_SHA.items():
            require(sha(ROOT / name) == expected, "Frozen RTL identity differs: " + name)
        require(sha(netlist) == NETLIST_SHA, "Mapped netlist differs from stored official artifact identity")
        models = [pdk / "ihp-sg13cmos5l/libs.ref" / name for name in PDK_SHA]
        for name, expected in PDK_SHA.items():
            require(sha(pdk / "ihp-sg13cmos5l/libs.ref" / name) == expected,
                    "PDK model differs from recorded local gate-runtime identity: " + name)
        sources = [*rtl, *models, netlist, HERE / "tb_reset.v", Path(__file__).resolve(),
                   ROOT / "results/physical_closure_ci.json", ROOT / "results/gate_timing.json"]
        if (HERE / "README.md").is_file():
            sources.append(HERE / "README.md")
        inputs = {str(path): sha(path) for path in sources}
        report.update(input_sha256=inputs, tools={str(path): sha(path) for path in
            (compiler, runtime, suite / "libexec/iverilog")},
            netlist=str(netlist), netlist_sha256=NETLIST_SHA)

        def execute(command, folder, log, timeout):
            report["commands"].append([str(x) for x in command])
            save(output / "report.json", report)
            with (folder / log).open("x") as stream:
                completed = subprocess.run(list(map(str, command)), cwd=folder,
                                           stdout=stream, stderr=subprocess.STDOUT, timeout=timeout)
            return completed.returncode

        def compile_variant(name, source_list):
            folder = output / name
            folder.mkdir()
            binary = folder / "simulation.vvp"
            command = [compiler, "-g2012", "-s", "tb_reset", "-o", binary, *source_list, HERE / "tb_reset.v"]
            code = execute(command, folder, "compile.log", 60)
            report["compiles"][name] = dict(returncode=code, sources=list(map(str, source_list)),
                                            log_sha256=sha(folder / "compile.log"))
            require(code == 0, "Compilation failed: " + name)
            report["compiles"][name]["binary_sha256"] = sha(binary)
            return binary

        def replay(name, binary, mode=0, failure=None):
            folder = output / name
            folder.mkdir()
            code = execute([runtime, binary, "+mode=" + str(mode)], folder, "simulation.log", 30)
            text = (folder / "simulation.log").read_text()
            cases = re.findall(r"^CASE (\S+) PASS$", text, re.MULTILINE)
            terminal = re.search(r"^PASS public_pin_reset checks=(\d+) cases=(\d+)$", text, re.MULTILINE)
            if failure is None:
                accepted = code == 0 and terminal is not None and cases == case_ids() and int(terminal[2]) == len(cases)
            else:
                accepted = code != 0 and failure in text and terminal is None and "BENCH_GLOBAL_TIMEOUT" not in text
            item = dict(expected="specific_rejection" if failure else "pass", accepted=accepted,
                        returncode=code, mode=mode, required_failure=failure, completed_cases=cases,
                        checks=int(terminal[1]) if terminal else None,
                        log=str((folder / "simulation.log").relative_to(output)),
                        log_sha256=sha(folder / "simulation.log"))
            wave = folder / "public-pins.vcd"
            if wave.is_file():
                item["waveform"] = str(wave.relative_to(output))
                item["waveform_sha256"] = sha(wave)
            report["runs"][name] = item
            save(output / "report.json", report)
            print(("PASS " if accepted else "FAIL ") + name, flush=True)
            return accepted

        rtl_binary = compile_variant("compile-rtl", rtl)
        mapped_binary = compile_variant("compile-mapped", [*models, netlist])
        for kind, binary in (("rtl", rtl_binary), ("mapped", mapped_binary)):
            replay(kind + "-safe-sequence", binary)
            replay(kind + "-omitted-sampled-reset", binary, 1, "SAMPLED_RESET_REQUIRED")
            replay(kind + "-tt-default-unsampled-reset", binary, 2, "TT_DEFAULT_NO_SAMPLED_RESET")
        original = (ROOT / "src/project.v").read_text()
        needle = "assign uio_oe = (ena && rst_n) ?"
        require(original.count(needle) == 1, "Reset-mask mutation anchor is ambiguous")
        for name, expression, failure in (
            ("reset-mask-removed", "ena", "RESET_MASK_WITHOUT_CLOCK"),
            ("enable-mask-removed", "rst_n", "ENABLE_MASK_WITHOUT_CLOCK"),
        ):
            mutant = output / (name + ".v")
            mutant.write_text(original.replace(needle, "assign uio_oe = (" + expression + ") ?"))
            report.setdefault("mutations", {})[name] = dict(path=mutant.name, sha256=sha(mutant),
                before=needle, after="assign uio_oe = (" + expression + ") ?", production_source_edited=False)
            binary = compile_variant("compile-" + name, [mutant, ROOT / "src/programmable_output.v"])
            replay(name, binary, 0, failure)
        require(all(sha(Path(name)) == expected for name, expected in inputs.items()), "An input changed during replay")
        report["inputs_unchanged"] = True
        require(len(report["runs"]) == 8 and all(item["accepted"] for item in report["runs"].values()),
                "A positive replay or required negative control failed; inspect preserved first output")
        report["status"] = "passed"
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
    parser.add_argument("--netlist", type=Path, default=NETLIST)
    parser.add_argument("--pdk-root", type=Path, default=PDK)
    args = parser.parse_args()
    run(args.output.resolve(), args.suite.resolve(), args.netlist.resolve(), args.pdk_root.resolve())


if __name__ == "__main__":
    main()
