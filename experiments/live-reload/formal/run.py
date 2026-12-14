# SPDX-License-Identifier: Apache-2.0
"""Check the saved isolation result or solve the paired RTL transition afresh."""

import argparse
import json
import subprocess
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SRC = ROOT / "src"
FILES = ("imem.vh", "flex_core.v", "flex_loader.v", "flex_top_6.v", "shared_sram.v")
TOP = "tt_um_stephen_ebert_flex6"
MACRO = "RM_IHPSG13_1P_512x16_c2_bm_bist"
CORE = """pins directions received running paused done fault program_valid pc
          shift_register accumulator word_acc loop_counter wait_counter watchdog
          edge_armed load_pending input_meta input_sync""".split()
LOADER = """frame_byte frame_low frame_high load_address staged_low staged_valid
            loader_error snapshot snapshot_valid read_high read_select
            diagnostic_snapshot diagnostic_present diagnostic_word_valid
            diagnostic_state read_pending route_active route_shadow""".split()
COVERS = ("stop", "clear", "write", "readback", "start", "bank")
CONTROLS = ("wrong_engine", "changed_pin", "shared_write", "changed_return")


def require(ok, why):
    if not ok:
        raise ValueError(why)


def yosys(out, name, script):
    (out / f"{name}.ys").write_text(script + "\n")
    with (out / f"{name}.log").open("w") as log:
        result = subprocess.run(["yosys", "-s", f"{name}.ys"], cwd=out,
                                stdout=log, stderr=subprocess.STDOUT)
    data = (out / f"{name}.log").read_text()
    require(not result.returncode and "Warning:" not in data, name + "\n" + data[-1200:])
    return data


def cut(top):
    """Expose the complete register and SRAM boundaries after flattening."""
    nets = top["netnames"]
    ports = top["ports"]

    def wire(name):
        return nets[name]["bits"]

    def expose(name, bits, direction="output"):
        require(bits and name not in nets and name not in ports, name)
        nets[name] = dict(hide_name=0, bits=bits, attributes={})
        ports[name] = dict(direction=direction, bits=bits)

    def join(rows):
        return [bit for row in rows for bit in row]

    flops, memories = {}, {}
    for name, cell in list(top["cells"].items()):
        kind, pins = cell["type"], cell["connections"]
        if kind in ("$dff", "$adff"):
            q = tuple(pins["Q"])
            require(q not in flops and pins["CLK"] == wire("clk"), name)
            args = {k: int(v, 2) for k, v in cell["parameters"].items()}
            expected = dict(CLK_POLARITY=1, WIDTH=len(q))
            if list(q) in [wire("reset_release"), wire("pad_permit")]:
                expected.update(ARST_VALUE=0, ARST_POLARITY=0)
                require(kind == "$adff", name)
                expose("reset_n_" + ("release" if len(q) == 2 else "permit"), pins["ARST"])
            else:
                require(kind == "$dff", name)
            require(args == expected and len(pins["D"]) == len(q), name)
            flops[q] = pins["D"]
        elif kind == MACRO:
            tied = {"A_CLK": wire("clk"), "A_DLY": ["1"], "A_BM": ["1"] * 16}
            for pin in ("CLK", "EN", "MEN", "WEN", "REN", "ADDR", "DIN", "BM"):
                tied["A_BIST_" + pin] = ["0"] * {"ADDR": 9, "DIN": 16, "BM": 16}.get(pin, 1)
            widths = dict(A_DOUT=16, A_ADDR=9, A_DIN=16, A_MEN=1, A_REN=1, A_WEN=1)
            require(all(pins[k] == v for k, v in tied.items()), name)
            require({k: len(v) for k, v in pins.items() if k not in tied} == widths, name)
            memories[name] = pins
        else:
            require(kind.startswith("$") and not any(x in kind for x in ("ff", "latch", "mem")), kind)
            continue
        del top["cells"][name]

    next_bits = {}

    def state(port, names, size):
        q = join(wire(name) for name in names)
        d = join(flops.pop(tuple(wire(name))) for name in names)
        require(len(q) == len(d) == size, port)
        next_bits.update(zip(q, d))
        expose("q_" + port, q, "input")
        expose("d_" + port, d)

    # Bit order within a packed port runs from low to high.
    bases = [f"engines[{i}]." for i in range(4)]
    state("power", ["reset_release", "pad_permit"], 3)
    state("host", ["host_bundle", "bank", "acknowledge", "request_sync", "request_meta"], 11)
    state("phase", ["shared_memory.cursor", "shared_memory.initialized"], 10)
    state("ownership", [base + "owners" for base in bases], 128)
    names = ["core." + n for n in CORE] + ["loader." + n for n in LOADER]
    state("engines", [base + n for base in bases for n in names], 4 * 723)
    require(not flops and not top.get("memories"), "unclassified register or memory")
    for alias, name in dict(frame="loader.frame_byte", route="loader.route_active",
                            pending="core.load_pending", selected_req="loader.request",
                            issue_stop="core.stop", issue_clear="core.clear_program",
                            issue_readback="loader.request_read", issue_start="core.start").items():
        expose(alias, join(wire(base + name) for base in bases))
    for name in ("pending", "running", "route"):
        bits = wire(name)
        expose("next_" + name, [next_bits[bit] for bit in bits])
    for n in ("data_request", "data_write", "data_slot", "data_address", "running"):
        expose("tap_" + n, wire(n))

    imem = [memories.pop(base + "core.sram_store.imem") for base in bases]
    dmem = memories.pop("shared_memory.dmem")
    require(not memories, "extra macro")
    for pin in ("DOUT", "ADDR", "DIN", "MEN", "REN", "WEN"):
        direction = "input" if pin == "DOUT" else "output"
        expose("im_" + pin, join(m["A_" + pin] for m in imem), direction)
        expose("dm_" + pin, dmem["A_" + pin], direction)
    inputs = join(p["bits"] for p in ports.values() if p["direction"] == "input")
    require(len(inputs) == len(set(inputs)) == 3044 + 5*16 + 19 and
            all(isinstance(b, int) for b in inputs), "tied or aliased inputs")


def run(out):
    out.mkdir(parents=True, exist_ok=False)
    for f in FILES:
        (out / f).write_bytes((SRC / f).read_bytes())
    (out / "pair.sv").write_bytes((HERE / "pair.sv").read_bytes())
    yosys(out, "elaborate", "read_verilog -lib imem.vh\nread_verilog " + " ".join(FILES[1:]) +
          f"\nhierarchy -check -top {TOP}\nproc; flatten; opt_clean; check -assert\nwrite_json flat.json")
    top = json.loads((out / "flat.json").read_text())["modules"][TOP]
    cut(top)
    (out / "edge.json").write_text(json.dumps({"modules": {"edge_logic": top}}))
    for target in range(4):
        script = [
            "read_json edge.json",
            "read_verilog -sv pair.sv",
            f"chparam -set K {target} pair",
            "hierarchy -check -top pair",
            "proc; flatten; opt; check -assert",
            "sat -verify -prove violation 0 -show violation",
        ]
        for signal in COVERS + CONTROLS:
            script.append(f"sat -set {signal} 1 -show {signal} -show-inputs "
                          f"-dump_vcd k{target}_{signal}.vcd")
        log = yosys(out, f"k{target}", "\n".join(script))
        require("SAT proof finished - no model found: SUCCESS!" in log, "failed implication")
        require(log.count("SAT solving finished - model found:") == len(COVERS + CONTROLS),
                "missing witness")
        for name in COVERS + CONTROLS:
            require((out / f"k{target}_{name}.vcd").stat().st_size, name)
        print(f"E{target} isolation step UNSAT, 6 examples and 4 negative controls SAT", flush=True)


def receipt():
    paths = [SRC / f for f in FILES] + [HERE / "pair.sv", HERE / "run.py"]
    inputs = {str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in paths}
    manifest = (ROOT / "experiments/build7/qualification-inputs.sha256").read_text().splitlines()
    frozen = {row.split()[1]: row.split()[0] for row in manifest}
    require(all(inputs["src/" + f] == frozen["src/" + f] for f in FILES), "RTL identity")
    return dict(sources=inputs, state_bits_per_copy=3044,
                checks={f"E{k}": dict(violation="UNSAT", examples=dict.fromkeys(COVERS, "SAT"),
                                      controls=dict.fromkeys(CONTROLS, "SAT")) for k in range(4)})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="solve with Yosys in a new directory")
    out = parser.parse_args().out
    record = receipt()
    if out:
        run(out)
        require(record == receipt(), "sources changed")
        record["yosys"] = subprocess.check_output(["yosys", "-V"], text=True).strip()
        (out / "proof.json").write_text(json.dumps(record, sort_keys=True, indent=2) + "\n")
    else:
        saved = json.loads((HERE / "proof.json").read_text())
        print("Saved result only. Run with --out to solve again.", saved.pop("yosys"))
        require(record == saved, "source hash or result mismatch")
        print("4 isolation steps UNSAT, 24 examples SAT, 16 negative controls SAT")
