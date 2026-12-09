# SPDX-License-Identifier: Apache-2.0
"""Prove the entire one-edge Build 7 execution contract, then challenge it."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CORE = ROOT / "src/flex_core.v"
RAM = ROOT / "src/imem.vh"
EXPECTED = "789efacbf44d2e3ff11582a095cfdcbc270b65ddf800b597f26326e74430a278"
PORTS = """
    input wire [15:0] fetch_word,
    output wire bad, decoding,
    output wire [4:0] differences,
"""
CONTROLS = {
    "word-add": ("word_acc + {accumulator", "word_acc ^ {accumulator", "4b04"),
    "polynomial": ("16'ha001", "16'ha003", "4b05"),
    "stop-store": ("!stop && !clear_program", "1 && !clear_program", "4e00"),
    "armed": ("else if (edge_armed)", "else if (!edge_armed)", "8100"),
    "pause-page": ("{pc_upper_page, host_data}", "{1'b0, host_data}", "d000"),
    "validity": (
        "program_valid[program_address] <= 1'b1",
        "program_valid[program_address] <= 1'b0",
        "0000",
    ),
    "illegal": (
        "if (instruction[11:0] != 0) execution_fault;\n                            else begin",
        "if (instruction[11:0] == 1) execution_fault;\n                            else begin",
        "0002",
    ),
    "host-read": (
        "program_read_valid ? instruction",
        "program_read_valid ? ~instruction",
        "dead",
    ),
}


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def unique(s, old, new):
    if s.count(old) != 1:
        raise ValueError("check instrumentation site: " + old)
    return s.replace(old, new)


def expose(design):
    """Retain the actual instance and connections, replacing only its model."""
    design = unique(
        design, "    input  wire        clk,", PORTS + "    input  wire        clk,"
    )
    design = unique(
        design,
        "    wire [15:0] instruction;",
        "    wire [44:0] observed_port;\n    wire [15:0] instruction;",
    )
    design = unique(
        design,
        " imem (",
        " imem (\n            .word_in(fetch_word), .port_out(observed_port),",
    )
    stub = unique(RAM.read_text(), "    A_CLK,", "    word_in, port_out, A_CLK,")
    stub = unique(
        stub,
        "endmodule",
        """    input [15:0] word_in;
    output [44:0] port_out;
    assign A_DOUT = word_in;
    assign port_out = {A_MEN,A_WEN,A_REN,A_ADDR,A_DIN,A_BM,A_DLY};
endmodule""",
    )
    return design, stub


def miter(design):
    device, stub = expose(design)
    device = unique(
        device, "endmodule", (HERE / "contract.vh").read_text() + "\nendmodule"
    )
    return stub + "\n" + (HERE / "step.sv").read_text() + "\n" + device


def solve(folder, design, options):
    folder.mkdir()
    (folder / "miter.sv").write_text(design)
    script = (
        """read_verilog -formal -sv miter.sv
chparam -set PROGRAM_ADDRESS_BITS 9 -set SHARED_DATA 1 flex_core
hierarchy -check -top flex_core
proc; flatten; opt; check -assert
"""
        + options
        + "\n"
    )
    (folder / "run.ys").write_text(script)
    with (folder / "log").open("w") as stream:
        job = subprocess.run(
            ["yosys", "-s", "run.ys"],
            cwd=folder,
            stdout=stream,
            stderr=subprocess.STDOUT,
        )
    log = (folder / "log").read_text()
    if job.returncode or "Warning:" in log:
        raise RuntimeError(f"{folder}\n{log[-1400:]}")
    return log


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    if digest(CORE) != EXPECTED:
        raise ValueError("wrong Build 7 source")
    sources = [CORE, RAM, HERE / "step.sv", HERE / "contract.vh", HERE / "prove.py"]
    records = dict(
        sources={str(p.relative_to(ROOT)): digest(p) for p in sources},
        formula="all pre-states and inputs, one transition, two-state",
        opcode_groups={},
        negative_controls={},
    )
    device = CORE.read_text()
    operations = []
    for op in "0123456789abcdef":
        op_arg = f"fetch_word[15:12] 4'h{op}"
        operations += [
            f"sat -seq 1 -set {op_arg} -set decoding 1 -show fetch_word",
            f"sat -seq 2 -set-at 1 {op_arg} -prove-skip 1 -prove bad 0 -verify -show differences",
        ]
    log = solve(out / "core", miter(device), "\n".join(operations))
    parts = re.findall(
        r"SAT (?:solving finished - model found:|proof finished - no model found: SUCCESS!)",
        log,
    )
    if len(parts) != 32 or not all(
        "solving" in parts[i] and "proof" in parts[i + 1] for i in range(0, 32, 2)
    ):
        raise RuntimeError("missing opcode cover or proof")
    for op in "0123456789abcdef":
        records["opcode_groups"][op] = dict(decode_witness="SAT", difference="UNSAT")
    print("16 decode witnesses and 16 complete one-edge proofs", flush=True)
    for name, (old, new, word) in CONTROLS.items():
        edited = unique(device, old, new)
        inputs = {
            "word-add": "-set-at 1 decoding 1 -set-at 1 accumulator 0 -set-at 1 received 1 -set-at 1 word_acc 1 ",
            "stop-store": "-set-at 1 stop 1 -set-at 1 data_slot 1 ",
        }.get(name, "")
        log = solve(
            out / name,
            miter(edited),
            f"sat -seq 2 -set-at 1 fetch_word 16'h{word} {inputs}-prove-skip 1 -prove bad 0 "
            "-falsify -show-inputs -show state_vector -show predicted_q -show word_acc -show differences "
            "-dump_vcd witness.vcd",
        )
        if "model found: FAIL!" not in log or not (out / name / "witness.vcd").exists():
            raise RuntimeError("missing control witness: " + name)
        records["negative_controls"][name] = dict(
            before=old,
            after=new,
            word=word,
            constraints=inputs.strip(),
            difference="SAT",
        )
        print("counterexample:", name, flush=True)
    (out / "proof.json").write_text(json.dumps(records, indent=2) + "\n")


if __name__ == "__main__":
    main()
