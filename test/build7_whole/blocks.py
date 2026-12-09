# SPDX-License-Identifier: Apache-2.0
"""Run leaf proofs and check the actual hierarchy at the SRAM cut points."""

from pathlib import Path
import json
import subprocess
import sys
import argparse

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ISA = HERE.parent / "build7_isa_proof"
sys.path.insert(0, str(ISA))
from prove import unique  # noqa: E402
from survivors import classify, PROFILES  # noqa: E402


def require(ok, why):
    if not ok:
        raise RuntimeError(why)


def yosys(out, text):
    (out / "run.ys").write_text(text)
    with (out / "log").open("w") as log:
        subprocess.run(
            ["yosys", "-s", "run.ys"],
            cwd=out,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
        )
    result = (out / "log").read_text()
    require("Warning:" not in result, "unexpected Yosys warning")
    return result


def memory(out, name, change=None):
    folder = out / name
    folder.mkdir()
    model = (ROOT / "src/imem.vh").read_text()
    model = unique(model, "    A_CLK,", "    arbitrary, observed, A_CLK,")
    model = unique(
        model,
        "endmodule",
        """
    input [15:0] arbitrary;
    output [44:0] observed;
    assign A_DOUT=arbitrary;
    assign observed={A_MEN,A_WEN,A_REN,A_ADDR,A_DIN,A_BM,A_DLY};
endmodule""",
    )
    src = (ROOT / "src/shared_sram.v").read_text()
    if change:
        src = unique(src, *change)
    src = unique(
        src,
        "module shared_sram (",
        """module shared_sram (
    input wire [15:0] arbitrary, output wire bad, output wire [5:0] observable,""",
    )
    src = unique(
        src, "    reg [8:0] cursor;", "    wire [44:0] actual;\n    reg [8:0] cursor;"
    )
    src = unique(src, " dmem (", " dmem (.arbitrary(arbitrary),.observed(actual),")
    src = unique(src, "endmodule", (HERE / "memory.vh").read_text() + "\nendmodule")
    (folder / "miter.sv").write_text(model + src)
    cases = [0, 32] + [op + (1 << i) for op in (0, 16, 32) for i in range(4)]
    queries = (
        ""
        if change
        else "".join(
            f"sat -seq 1 -set observable {v} -show observable\n" for v in cases
        )
    )
    test = "-falsify -dump_vcd witness.vcd" if change else "-verify"
    log = yosys(
        folder,
        """read_verilog -formal -sv miter.sv
hierarchy -check -top shared_sram
proc; flatten; opt; check -assert
"""
        + queries
        + f"sat -seq 2 -prove-skip 1 -prove bad 0 {test} -show observable\n",
    )
    if change:
        require("model found: FAIL!" in log and (folder / "witness.vcd").exists(), name)
        return "SAT"
    require(
        log.count("SAT solving finished - model found:") == len(cases),
        "grant witnesses",
    )
    require("no model found: SUCCESS!" in log, "shared memory")
    return dict(difference="UNSAT", witnesses=cases)


def structure(out):
    out.mkdir()
    sources = " ".join(
        str(ROOT / "src" / n)
        for n in (
            "imem.vh",
            "flex_core.v",
            "flex_loader.v",
            "shared_sram.v",
            "flex_top_6.v",
        )
    )
    top = "tt_um_stephen_ebert_flex6"
    yosys(
        out,
        f"""read_verilog -sv {sources}
hierarchy -check -top {top}
proc; opt_clean; check -assert
write_json design.json
flatten; opt_clean; check -assert
""",
    )
    modules = json.loads((out / "design.json").read_text())["modules"]
    result = {}

    def inspect(name, path):
        module = modules[name]
        clk = module["ports"]["clk"]["bits"]
        count = 0
        for key, cell in module["cells"].items():
            kind = cell["type"]
            pins = cell["connections"]
            where = path + "/" + key
            if kind in ("$dff", "$adff"):
                require(
                    pins["CLK"] == clk
                    and int(cell["parameters"]["CLK_POLARITY"], 2) == 1,
                    where,
                )
                count += len(pins["Q"])
            elif kind == "RM_IHPSG13_1P_512x16_c2_bm_bist":
                require(pins["A_CLK"] == clk, where)
                require(
                    sum(len(v) for k, v in pins.items() if k.startswith("A_BIST"))
                    == 46,
                    where,
                )
                require(
                    all(
                        bit == "0"
                        for k, v in pins.items()
                        if k.startswith("A_BIST")
                        for bit in v
                    ),
                    where,
                )
                result[where] = "SRAM"
            elif kind in modules:
                require(pins["clk"] == clk, where)
                inspect(kind, where)
            else:
                require(
                    kind.startswith("$")
                    and not any(k in kind for k in ("latch", "ff", "mem")),
                    where,
                )
        suffix = name.split(chr(92))[-1]
        require(
            count
            == {top: 142, "flex_loader": 99, "flex_core": 624, "shared_sram": 10}[
                suffix
            ],
            path,
        )
        result[path] = count

    inspect(top, "top")
    require(list(result.values()).count("SRAM") == 5 and len(result) == 15, "hierarchy")
    require(
        sum(i for i in result.values() if isinstance(i, int)) == 3044, "state count"
    )
    return result


def run(out):
    out.mkdir(parents=True, exist_ok=False)
    report = dict(hierarchy=structure(out / "structure"))
    report["arbitration"] = memory(out, "arbiter")
    changes = {
        "clear-end": ("if (&cursor)", "if (&cursor[7:0])"),
        "slot": ("cursor[1:0]", "cursor[2:1]"),
        "direction": ("access && store", "access && !store"),
        "grant-init": ("active && initialized ?", "active ?"),
        "data": ("payload[owner*16 +: 16]", "payload[15:0]"),
    }
    changes["read-enable"] = ("access && !store", "access")
    report["mutations"] = {k: memory(out, k, v) for k, v in changes.items()}
    loader = (ROOT / "src/flex_loader.v").read_text()
    report["loaders"] = {
        route: classify(out / route, "loader", loader, route) for route in PROFILES
    }
    require(set(report["loaders"].values()) == {"UNSAT"}, "loader")
    for name, old, new in (
        ("bank-default", "route_active <= DEFAULT_ROUTE", "route_active <= 0"),
        ("fault", "loader_error <= error_next", "loader_error <= !error_next"),
    ):
        report["mutations"][name] = classify(
            out / name, "loader", unique(loader, old, new)
        )
        require(report["mutations"][name] == "SAT", name)
    (out / "result.json").write_text(
        json.dumps(report, sort_keys=True, indent=2) + "\n"
    )
    print("Verified hierarchy, shared port, four loaders and seeded faults")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    run(parser.parse_args().out.resolve())
