# SPDX-License-Identifier: Apache-2.0
"""Check whether differences left by the extra pin tests are observable."""

from concurrent.futures import ThreadPoolExecutor
import argparse
import json
from pathlib import Path
import subprocess
from campaign import HERE, ROOT, digest, sites
from prove import unique, expose
from survivors import PROFILES

CONTROLS = {"core-004": "two-samples", "loader-126": "reset", "loader-088": "step"}

LOADER_TOP = """
module compare (
    input wire clk, rst_n, enable, request,
    input wire [1:0] transport, input wire [3:0] nibble,
    input wire [7:0] received, input wire [15:0] program_read_data,
    input wire program_read_valid, running, paused, done, fault, route_conflict,
    output wire same_state, same_signals
);
    wire [145:0] ref_view, edited_view;
    REF #(.PROGRAM_ADDRESS_BITS(9), .QUAD(1), .DEFAULT_ROUTE(16'hROUTE)) good (
        .view(ref_view), INPUTS);
    EDIT #(.PROGRAM_ADDRESS_BITS(9), .QUAD(1), .DEFAULT_ROUTE(16'hROUTE)) changed (
        .view(edited_view), INPUTS);
    assign same_state = ref_view[145:47] == edited_view[145:47];
    assign same_signals = ref_view[46:0] == edited_view[46:0];
endmodule
"""
LOADER_INPUTS = """clk rst_n enable request transport nibble received program_read_data
program_read_valid running paused done fault route_conflict"""
CORE_TOP = """
module compare (
    input wire clk, rst_n, enable, program_write, clear_program, start,
               stop, resume_execution, write_tx, write_pc, pc_upper_page,
               write_count, data_slot,
    input wire [8:0] program_address,
    input wire [15:0] fetch_word, program_data, data_read,
    input wire [7:0] host_data, input wire [3:0] pin_inputs,
    output wire same_state, same_visible
);
    wire [712:0] ref_view, edited_view;
    REF #(.PROGRAM_ADDRESS_BITS(9), .SHARED_DATA(1)) good (.view(ref_view), INPUTS);
    EDIT #(.PROGRAM_ADDRESS_BITS(9), .SHARED_DATA(1)) changed (.view(edited_view), INPUTS);
    assign same_state = ref_view == edited_view;
    // Exclude exactly the two four-bit sampling registers.
    assign same_visible = ref_view[712:8] == edited_view[712:8];
endmodule
"""
CORE_INPUTS = """clk rst_n enable program_write program_address program_data clear_program
start stop resume_execution write_tx write_pc pc_upper_page write_count host_data pin_inputs
data_slot data_read fetch_word"""
CORE_VIEW = """
assign view = {program_valid, observed_port, data_request, data_write,
    data_address, data_payload, program_read_data, program_read_valid,
    pc,pins,directions,shift_register,received,accumulator,word_acc,
    loop_counter,wait_counter,watchdog,running,paused,done,fault,
    edge_armed,load_pending,input_sync,input_meta};
"""


def bind_ports(names):
    return ", ".join(f".{n}({n})" for n in names.split())


def loader_pair(source, edited):
    def instrument(text, name):
        text = unique(text, "module flex_loader", f"module {name}")
        text = unique(
            text,
            "    input wire clk,",
            "    output wire [145:0] view,\n    input wire clk,",
        )
        return unique(
            text, "endmodule", (HERE / "visible_loader.vh").read_text() + "\nendmodule"
        )

    pair = instrument(source, "REF") + instrument(edited, "EDIT")
    top = LOADER_TOP.replace("INPUTS", bind_ports(LOADER_INPUTS))
    # The four independent instances see exactly the same traffic. Check
    # all default routes in a single miter rather than inferring one from another.
    blocks = []
    for route in PROFILES:
        top_body = top[top.index("    wire [145:0]") : top.index("endmodule")]
        top_body = top_body.replace("hROUTE", "h" + route)
        for net in (
            "ref_view",
            "edited_view",
            "good",
            "changed",
            "same_state",
            "same_signals",
        ):
            top_body = top_body.replace(net, net + "_" + route)
        blocks.append(f"wire same_state_{route}, same_signals_{route};\n" + top_body)
    top = top[: top.index("    wire [145:0]")] + "\n".join(blocks)
    for output in ("same_state", "same_signals"):
        top += (
            f"assign {output} = "
            + " && ".join(output + "_" + r for r in PROFILES)
            + ";\n"
        )
    return pair + top + "endmodule\n"


def core_pair(source, edited):
    def instrument(text, name):
        text, stub = expose(text)
        text = unique(text, "module flex_core", f"module {name}")
        text = unique(
            text,
            "    output wire bad, decoding,\n    output wire [4:0] differences,",
            "    output wire [712:0] view,",
        )
        return unique(text, "endmodule", CORE_VIEW + "\nendmodule"), stub

    prod, ram = instrument(source, "REF")
    mutant, _ = instrument(edited, "EDIT")
    return ram + prod + mutant + CORE_TOP.replace("INPUTS", bind_ports(CORE_INPUTS))


def run(folder, variant):
    record, src, edited = variant
    name = record["id"]
    path = folder / name
    path.mkdir()
    if name.startswith("loader"):
        design = loader_pair(src.read_text(), edited)
        properties = {
            "reset": "-seq 2 -set-at 1 rst_n 0 -prove-skip 1 -prove same_state 1",
            "step": "-seq 2 -set-at 1 same_state 1 -prove-skip 1 -prove same_state 1",
            "outputs": "-seq 1 -set same_state 1 -prove same_signals 1",
        }
    else:
        if name not in ("core-002", "core-003") and name not in CONTROLS:
            raise RuntimeError("new core survivor requires review")
        design = core_pair(src.read_text(), edited)
        reset = "-set-at 1 rst_n 0"
        first = reset + " -set-at 2 rst_n 1 -set-at 2 start 0"
        second = first + " -set-at 3 rst_n 1 -set-at 3 start 0"
        properties = {
            "reset": "-seq 2 " + reset + " -prove-skip 1 -prove same_visible 1",
            "one-sample": "-seq 3 " + first + " -prove-skip 2 -prove same_visible 1",
            "two-samples": "-seq 4 " + second + " -prove-skip 3 -prove same_state 1",
        }
    (path / "pair.sv").write_text(design)
    script = [
        "read_verilog -formal -sv pair.sv",
        "hierarchy -check -top compare",
        "proc; flatten; opt; check -assert",
    ]
    if name in CONTROLS:
        script.append(
            f"sat {properties[CONTROLS[name]]} -falsify -dump_vcd witness.vcd"
        )
    else:
        script += [
            f"sat {prop} -verify -dump_vcd failure.vcd" for prop in properties.values()
        ]
    (path / "run.ys").write_text("\n".join(script) + "\n")
    with (path / "log").open("w") as stream:
        subprocess.run(
            ["yosys", "-s", "run.ys"],
            cwd=path,
            stdout=stream,
            stderr=subprocess.STDOUT,
            check=True,
        )
    log = (path / "log").read_text()
    if name in CONTROLS:
        if (
            "Warning:" in log
            or "model found: FAIL!" not in log
            or not (path / "witness.vcd").exists()
        ):
            raise RuntimeError(f"expected a counterexample in {path}")
        return name, {CONTROLS[name]: "SAT"}
    if "Warning:" in log or log.count("no model found: SUCCESS!") != len(properties):
        raise RuntimeError(f"review {path}")
    print(name, "proved", flush=True)
    return name, {p: "UNSAT" for p in properties}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--supplement", type=Path, required=True)
    cli.add_argument("--jobs", type=int, default=2)
    args = cli.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    survivor_ids = {
        k for k, v in json.loads(args.supplement.read_text())["cases"].items() if not v
    }
    selected = [m for m in sites() if m[0]["id"] in survivor_ids | CONTROLS.keys()]
    if not selected or len(selected) != len(survivor_ids) + len(CONTROLS):
        raise RuntimeError("survivor list mismatch")
    with ThreadPoolExecutor(args.jobs) as pool:
        results = dict(pool.map(lambda m: run(out, m), selected))
    controls = {n: results.pop(n) for n in CONTROLS}
    files = [
        HERE / f
        for f in (
            "visible_loader.vh",
            "projection.py",
            "survivors.py",
            "campaign.py",
            "prove.py",
        )
    ]
    files.append(ROOT / "src/imem.vh")
    report = dict(
        sources={str(p.relative_to(ROOT)): digest(p) for p in files},
        supplement_sha256=digest(args.supplement),
        checks=results,
        negative_controls=controls,
    )
    (out / "projection.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
