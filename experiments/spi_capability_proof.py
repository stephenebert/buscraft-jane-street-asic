#!/usr/bin/env python3
"""Reproduce the bounded SPI dependency lower bound on unchanged core RTL.

This is ordinary bounded SMT, not a new proof algorithm. The e3 SAT control
may use unreachable state; it does not synthesize a complete SPI program.
"""
from __future__ import annotations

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

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "build/tools/oss-cad-suite/bin"
STATE = {
    "program_valid": 64, "pc": 7, "shift_register": 8, "loop_counter": 8,
    "wait_counter": 12, "watchdog": 20, "input_meta": 4, "input_sync": 4,
    "pins": 4, "directions": 4, "received": 8, "running": 1,
    "paused": 1, "done": 1, "fault": 1,
}
STATE_BITS = sum(STATE.values())


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def audit_state(source: str) -> dict:
    """Fail closed if this core adds state not constrained by the harness."""
    text = re.sub(r"/\*.*?\*/|//[^\n]*|\(\*.*?\*\)", "", source, flags=re.S)
    header, body = text.split(");", 1)
    declared = {}
    for width, name in re.findall(r"output\s+reg\s*(\[[^]]+\])?\s*(\w+)", header):
        declared[name] = width_bits(width)
    memories = {}
    for width, names in re.findall(r"^\s*reg\s*(\[[^]]+\])?\s*([^;]+);", body, re.M):
        bits = width_bits(width)
        for name in names.split(","):
            match = re.fullmatch(r"\s*(\w+)\s*(\[[^]]+\])?\s*", name)
            if not match:
                raise ValueError("Unrecognized register declaration: " + name)
            name, array = match.groups()
            if name in declared or name in memories:
                raise ValueError("Duplicate state declaration: " + name)
            if array:
                memories[name] = {"word_bits": bits, "words": width_bits(array)}
            else:
                declared[name] = bits
    assigned = set(re.findall(r"\b(\w+)\s*(?:\[[^]]+\])?\s*<=", text))
    if declared != STATE or memories != {"program_memory": {"word_bits": 16, "words": 64}}:
        raise ValueError("Declared RTL state changed; manually review sharing instrumentation")
    if assigned != set(STATE) | {"program_memory"}:
        raise ValueError("RTL sequential assignment coverage changed: " + repr(sorted(assigned)))
    if re.search(r"\b(initial|always_latch|always_ff|integer|logic)\b", text):
        raise ValueError("New state/initialization syntax requires instrumentation review")
    if STATE_BITS != 147:
        raise ValueError("Unexpected state width")
    return {"declared_register_bits": declared, "shared_state_bits": STATE_BITS,
            "memories": memories, "shared_program_bits": 1024,
            "nonblocking_assignment_targets": sorted(assigned),
            "all_declared_state_and_assignment_targets_accounted_for": True}


def width_bits(width: str) -> int:
    if not width:
        return 1
    match = re.fullmatch(r"\[\s*(\d+)\s*:\s*(\d+)\s*\]", width)
    if not match:
        raise ValueError("Nonliteral state width needs manual audit: " + width)
    return abs(int(match[1]) - int(match[2])) + 1


def instrument(source: str) -> str:
    header = "module programmable_output (\n"
    if source.count(header) != 1 or source.count("endmodule") != 1:
        raise ValueError("Core module boundary changed")
    result = source.replace(header, header +
        "    input wire [1023:0] formal_image,\n"
        f"    input wire [{STATE_BITS-1}:0] formal_state,\n")
    block = "\n    // Verification-only initial-state constraints.\n"
    block += "    always @* if ($initstate)\n"
    block += "        assume({" + ", ".join(STATE) + "} == formal_state);\n"
    block += "    genvar word;\n"
    block += "    generate for (word = 0; word < 64; word = word + 1) begin\n"
    block += "        always @* if ($initstate)\n"
    block += "            assume(program_memory[word] == formal_image[16*word +: 16]);\n"
    block += "    end endgenerate\n"
    return result.replace("endmodule", block + "endmodule")


def harness(deadline: int) -> str:
    lines = ["module capability(input wire clk);",
             "(* anyconst *) reg [1023:0] image;",
             f"(* anyconst *) reg [{STATE_BITS-1}:0] seed;",
             "(* anyseq *) reg [1:0] common_sclk_cs;",
             "reg [3:0] step = 0;", "always @(posedge clk) step <= step + 1;"]
    for value in (0, 1):
        lines += [f"wire [3:0] p{value}, d{value};",
            f"wire [3:0] external{value} = {{common_sclk_cs[1], common_sclk_cs[0], 1'b1, 1'b{value}}};",
            f"wire [3:0] raw{value} = external{value} & (p{value} | ~d{value});",
            f"programmable_output c{value} (",
            ".formal_image(image), .formal_state(seed),",
            ".clk(clk), .rst_n(1'b1), .enable(1'b1),",
            ".program_write(1'b0), .program_address(6'd0), .program_data(16'd0),",
            ".clear_program(1'b0), .start(1'b0), .stop(1'b0),",
            ".resume_execution(1'b0), .write_tx(1'b0), .write_pc(1'b0),",
            ".write_count(1'b0), .host_data(8'd0),",
            f".pin_inputs(raw{value}), .pins(p{value}), .directions(d{value}),",
            ".received(), .running(), .paused(), .done(), .fault());"]
    lines += ["wire all_correct = d0[1] && !p0[1] && d1[1] && p1[1];",
              f"always @* if (step <= {deadline}) assert(!all_correct);", "endmodule"]
    return "\n".join(lines) + "\n"


def execute(command: list, log: Path, timeout: int, env: dict) -> dict:
    started = time.monotonic()
    try:
        proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, env=env, cwd=ROOT, start_new_session=True)
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
            output = stdout + stderr
            result = {"returncode": proc.returncode, "timed_out": False}
        except subprocess.TimeoutExpired:
            # Stop the smtbmc process and its solver, not merely their parent.
            os.killpg(proc.pid, signal.SIGKILL)
            stdout, stderr = proc.communicate()
            output = stdout + stderr
            output += f"\nRUNNER: process timeout after {timeout} seconds; inconclusive.\n"
            result = {"returncode": None, "timed_out": True}
        except KeyboardInterrupt:
            os.killpg(proc.pid, signal.SIGKILL)
            stdout, stderr = proc.communicate()
            output = stdout + stderr + "\nRUNNER: interrupted; inconclusive.\n"
            result = {"returncode": None, "timed_out": False, "error": "interrupted"}
    except OSError as error:
        output = f"RUNNER: could not execute command: {error}\n"
        result = {"returncode": None, "timed_out": False, "error": str(error)}
    log.write_text(output)
    result.update(command=command, wall_timeout_seconds=timeout,
                  elapsed_seconds=time.monotonic()-started, output=output)
    return result


def verdict(run: dict) -> str:
    text = run["output"]
    if run["timed_out"] or re.search(r"\b(timeout|timed out|unknown)\b", text, re.I):
        return "unknown"
    if run.get("error") or "Assumptions are unsatisfiable" in text:
        return "error"
    statuses = re.findall(r"Status: (\w+)", text)
    if run["returncode"] == 0 and statuses == ["PASSED"]:
        return "unsat"
    if run["returncode"] == 1 and statuses == ["FAILED"]:
        return "sat"
    return "error"


def run_case(output: Path, source: str, deadline: int, expected: str, env: dict) -> dict:
    folder = output / f"formal-e{deadline-1}"
    folder.mkdir()
    (folder / "instrumented.v").write_text(instrument(source))
    (folder / "harness.v").write_text(harness(deadline))
    model = folder / "model.smt2"
    script = folder / "check.ys"
    script.write_text(f'read_verilog -formal "{folder / "instrumented.v"}" "{folder / "harness.v"}"\n'
                      "hierarchy -top capability\nproc\nflatten\nmemory_collect\n"
                      "formalff -clk2ff -ff2anyinit\nopt_clean\n"
                      "formalff -anyinit2ff\nchformal -lower\n"
                      f'write_smt2 -wires "{model}"\n')
    compile_run = execute([str(TOOLS / "yosys"), "-Q", "-T", "-s", str(script)],
                          folder / "yosys.log", 60, env)
    result = {"last_capture_relative_edge": deadline-1, "last_smt_state": deadline,
              "expected": expected, "compile": {k: v for k, v in compile_run.items() if k != "output"}}
    if compile_run["returncode"] != 0 or compile_run["timed_out"]:
        result["verdict"] = "unknown" if compile_run["timed_out"] else "error"
    else:
        depth = str(deadline+1) if expected == "unsat" else f"{deadline}:{deadline+1}"
        command = [str(TOOLS / "yosys-smtbmc"), "-s", "yices", "-t", depth,
                   "--presat", "--timeout", "90", "--noprogress", "--dump-vcd",
                   str(folder / "witness.vcd"), str(model)]
        solver_run = execute(command, folder / "solver.log", 240, env)
        result["verdict"] = verdict(solver_run)
        result["solver"] = {k: v for k, v in solver_run.items() if k != "output"}
        result["solver"]["per_query_timeout_seconds"] = 90
        if result["verdict"] == "sat" and not (folder / "witness.vcd").is_file():
            result.update(verdict="error", error="SAT control produced no witness VCD")
    result["matches_expected"] = result["verdict"] == expected
    result["artifacts"] = {str(p.relative_to(output)): sha(p) for p in sorted(folder.iterdir()) if p.is_file()}
    print(f"FORMAL through e{deadline-1}: {result['verdict']} (expected {expected})", flush=True)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="New output directory; never overwrite")
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        parser.error("Output already exists; choose a fresh directory: " + str(output))
    if any(char in str(output) for char in ('"', "\n", "\r", "\\")):
        parser.error("Output path contains unsupported Yosys-script characters")
    output.mkdir(parents=True)
    src = ROOT / "src/programmable_output.v"
    source = src.read_text()
    env = dict(os.environ, PATH=str(TOOLS)+os.pathsep+os.environ.get("PATH", ""))
    report = {
        "schema": 1, "status": "running", "method": "Ordinary bounded SMT over two coupled unchanged-RTL cores",
        "formal_statement": "For every immutable shared 1024-bit image and every shared 147-bit initial non-memory state, and arbitrary common SCLK/CS samples, two histories with MOSI respectively 0 and 1 cannot both actively drive their required opposite MISO values at any SMT state 0..3 (initial state through e2). The e3 control asks whether such outputs are feasible at state 4.",
        "assumptions": [
            "Two copies start with identical full state, including synchronizer flops, program validity and all instruction words; arbitrary unreachable common states are allowed.",
            "Reset is inactive, enable is high, and all host/control writes, start, stop, clear and resume are disabled throughout the suffix.",
            "SCLK/CS vary arbitrarily but identically at each modeled step; the differing MOSI values are fixed through the checked suffix.",
            "Pads use deterministic low-wins resolution: external & (output | ~direction); released MISO is pulled high; a correct reply requires active MISO output enable.",
            "Unmodified synchronous RTL semantics, ideal digital inputs, two fixed synchronizer stages, outputs constant between core edges; no metastability or analog pad delays.",
        ],
        "spi_mapping": {
            "conditional_on": "The declared old G3 peer contract in docs/spi-capability-review.md; this runner proves a suffix dependency bound, not a standalone whole-SPI correctness theorem.",
            "commands": ["A4", "A5"], "required_first_response_bits": [0, 1],
            "identical_prefix": "The first seven bits, launch phase and CS history are identical, so any deterministic no-host-assistance firmware has identical state immediately before final-bit disclosure.",
            "clock_period_ns": 50, "chosen_legal_phase_in_periods": 0.5,
            "last_command_rise": "L", "final_bit_disclosure": "L-T",
            "first_capture_e0": "L-0.5T", "e1": "L+0.5T", "e2": "L+1.5T", "e3": "L+2.5T",
            "response_sample": "L+3T", "required_setup": "T", "stability_deadline": "L+2T",
            "suffix_coverage": "The actual MOSI changes again at L+2T, after e2. Thus holding it through e2 covers every core observation before the deadline. Arbitrary common SCLK/CS contains the actual shared suffix. At deadline L+2T outputs still equal post-e2 outputs.",
            "consequence_if_unsat": "No immutable image can satisfy the complete declared G3 SPI contract for all commands and legal phases, since the A4/A5 pair at this legal phase requires opposite actively driven outputs before e3.",
        },
        "limitations": [
            "Proof logs are not separately checked proof certificates; trust includes Yosys translation, smtbmc, Yices and this harness.",
            "SAT at e3 is only a satisfiable arbitrary-common-state control, not a reachable complete SPI program or proof of G4/G5/G6 feasibility.",
            "No FPGA, silicon, SDF, electrical, jitter or variable synchronizer latency claim.",
            "Timeouts and solver errors are inconclusive and never count as an impossible-program result.",
        ],
        "source_artifacts": {str(p.relative_to(ROOT)): sha(p) for p in [src, Path(__file__), ROOT / "docs/spi-capability-review.md"]},
        "bound_verified": False, "control_verified": False, "checks": [],
    }
    try:
        report["state_coverage_audit"] = audit_state(source)
        report["tools"] = {}
        for name, command in {"yosys": [str(TOOLS / "yosys"), "-V"],
                              "yices": [str(TOOLS / "yices-smt2"), "--version"]}.items():
            run = execute(command, output / f"{name}-version.log", 15, env)
            if run["returncode"] != 0:
                raise RuntimeError("Cannot obtain tool version: " + name)
            report["tools"][name] = {"version": run["output"].strip(), "path": command[0],
                                     "launcher_sha256": sha(Path(command[0]))}
        for deadline, expected in ((3, "unsat"), (4, "sat")):
            report["checks"].append(run_case(output, source, deadline, expected, env))
        if any(sha(ROOT / path) != value for path, value in report["source_artifacts"].items()):
            raise RuntimeError("A source input changed during execution")
        report["bound_verified"] = report["checks"][0]["matches_expected"]
        report["control_verified"] = report["checks"][1]["matches_expected"]
        if report["bound_verified"] and report["control_verified"]:
            report["status"] = "verified"
        elif any(c["verdict"] == "unknown" for c in report["checks"]):
            report["status"] = "unknown"
        else:
            report["status"] = "error"
    except Exception as error:
        report.update(status="error", error=f"{type(error).__name__}: {error}")
    finally:
        report["artifacts"] = {str(p.relative_to(output)): sha(p) for p in sorted(output.rglob("*")) if p.is_file()}
        (output / "report.json").write_text(json.dumps(report, indent=2)+"\n")
    print(f"Report: {output / 'report.json'}; status={report['status']}", flush=True)
    return 0 if report["status"] == "verified" else 2


if __name__ == "__main__":
    sys.exit(main())
