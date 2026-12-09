# SPDX-License-Identifier: Apache-2.0
"""Prove the frozen top's complete single-edge interconnect contract with Yosys.

Elaborate real modules before cutting. A child output is a free input to the
fabric and every child input is an observation. Expose FF Q, D, clock and
async-control pins in the same way. Prove the raw controls as well as D,
so an asynchronous clear cannot be replaced by a synchronous one.
"""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TOP = "tt_um_stephen_ebert_flex6"
ROUTES = (0xBA98, 0xFEDC, 0x3210, 0x7654)
FILES = ("flex_core.v", "flex_loader.v", "imem.vh", "shared_sram.v", "flex_top_6.v")
STATE = dict(
    reset_release=2,
    pad_permit=1,
    request_meta=1,
    request_sync=1,
    acknowledge=1,
    bank=1,
    host_bundle=7,
    **{f"owner{k}": 32 for k in range(4)},
)
MUTANTS = {
    "bank_member": ("{bank, host_bundle[3]}", "{bank, host_bundle[4]}"),
    "bank_toggle": ("bank <= host_bundle[4]", "bank <= host_bundle[5]"),
    "ack": ("acknowledge <= request_sync", "acknowledge <= request_meta"),
    "request_stage": ("request_sync <= request_meta", "request_sync <= ui_in[0]"),
    "reset_stage": ("rst_n && reset_release[1]", "rst_n && reset_release[0]"),
    "async_permission": ("pad_reset_n = rst_n && ena", "pad_reset_n = rst_n"),
    "status": ("done[selected] | paused[selected]", "done[selected] & paused[selected]"),
    "drive": ("pad_permit ? routed_directions", "pad_permit ? routed_pins"),
    "active_route": ("uio_in[route_active[", "uio_in[route_shadow["),
    "own_conflict": ("occupied = occupied | proposal[i*8 +: 8]", "occupied = peers"),
    "peer_conflict": ("reserved[(engine+3)%4]", "reserved[(engine+2)%4]"),
    "commit": ("else if (route_commit) owners", "else if (!route_commit) owners"),
    "loader_start": (
        ".start(start), .stop(stop), .resume_execution",
        ".start(stop), .stop(stop), .resume_execution",
    ),
    "shared_request": (".request(data_request)", ".request(data_write)"),
    "grant_permutation": ("data_slot[engine]", "data_slot[(engine+1)%4]"),
    "clock": ("shared_memory (\n        .clk(clk)", "shared_memory (\n        .clk(~clk)"),
}


def require(cond, why):
    if not cond:
        raise ValueError(why)


def run_yosys(folder, stage, commands):
    (folder / (stage + ".ys")).write_text(commands + "\n")
    with (folder / (stage + ".log")).open("w") as log:
        rc = subprocess.call(
            ["yosys", "-s", stage + ".ys"], cwd=folder, stdout=log, stderr=subprocess.STDOUT
        )
    text = (folder / (stage + ".log")).read_text()
    if rc or "Warning:" in text:
        raise RuntimeError(f"{stage} failed in {folder}\n{text[-1200:]}")
    return text


def cuts(modules):
    """Make every bit of each leaf and state interface independently observable."""
    top = modules[TOP]
    physical = {k: (p["direction"], len(p["bits"])) for k, p in top["ports"].items()}
    require(
        physical
        == {
            "ui_in": ("input", 8),
            "uo_out": ("output", 8),
            "uio_in": ("input", 8),
            "uio_oe": ("output", 8),
            "uio_out": ("output", 8),
            "ena": ("input", 1),
            "clk": ("input", 1),
            "rst_n": ("input", 1),
        },
        "top port shape",
    )
    expected = {"shared_memory": ("ram", "shared_sram", {})}
    for k, route in enumerate(ROUTES):
        expected[f"engines[{k}].core"] = (
            f"c{k}",
            "flex_core",
            dict(PROGRAM_ADDRESS_BITS=9, SHARED_DATA=1),
        )
        expected[f"engines[{k}].loader"] = (
            f"l{k}",
            "flex_loader",
            dict(PROGRAM_ADDRESS_BITS=9, QUAD=1, DEFAULT_ROUTE=route),
        )
    state = {}
    for key, width in STATE.items():
        name = f"engines[{key[-1]}].owners" if key.startswith("owner") else key
        bits = top["netnames"][name]["bits"]
        require(len(bits) == width, name)
        state[tuple(bits)] = key

    def expose(name, direction, bits):
        require(bits and name not in top["ports"] and name not in top["netnames"], name)
        top["ports"][name] = dict(direction=direction, bits=bits)
        top["netnames"][name] = dict(hide_name=0, bits=bits, attributes={})

    instances = {}
    for name, cell in list(top["cells"].items()):
        ty, ports = cell["type"], cell["connections"]
        if ty in modules:
            prefix, kind, params = expected.pop(name)
            require(ty.split("\\")[-1] == kind and not cell["parameters"], name)
            leaf = modules[ty]
            actual = {k: int(v, 2) for k, v in leaf.get("parameter_default_values", {}).items()}
            require(actual == params and ports.keys() == leaf["ports"].keys(), name)
            instances[name] = dict(module=kind, parameters=actual)
            for port, bits in ports.items():
                meta = leaf["ports"][port]
                require(
                    len(meta["bits"]) == len(bits)
                    and cell["port_directions"][port] == meta["direction"],
                    name + port,
                )
                expose(
                    prefix + "_" + port,
                    {"input": "output", "output": "input"}[meta["direction"]],
                    bits,
                )
        elif ty in ("$dff", "$adff"):
            require(
                set(ports) == ({"Q", "D", "CLK", "ARST"} if ty == "$adff" else {"Q", "D", "CLK"}),
                name,
            )
            q = state.pop(tuple(ports["Q"]))
            async_clear = q in ("reset_release", "pad_permit")
            require(ty == ("$adff" if async_clear else "$dff"), q)
            params = {k: int(v, 2) for k, v in cell["parameters"].items()}
            spec = dict(WIDTH=STATE[q], CLK_POLARITY=1)
            if async_clear:
                spec.update(ARST_POLARITY=0, ARST_VALUE=0)
                expose("ar_" + q, "output", ports["ARST"])
            require(params == spec, q)
            expose("q_" + q, "input", ports["Q"])
            expose("d_" + q, "output", ports["D"])
            expose("clk_" + q, "output", ports["CLK"])
        else:
            require(ty.startswith("$") and "ff" not in ty and "latch" not in ty, ty)
            continue
        del top["cells"][name]
    require(not state and not expected and not top.get("memories"), "unbound instance or state")
    inputs = [b for p in top["ports"].values() if p["direction"] == "input" for b in p["bits"]]
    require(
        len(inputs) == len(set(inputs)) and all(type(b) is int for b in inputs),
        "a symbolic input is aliased or tied off",
    )
    return top, instances


def cat(items):
    return "{" + ", ".join(reversed(list(items))) + "}"


def equations():
    """Expected signals come from the host, pin ownership and slot specifications."""
    # Model async clear pins separately. With the remaining registers active,
    # ACK takes the synchronized bit on a pending request. With no request,
    # that same bit already equals ACK. The bank only tracks E/F selectors.
    eq = {f"clk_{name}": "clk" for name in STATE}
    eq.update(
        ar_reset_release="rst_n",
        ar_pad_permit="ena & rst_n",
        d_reset_release="{q_reset_release[0], 1'b1}",
        d_pad_permit="q_reset_release[0]",
        d_host_bundle="ui_in[7:1]",
        d_request_meta="on & ui_in[0]",
        d_request_sync="on & q_request_meta",
        d_acknowledge="on & q_request_sync",
        d_bank="on & ((change & toggle) ? bundle[4] : q_bank)",
        ram_active="on",
        ram_clk="clk",
    )
    lines = [
        "wire [7:0] bundle = {q_host_bundle, 1'b0};",
        "wire ready = q_reset_release[1] & rst_n;",
        "wire on = ena & ready;",
        "wire toggle = q_acknowledge ^ q_request_sync;",
        "wire change = (bundle & 8'he6) == 8'he6;",
    ]
    status = []
    for prop in ("request", "write", "address", "payload"):
        eq["ram_" + prop] = cat(f"c{k}_data_{prop}" for k in range(4))
    for k, default in enumerate(ROUTES):
        core, loader = f"c{k}_", f"l{k}_"
        for unit in (core, loader):
            eq[unit + "clk"] = "clk"
            eq[unit + "rst_n"] = "ready"
            eq[unit + "enable"] = "ena"
        for field in (
            "program_write clear_program start stop resume_execution write_tx "
            "write_pc write_count pc_upper_page program_address program_data host_data"
        ).split():
            eq[core + field] = loader + field
        returns = "running paused done fault program_read_data program_read_valid received"
        for field in returns.split():
            eq[loader + field] = core + field
        eq[core + "data_slot"] = f"ram_slot[{k}]"
        eq[core + "data_read"] = "ram_read_data"
        eq[loader + "transport"] = "bundle[2:1]"
        eq[loader + "nibble"] = "bundle[7:4]"
        lines.append(f"wire sel{k} = (q_bank == {k >> 1}) & (bundle[3] == {k & 1});")
        eq[loader + "request"] = f"sel{k} & on & toggle & !change"
        fields = [
            "q_acknowledge",
            loader + "readback",
            core + "running",
            core + "done | " + core + "paused",
            core + "fault | " + loader + "loader_error",
        ]
        status.append(f"(sel{k} ? {cat(fields)} : 8'd0)")
        eq[core + "pin_inputs"] = cat(
            f"uio_in[{loader}route_active[{4 * j + 2}:{4 * j}]]" for j in range(4)
        )

        # Compare all enabled descriptor pairs directly. An idle peer still
        # reserves a pad, regardless of its instantaneous direction or data.
        wanted = [f"{loader}route_shadow[{4 * j + 3}:{4 * j}]" for j in range(4)]
        claims = [f"({w} == 4'd{8 + i})" for w in wanted for i in range(8)]
        reset = sum(
            1 << (j * 8 + ((default >> (4 * j)) & 7)) for j in range(4) if default & (8 << (4 * j))
        )
        eq[f"d_owner{k}"] = (
            f"!on ? 32'h{reset:08x} : {loader}route_commit ? {cat(claims)} : q_owner{k}"
        )
        duplicates = [
            f"({loader}route_shadow[{4 * j + 3}] & ({wanted[j]} == {wanted[i]}))"
            for j in range(4)
            for i in range(j)
        ]
        occupied = []
        for pad in range(8):
            peer = " | ".join(
                f"q_owner{peer}[{8 * pin + pad}]"
                for peer in range(4)
                if peer != k
                for pin in range(4)
            )
            own = " | ".join(claims[pad::8])
            occupied.append(f"(({peer}) & ({own}))")
        eq[loader + "route_conflict"] = " | ".join(duplicates + occupied)

    eq["uo_out"] = "q_pad_permit ? (" + " | ".join(status) + ") : 8'b0"
    for out, source in (("uio_out", "pins"), ("uio_oe", "directions")):

        def bit(i, field):
            terms = [
                f"(c{k}_{field}[{j}] & q_owner{k}[{8 * j + i}])" for k in range(4) for j in range(4)
            ]
            return "(q_pad_permit & (" + " | ".join(terms) + "))"

        eq[out] = cat(bit(pad, source) for pad in range(8))
    return lines, eq


def miter(ports):
    lines, eq = equations()
    ins = {k: len(p["bits"]) for k, p in ports.items() if p["direction"] == "input"}
    outs = {k: len(p["bits"]) for k, p in ports.items() if p["direction"] == "output"}
    require(set(eq) == set(outs), set(eq) ^ set(outs))
    require(sum(ins.values()) == 757 and sum(outs.values()) == 713, "changed interface")

    def widths(n):
        return f"[{n - 1}:0] " if n > 1 else ""

    inputs = [f"input wire {widths(n)}{name}" for name, n in sorted(ins.items())]
    examples = {f"host{k}": f"l{k}_request" for k in range(4)}
    examples.update(
        change_bank="d_bank & !q_bank & on",
        reset_while_enabled="ena & !ar_reset_release & !ar_pad_permit",
        disable_only="!ena & ar_reset_release & !ar_pad_permit",
        commit="on & l1_route_commit & !l1_route_conflict & (q_owner1 != d_owner1)",
        conflict="on & l2_route_conflict",
        driven="uio_oe == 8'hff && uio_out != 0",
    )
    tests = ["output wire bad", *(f"output wire {n}" for n in examples)]
    sv = ["module comparison(\n" + ",\n".join(inputs + tests) + ");"]
    sv.extend(f"wire {widths(n)}{k};" for k, n in sorted(outs.items()))
    sv.append("fabric actual (.*);")
    sv.extend(lines)
    sv.extend(f"assign {n} = {expr};" for n, expr in examples.items())
    sv.append("assign bad = " + " ||\n".join(f"({k} != ({expr}))" for k, expr in eq.items()) + ";")
    sv.append("endmodule")
    return "\n".join(sv) + "\n", list(examples), sum(ins.values()), sum(outs.values())


def prove(folder, top_src, good):
    folder.mkdir()
    for name in FILES:
        (folder / name).write_bytes((ROOT / "src" / name).read_bytes())
    (folder / FILES[-1]).write_text(top_src)
    run_yosys(
        folder,
        "elab",
        "read_verilog -sv imem.vh flex_core.v flex_loader.v shared_sram.v flex_top_6.v\n"
        f"hierarchy -check -top {TOP}\nproc\nwrite_json full.json",
    )
    raw = json.loads((folder / "full.json").read_text())
    top, instances = cuts(raw["modules"])
    (folder / "cut.json").write_text(json.dumps({"modules": {"fabric": top}}))
    source, witnesses, n_input, n_output = miter(top["ports"])
    (folder / "comparison.sv").write_text(source)
    extra = "\n".join(f"sat -set {name} 1 -show {name}" for name in witnesses) if good else ""
    options = "-verify" if good else "-falsify -show-inputs -dump_vcd witness.vcd"
    log = run_yosys(
        folder,
        "compare",
        "read_json cut.json\nread_verilog -sv comparison.sv\n"
        "hierarchy -check -top comparison\nproc; flatten; opt; check -assert\n"
        f"sat -prove bad 0 -show bad {options}\n" + extra,
    )
    if good:
        require("SAT proof finished - no model found: SUCCESS!" in log, "top mismatch")
        require(log.count("SAT solving finished - model found:") == len(witnesses), "dead witness")
    else:
        require("SAT proof finished - model found: FAIL!" in log, "undetected mutation")
        require((folder / "witness.vcd").stat().st_size > 0, "missing counterexample")
        # Each mutant still has its top source, scripts, cut circuit and counterexample.
        (folder / "full.json").unlink()
    return dict(
        instance_parameters=instances,
        symbolic_bits=n_input,
        observed_bits=n_output,
        external_input_bits=19,
        external_output_bits=24,
        leaf_output_bits=n_input - 19 - sum(STATE.values()),
        leaf_input_bits=n_output - 24 - sum(STATE.values()) - len(STATE) - 2,
        state_bits=sum(STATE.values()),
        state_words=STATE,
        witnesses=witnesses,
        comparison_sha256=sha256(source.encode()).hexdigest(),
    )


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--out", type=Path, required=True)
    opts = args.parse_args()
    out = opts.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    hashes = {p: sha256((ROOT / "src" / p).read_bytes()).hexdigest() for p in FILES}
    manifest = (ROOT / "experiments/build7/qualification-inputs.sha256").read_text().splitlines()
    recorded = {path: sha for sha, path in (row.split() for row in manifest)}
    require(all(recorded["src/" + p] == digest for p, digest in hashes.items()), "frozen sources")
    source = (ROOT / "src" / FILES[-1]).read_text()
    report = prove(out / "baseline", source, True)
    report.update(
        source_sha256=hashes,
        mismatch="UNSAT",
        mutations={},
        scope="Single top transition. Unconstrained FF state and leaf outputs. "
        "All leaf inputs, top outputs, FF D, clocks and asynchronous controls. "
        "Elaborated parameters and FF polarities checked structurally.",
    )
    print(
        "top mismatch UNSAT", report["symbolic_bits"], "inputs", report["observed_bits"], "outputs"
    )
    for name, (old, new) in MUTANTS.items():
        require(source.count(old) == 1, name)
        mutant = source.replace(old, new)
        check = prove(out / name, mutant, False)
        require(check["comparison_sha256"] == report["comparison_sha256"], name)
        report["mutations"][name] = dict(mismatch="SAT", sha256=sha256(mutant.encode()).hexdigest())
        print(name, "SAT")
    (out / "result.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
