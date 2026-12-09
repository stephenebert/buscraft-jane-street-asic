# SPDX-License-Identifier: Apache-2.0
"""Universal one-transition proofs and reset-reachable public core-port tests."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from experiments.prepared_bit.candidate import materialize  # noqa: E402

STATE = {
    "program_valid": 128,
    "pc": 8,
    "shift_register": 8,
    "accumulator": 8,
    "loop_counter": 8,
    "wait_counter": 12,
    "watchdog": 20,
    "input_meta": 4,
    "input_sync": 4,
    "pins": 4,
    "directions": 4,
    "received": 8,
    "running": 1,
    "paused": 1,
    "done": 1,
    "fault": 1,
}
WRITE = "if (rst_n && enable && !running && program_write)\n            program_memory[program_address] <= program_data;"


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f"nonunique instrumentation site: {old}")
    return source.replace(old, new)


def coupled(source, name):
    # An arbitrary common SRAM read word covers all images. The proof checks
    # fetch addresses, write enables, addresses/data and the real validity bits.
    if source.count(WRITE) != 1:
        raise ValueError("RAM write differs from the checked memory contract")
    size = sum(STATE.values())
    source = replace_once(
        source,
        "module flex_core (",
        f"module {name} (\n    input wire [15:0] memory_word,\n    output wire [{size - 1}:0] arch,\n    output wire [6:0] fetch,\n    output wire store,dispatch,",
    )
    source = replace_once(source, "= program_memory[fetch_address];", "= memory_word;")
    return replace_once(
        source,
        "endmodule",
        "assign fetch=fetch_address;\nassign store=rst_n && enable && !running && program_write;\n"
        + "assign dispatch=rst_n && enable && !clear_program && !stop && running && watchdog != 1 && !paused && wait_counter==0 && !pc[7] && fetch_valid;\n"
        + "assign arch={"
        + ",".join(STATE)
        + "};\nendmodule",
    )


def miter():
    size = sum(STATE.values())
    return f"""module legacy_miter(input clk,rst_n,enable,program_write,clear_program,start,stop,resume_execution,
        input write_tx,write_pc,write_count,input [6:0] program_address,input [15:0] program_data,memory_word,
        input [7:0] host_data,input [3:0] pin_inputs,output equal,output reserved);
      wire [{size - 1}:0] r_state,c_state;
      wire [6:0] r_fetch,c_fetch;
      wire r_store,c_store,r_dispatch,c_dispatch;
      wire [15:0] r_data,c_data;wire r_valid,c_valid;
      release_model r(.arch(r_state),.fetch(r_fetch),.store(r_store),.dispatch(r_dispatch),.program_read_data(r_data),
          .program_read_valid(r_valid),.pins(),.directions(),.received(),.running(),.paused(),.done(),.fault(),.*);
      candidate_model c(.arch(c_state),.fetch(c_fetch),.store(c_store),.dispatch(c_dispatch),.program_read_data(c_data),
          .program_read_valid(c_valid),.pins(),.directions(),.received(),.running(),.paused(),.done(),.fault(),.*);
      assign equal= r_state==c_state && r_fetch==c_fetch && r_store==c_store && r_dispatch==c_dispatch && r_data==c_data && r_valid==c_valid;
      assign reserved=r_dispatch && memory_word[15:5]==11'h408;
    endmodule"""


def main():
    a = argparse.ArgumentParser(description=__doc__)
    for name in ("yosys", "iverilog", "vvp"):
        a.add_argument("--" + name, default=name)
    a.add_argument("--output", type=Path, required=True)
    options = a.parse_args()
    out = options.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    # Make relative CLI paths independent of the per-proof working directory.
    for name in ("yosys", "iverilog", "vvp"):
        value = getattr(options, name)
        if "/" in value:
            setattr(options, name, str(Path(value).resolve()))
    cand = materialize(out / "candidate.v")
    original = (ROOT / "hardware/build3/src/flex_core.v").read_text()
    modified = cand.read_text()
    report = {
        "yosys": subprocess.run(
            [options.yosys, "-V"], check=True, capture_output=True, text=True
        ).stdout.strip(),
        "candidate_sha256": hashlib.sha256(cand.read_bytes()).hexdigest(),
        "release_sha256": hashlib.sha256((ROOT / "hardware/build3/src/flex_core.v").read_bytes()).hexdigest(),
        "inputs_sha256": {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (
                HERE / "transition.vh",
                HERE / "operands_tb.v",
                Path(__file__),
                HERE.parent / "candidate.py",
                HERE.parent / "edge_shift.patch",
            )
        },
        "checks": {},
    }

    def tool(key, argv, marker, negative=False):
        p = subprocess.run(argv, cwd=out, capture_output=True, text=True, timeout=90)
        result = p.stdout + p.stderr
        (out / f"{key}.log").write_text(result)
        if p.returncode or marker not in result:
            raise RuntimeError(f"{key} failed: {result[-1200:]}")
        report["checks"][key] = dict(kind="reject mutation" if negative else "pass", marker=marker)
        print(key, marker, flush=True)

    tool(
        "compile",
        [
            options.iverilog,
            "-g2012",
            "-s",
            "prepared_operands_tb",
            "-o",
            "operands.vvp",
            str(cand),
            str(HERE / "operands_tb.v"),
        ],
        "",
    )
    tool("operands", [options.vvp, "operands.vvp"], "PASS encodings=32 consecutive_edges=256")
    for mode in ("transitions", "invariant", "legacy"):
        for mutate in (False, True):
            key = mode + ("_mutated" if mutate else "")
            source = modified
            if mode in ("transitions", "invariant"):
                if mutate and mode == "invariant":
                    source = replace_once(
                        source,
                        "fault <= 1'b1;\n            wait_counter <= 12'd0;\n            watchdog <= 20'd0;\n            edge_armed <= 1'b0;",
                        "fault <= 1'b1;\n            wait_counter <= 12'd0;\n            watchdog <= 20'd0;\n            edge_armed <= edge_armed;",
                    )
                elif mutate:
                    source = replace_once(
                        source, "else if (edge_armed) begin", "else if (1'b1) begin"
                    )
                model = replace_once(
                    source, "endmodule", (HERE / "transition.vh").read_text() + "\nendmodule"
                )
                top = "flex_core"
                options_sat = (
                    "-set-at 1 arm_valid 1 -prove arm_valid 1"
                    if mode == "invariant"
                    else "-prove-asserts"
                )
            else:
                if mutate:
                    source = replace_once(
                        source,
                        "else pins[instruction[1:0]] <=\n                                        shift_register[0] ^ instruction[3];",
                        "else pins[instruction[1:0]] <=\n                                        shift_register[1] ^ instruction[3];",
                    )
                model = (
                    coupled(original, "release_model")
                    + coupled(source, "candidate_model")
                    + miter()
                )
                top = "legacy_miter"
                options_sat = "-set-at 1 equal 1 -set-at 1 reserved 0 -prove equal 1"
            model_path = out / f"{key}.v"
            model_path.write_text(model)
            script = out / f"{key}.ys"
            script.write_text(
                f"read_verilog -sv -formal {model_path.name}\nprep -top {top} -flatten\nchformal -lower\nmemory_map\nopt\ncheck -assert\nsat -seq 2 -set-init-def -set-def-inputs {options_sat} -prove-skip 1 "
                + ("-falsify" if mutate else "-verify")
                + " -timeout 60\n"
            )
            marker = "model found: FAIL!" if mutate else "no model found: SUCCESS!"
            tool(key, [options.yosys, "-Q", "-T", "-s", str(script)], marker, mutate)
    (out / "results.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
