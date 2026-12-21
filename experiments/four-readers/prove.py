# SPDX-License-Identifier: Apache-2.0
"""How many fresh reader clocks can one engine answer in two execution edges?"""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SRC = ROOT / "src"
PORTS = """
    input wire [15:0] word_in,
    output wire [103:0] arch,
    output wire [511:0] validity,
    output wire [7:0] stages, pad_state,
    output wire [1:0] observed,
    output wire [11:0] fetch,
    output wire [26:0] data_bus,
    output wire legal, stable, step_ok, exclusive,
"""


def replace(s, before, after):
    if s.count(before) != 1:
        raise ValueError("Instrumentation site: " + before)
    return s.replace(before, after)


def miter(control, sensor=False):
    core = (SRC / "flex_core.v").read_text()
    ram = (SRC / "imem.vh").read_text()
    if control:
        # Negative control: let OUT copy two clocks to two data lines.
        core = replace(
            core,
            "else pins <= instruction[3:0];",
            "else pins <= {input_sync[2],1'b0,input_sync[0],1'b0};",
        )
    ports = PORTS
    monitors = (HERE / "monitor.vh").read_text()
    if sensor:
        ports += """
    input wire [23:0] sample,
    output wire startable, ready_before, initial_sensor, fixed_sample, sensor_step,
"""
        monitors += (HERE / "sensor.vh").read_text()
    core = replace(core, "    input  wire        clk,", ports + "    input  wire        clk,")
    core = replace(
        core,
        "    wire [15:0] instruction;",
        "    wire [11:0] observed_bus;\n    wire [15:0] instruction;",
    )
    core = replace(core, " imem (", " imem (\n            .word_in(word_in), .bus(observed_bus),")
    core = replace(core, "endmodule", monitors + "endmodule")
    ram = replace(ram, "    A_CLK,", "    word_in, bus, A_CLK,")
    ram = replace(
        ram,
        "endmodule",
        """
    input [15:0] word_in;
    output [11:0] bus;
    assign A_DOUT = word_in;
    assign bus = {A_MEN,A_WEN,A_REN,A_ADDR};
endmodule""",
    )
    return ram + "\n" + core + "\n" + (HERE / "pair.sv").read_text()


def solve(out, name, design, top, commands, params="", falsify=False):
    folder = out / name
    folder.mkdir()
    (folder / "miter.sv").write_text(design)
    setup = f"""read_verilog -formal -sv miter.sv
{params}
hierarchy -check -top {top}
proc; flatten; opt_clean; check -assert
"""
    script = setup + "".join(
        c + (" -falsify -dump_vcd control.vcd\n" if falsify else " -verify\n") for c in commands
    )
    (folder / "run.ys").write_text(script)
    with (folder / "log").open("w") as log:
        job = subprocess.run(
            ["yosys", "-s", "run.ys"], cwd=folder, stdout=log, stderr=subprocess.STDOUT
        )
    result = (folder / "log").read_text()
    expected = "model found: FAIL!" if falsify else "no model found: SUCCESS!"
    if job.returncode or result.count(expected) != len(commands) or "Warning:" in result:
        raise RuntimeError(f"See {folder}/log\n" + result[-1200:])
    print(name, len(commands), expected, flush=True)
    return dict(
        checks=len(commands),
        query_sha256=sha256(script.encode()).hexdigest(),
        design_sha256=sha256(design.encode()).hexdigest(),
        verdict="counterexample" if falsify else "proved",
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, required=True)
    out = cli.parse_args().out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    props = ROOT / "test/build7_properties"
    subprocess.run([sys.executable, "-B", props / "run.py", "--out", out / "routing"], check=True)
    previous = json.loads((props / "results.json").read_bytes())
    if previous != json.loads((out / "routing/summary.json").read_bytes()):
        raise ValueError("Different router, slot, control results or proof inputs")
    results = {}
    design = miter(False)
    loader = replace(
        (SRC / "flex_loader.v").read_text(),
        "    input wire clk,",
        "    output wire exclusive, input wire clk,",
    )
    loader = replace(loader, "endmodule", "assign exclusive=!(program_write && start);\nendmodule")
    results["loader"] = solve(
        out,
        "loader",
        loader,
        "flex_loader",
        ["sat -seq 1 -prove exclusive 1"],
        "chparam -set PROGRAM_ADDRESS_BITS 9 -set QUAD 1 flex_loader",
    )
    results["armed"] = solve(
        out,
        "armed",
        design,
        "flex_core",
        [
            "sat -seq 2 -set-at 1 rst_n 0 -prove-skip 1 -prove step_ok 1",
            "sat -seq 2 -set-at 1 legal 1 -set-at 1 exclusive 1 -set-at 2 stable 1 "
            "-prove-skip 1 -prove step_ok 1",
        ],
        "chparam -set PROGRAM_ADDRESS_BITS 9 -set SHARED_DATA 1 flex_core",
    )
    results["sensor"] = solve(
        out,
        "sensor",
        miter(False, sensor=True),
        "flex_core",
        [
            "sat -seq 2 -set-at 1 startable 1 -prove-skip 1 -prove initial_sensor 1",
            "sat -seq 2 -set-at 1 ready_before 1 -set-at 2 fixed_sample 1 "
            "-prove-skip 1 -prove sensor_step 1",
        ],
        "chparam -set PROGRAM_ADDRESS_BITS 9 -set SHARED_DATA 1 flex_core",
    )
    # Emit the second TX bit in place of the first. Select a high MSB
    # followed by a low bit and hold all assumptions from the proof.
    shifted = replace(
        miter(False, sensor=True),
        "pins[instruction[4:3]] <= shift_register[0];",
        "pins[instruction[4:3]] <= shift_register[1];",
    )
    results["shift_control"] = solve(
        out,
        "shift_control",
        shifted,
        "flex_core",
        [
            "sat -seq 2 -set-at 1 ready_before 1 -set-at 2 fixed_sample 1 "
            "-set-at 1 pc 3 -set-at 1 sample 24'h800000 -set-at 1 edge_armed 1 "
            "-set-at 1 input_sync 1 -prove-skip 1 -prove sensor_step 1 "
            "-show sample -show pc -show pins -show shift_register",
        ],
        "chparam -set PROGRAM_ADDRESS_BITS 9 -set SHARED_DATA 1 flex_core",
        falsify=True,
    )
    # One edge needs only the selected input_sync. The following edge
    # additionally needs input_meta at that same index.
    prefix = "-set-at 1 same 1 -set-at 1 armed_ok 1 "
    pre = prefix + "-set-at 1 now_equal 1 "
    both = prefix + "-set-at 1 selected 1 "
    two = "sat -seq 3 " + both + "-set-at 2 repeated 1 -prove-skip 2 -prove same_pads 1"
    results["dependencies"] = solve(
        out,
        "dependencies",
        design,
        "pair",
        [
            "sat -seq 2 -prove-skip 1 -prove pipeline 1",
            "sat -seq 1 -set same 1 -prove same_ram 1",
            "sat -seq 1 " + pre + "-prove same_fetch 1",
            "sat -seq 2 " + pre + "-prove-skip 1 -prove same 1",
            two,
        ],
    )
    # A prepared EDGE_SHIFT does respond if we *change* the chosen
    # input. Keep DOUT enabled and require a concrete counterexample.
    active = (
        " -set-at 1 outputs_a 8'h02 -set-at 1 x.running 1 "
        "-set-at 1 x.pc 0 -set-at 1 x.fault 0 -set-at 1 x.done 0 "
    )
    results["sensitivity"] = solve(
        out,
        "sensitivity",
        design,
        "pair",
        [
            "sat -seq 2 "
            + prefix
            + active
            + "-set-at 1 word_in 16'h810c -set-at 1 x.input_sync 0 -set-at 1 y.input_sync 1 "
            "-prove-skip 1 -prove same_pads 1 -show outputs_a -show outputs_b"
        ],
        falsify=True,
    )
    results["control"] = solve(
        out,
        "control",
        miter(True),
        "pair",
        [
            two + " -set-at 1 outputs_a 8'h0a -set-at 1 x.pc 0 -set-at 1 x.running 1 "
            "-set-at 1 x.fault 0 -set-at 1 x.done 0 -set-at 1 x.input_meta 0 "
            "-set-at 1 y.input_meta 4 -set-at 1 x.input_sync 0 -set-at 1 y.input_sync 4 "
            "-set-at 1 word_in 16'h2000 -set-at 2 word_in 16'h1000 "
            "-show word_in -show outputs_a -show outputs_b"
        ],
        falsify=True,
    )

    record = dict(
        yosys=subprocess.check_output(["yosys", "-V"], text=True).strip(),
        router_and_slots=previous,
        results=results,
        files={
            name: sha256((HERE / name).read_bytes()).hexdigest()
            for name in ["monitor.vh", "sensor.vh", "pair.sv", "prove.py"]
        },
    )
    (out / "proof.json").write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
    print("PASS. One core, at most one fresh clock through both execution edges.")


if __name__ == "__main__":
    main()
