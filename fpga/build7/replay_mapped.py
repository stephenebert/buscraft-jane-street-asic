# SPDX-License-Identifier: Apache-2.0
"""Replay the unchanged connector bench against an archived ECP5 synth.json.

Run from the source root with OSS CAD Suite on PATH.

    python3 -B -m fpga.build7.replay_mapped ../fpga-test/build7-readback ../fpga-test/new-mapped

Yosys supplies functional models for the logic cells. Its RAM and PLL cells
are black boxes. Model only this netlist's single enabled RAM port and drive
the PLL outputs with the bench's ideal clock and lock-loss sequence. The
model checks address, enables, clock polarity, width and initialization
before use. All controller logic, memory connections and pad enables come
from the original mapped design. This is zero-delay functional simulation.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import shutil
import subprocess

from fpga.build7.build import CASES, HERE, ROOT, TASKS, check_trace, digest, require, save


def validate_cells(netlist):
    cells = json.loads(netlist.read_text())["modules"]["ulx3s_quad"]["cells"]
    counts = Counter(c["type"] for c in cells.values())
    require(counts["DP16KD"] == 5 and counts["EHXPLLL"] == 1, "memory or PLL count")
    pll = next(c for c in cells.values() if c["type"] == "EHXPLLL")
    params = pll["parameters"]
    require(params["FEEDBK_PATH"] == "INT_OP" and params["CLKOP_ENABLE"] == "ENABLED"
            and int(params["CLKI_DIV"], 2) == 1 and int(params["CLKFB_DIV"], 2) == 2,
            "expected 25 to 50 MHz PLL")
    for cell in cells.values():
        if cell["type"] != "DP16KD":
            continue
        p, c = cell["parameters"], cell["connections"]
        require(int(p["DATA_WIDTH_A"], 2) == 18 and p["REGMODE_A"] == "NOREG"
                and p["WRITEMODE_A"] == "NORMAL" and p["CSDECODE_A"] == "0b000"
                and p["CLKAMUX"] == "CLKA", "unsupported RAM configuration")
        for n in range(64):
            require(int(p[f"INITVAL_{n:02X}"], 2) == 0, "nonzero memory initialization")
        for name in ("CEB", "WEB", "CLKB", "RSTA", "CSA0", "CSA1", "CSA2", "ADA2", "ADA3"):
            require(c[name] == ["0"], f"unexpected {name}")
        require(c["CLKA"] == pll["connections"]["CLKOP"] and c["OCEA"] == ["1"]
                and c["ADA0"] == c["ADA1"] == c["WEA"], "RAM clock or byte write")
    return counts


def models(library):
    # Preserve the actual Yosys primitive interfaces, including parameters.
    def declaration(file, name):
        data = (library / file).read_text()
        start = data.index("module " + name + "(")
        return data[start:data.index("endmodule", start)]

    def bus(signal, high, low=0):
        return "{" + ", ".join(f"{signal}{i}" for i in range(high, low-1, -1)) + "}"

    ram = declaration("cells_sim_ecp5.v", "DP16KD")
    pll = declaration("cells_bb_ecp5.v", "EHXPLLL")
    return f"""
{ram}
    reg [17:0] mem [0:1023];
    reg [17:0] data_out;
    wire [9:0] addr = {bus("ADA",13,4)};
    integer i;
    initial for (i=0; i<1024; i=i+1) mem[i] = 0;
    always @(posedge CLKA) if (CEA) begin
        if (WEA) mem[addr] <= {bus("DIA",17)};
        else data_out <= mem[addr];
    end
    assign {bus("DOA",17)} = data_out;
endmodule

{pll}
    assign CLKOP = board_test.clk;
    assign LOCK = board_test.locked;
endmodule

module quad_fpga_io(input wire clk, locked, reset_n, input wire [7:0] ui,
    output wire [7:0] uo, output wire clock_probe, inout wire [7:0] pad);
    reg clk25 = 0;
    always @(negedge clk) clk25 <= !clk25;
    ulx3s_quad mapped(.clk25(clk25), .reset_n(reset_n), .ui(ui),
        .uo(uo), .clock_probe(clock_probe), .pad(pad));
endmodule
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    ref, out = args.reference.resolve(), args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    library = Path(subprocess.check_output(["yosys-config", "--datdir"], text=True).strip()) / "lattice"
    synth = ref / "synth.json"
    original = digest(synth)
    counts = validate_cells(synth)
    summary = json.loads((ref / "result.json").read_text())
    require(digest(ref / "simulation.json") == summary["simulation_sha256"], "reference digest")
    reference = json.loads((ref / "simulation.json").read_text())
    for path in (HERE / "bench.sv", HERE / "word_checks.vh", TASKS, HERE / "build.py",
                 ROOT / "examples/build6/decode.py", ROOT / "examples/build6/run.py"):
        require(digest(path) == summary["inputs"][str(path.relative_to(ROOT))], f"changed {path}")
    (out / "models.v").write_text(models(library))
    commands = []

    def run(folder, log, args):
        commands.append(list(map(str, args)))
        save(out / "commands.json", commands)
        with (folder / log).open("w") as stream:
            subprocess.run(args, cwd=folder, stdout=stream, stderr=subprocess.STDOUT, check=True)

    script = f'read_json "{synth}"\nwrite_verilog -noattr mapped.v\n'
    (out / "export.ys").write_text(script)
    run(out, "export.log", ["yosys", "-s", "export.ys"])
    run(out, "compile.log", ["iverilog", "-g2012", "-DNO_INCLUDES", "-I", library,
        "-I", HERE, "-I", TASKS.parent, "-s", "board_test", "-o", "mapped.vvp",
        library.parent / "simcells.v", library / "common_sim.vh", library / "ccu2c_sim.vh",
        "models.v", "mapped.v", HERE / "bench.sv"])
    results = {}
    for case in CASES:
        folder = out / case
        folder.mkdir()
        expected = reference["results"][case]
        for name in ["requests.hex", "e0.hex", "e1.hex", "e2.hex", "e3.hex"]:
            shutil.copyfile(ref / case / name, folder / name)
        require([digest(folder / f"e{i}.hex") for i in range(4)] == expected["program_sha256"],
                "program mismatch")
        sizes = [f"+S{i}={n}" for i,n in enumerate(expected["words_per_engine"])]
        run(folder, "run.log", ["vvp", out / "mapped.vvp", *sizes])
        events = (folder / "run.log").read_text()
        require("PASS board startup" in events and all(
            f"PASS engine {i} profile 0701 ADD16=1401 CRC16=4b37" in events for i in range(4)),
            "connector test did not complete")
        _, row = check_trace(folder)
        require(row["waveform_sha256"] == expected["waveform_sha256"] == digest(ref / case / "pads.csv"),
                f"mapped and RTL samples differ for {case}")
        results[case] = row
        print("PASS", case, row["waveform_sha256"], flush=True)
    require(digest(synth) == original, "synthesis netlist changed")
    save(out / "result.json", dict(
        scope="Zero-delay ECP5 synthesis netlist, ideal PLL clock and lock, behavioral DP16KD port A",
        netlist_sha256=original, mapped_verilog_sha256=digest(out / "mapped.v"),
        models_sha256=digest(out / "models.v"), script_sha256=digest(Path(__file__)),
        library_sha256={f:digest(library / f) for f in ("../simcells.v", "common_sim.vh", "ccu2c_sim.vh",
                                                    "cells_sim_ecp5.v", "cells_bb_ecp5.v")},
        reference_sha256=digest(ref / "simulation.json"), cell_counts=counts,
        samples_per_case=48440, engine_word_checks_per_case=4, results=results))


if __name__ == "__main__":
    main()
