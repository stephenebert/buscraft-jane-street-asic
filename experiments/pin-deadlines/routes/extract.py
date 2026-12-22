# SPDX-License-Identifier: Apache-2.0
"""Extract routed I/O constraints and edge estimates for each Buscraft pin binding."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import re
import subprocess

TOP = "tt_um_stephen_ebert_flex6"
NL = f"final/nl/{TOP}.nl.v"
SDC = "screen.sdc"
SPEF = f"final/spef/nom/{TOP}.nom.spef"
CORNERS = ("slow_1p08V_125C", "typ_1p20V_25C", "fast_1p32V_m40C")
POL = ("rise", "fall")
MARK = {"rise": "^", "fall": "v"}
KINDS = ("max", "min")
ENG = LOG = range(4)
PADS = range(8)
PORTS = ("inputs", "outputs", "oe")


def digest(file):
    return sha256(file.read_bytes()).hexdigest()


def regs(net):
    ff = re.findall(r"sg13cmos5l_dfrbpq_1\s+(\w+)\s*\(([^;]*)\);", net)

    def get(signal):
        (q,) = [cell for cell, pins in ff if ".Q(\\" + signal + " )" in pins]
        return q

    return [
        dict(
            **{
                name: [get(f"engines[{e}].core.{name}[{logical}]") for logical in LOG]
                for name in ("input_meta", "input_sync", "pins")
            },
            directions=[get(f"directions[{4 * e + logical}]") for logical in LOG],
        )
        for e in ENG
    ]


def requests(reg):
    for e, logical in product(ENG, LOG):
        meta, sync, pin, oe = [
            reg[e][g][logical] for g in ("input_meta", "input_sync", "pins", "directions")
        ]
        yield ("sync", e, logical), meta, sync
        for m in LOG:
            yield ("commit", e, logical, m), sync, reg[e]["pins"][m]
        for p in PADS:
            yield ("inputs", e, logical, p), f"uio_in[{p}]", meta
            yield ("outputs", e, logical, p), pin, f"uio_out[{p}]"
            yield ("oe", e, logical, p), oe, f"uio_oe[{p}]"


def select(node, term):
    if node.startswith("uio_"):
        return "[get_ports {" + node + "}]"
    return "[get_pins {" + node + "/" + term + "}]"


def checks(reg):
    for mode in ("audit", "nom"):
        if mode == "nom":
            yield "unset_timing_derate"
        for key, a, b in requests(reg):
            if mode == "nom" and key[0] not in PORTS:
                continue
            prefix = f"report_checks -from {select(a, 'CLK')} -to {select(b, 'D')}"
            for k in KINDS if mode == "audit" else ("max",):
                for edge in POL if key[0] in PORTS else ("both",):
                    delay = k if edge == "both" else k + "_" + edge
                    yield 'puts "BEGIN ' + " ".join(map(str, (mode, *key, k, edge))) + '"'
                    yield f"{prefix} -path_delay {delay} -format full_clock_expanded -fields input_pin -digits 6 -no_line_splits"


def libs(corner):
    return [
        f"lib/sg13cmos5l_stdcell_{corner}.lib",
        "lib/RM_IHPSG13_1P_512x16_c2_bm_bist_" + corner.replace("m40C", "m55C") + ".lib",
    ]


def run(corner, reg, args):
    cmd = ["read_liberty {" + str(args.audit / f) + "}" for f in libs(corner)]
    cmd += [
        "read_verilog {" + str(args.audit / NL) + "}",
        "link_design " + TOP,
        "read_sdc {" + str(args.audit / SDC) + "}",
        "read_spef {" + str(args.audit / SPEF) + "}",
        "report_worst_slack -max -digits 6",
        "report_worst_slack -min -digits 6",
    ]
    tcl = args.logs / (corner + ".tcl")
    log = args.logs / (corner + ".log")
    script = "\n".join(cmd + list(checks(reg)) + ["exit", ""])
    if args.reuse:
        assert tcl.read_text() == script
    else:
        tcl.write_text(script)
        with log.open("w") as fp:
            subprocess.run(
                [args.sta, "-no_init", "-exit", tcl],
                stdout=fp,
                stderr=subprocess.STDOUT,
                cwd=args.logs,
                check=True,
            )
    print("Reports ready", corner, flush=True)
    return log


def r(x):
    return round(x, 6)


def num(txt, pattern):
    m = re.search(pattern, txt)
    assert m, (pattern, txt[:200])
    return float(m[1])


def rows(block):
    return [
        (pin.replace("/", "."), edge, float(t))
        for t, edge, pin in re.findall(r"^\s*[-.\d]+\s+([-.\d]+) ([\^v]) (\S+) \(", block, re.M)
    ]


def timing(log, reg, sdf=None):
    raw = log.read_text()
    assert not re.search(r"^(?:Error|Fatal|Warning)[: ]|VIOLATED|No paths found", raw, re.M), log
    header, *parts = raw.split("BEGIN ")
    paths = {}
    for part in parts:
        key, body = part.split("\n", 1)
        assert key not in paths
        paths[key] = body
    result = {
        "global_slack": {k: num(header, r"worst slack " + k + r"\s+([-\d.]+)") for k in KINDS}
    }
    result.update({g: [[[{} for _ in PADS] for _ in LOG] for _ in ENG] for g in PORTS})
    result["sync"] = [[{} for _ in LOG] for _ in ENG]
    result["commit"] = [[[{} for _ in LOG] for _ in LOG] for _ in ENG]
    for key, a, b in requests(reg):
        obj = result
        for index in key:
            obj = obj[index]

        def get(mode, k, edge):
            label = " ".join(map(str, (mode, *key, k, edge)))
            body = paths.pop(label)
            assert (
                f"Startpoint: {a} (" in body
                and f"Endpoint: {b} (" in body
                and f"Path Type: {k}" in body
            ), label
            return body

        def slack(body):
            val = num(body, r"([-\d.]+)\s+slack \(MET\)")
            assert val > 0, (key, val)
            return val

        if key[0] not in PORTS:
            obj.update({k: slack(get("audit", k, "both")) for k in KINDS})
            continue
        for edge in POL:
            reports = {k: get("audit", k, edge) for k in KINDS}
            ee = {k: slack(reports[k]) for k in KINDS}
            path = rows(get("nom", "max", edge))
            if key[0] == "inputs":
                split = next(i for i, w in enumerate(path) if w[0] == "clk")
                data, clk = path[:split], path[split:]
                assert data[0][:2] == (a, MARK[edge]) and data[-1][:2] == (b + ".D", MARK[edge])
                assert clk[0][1] == "^" and clk[-1][:2] == (b + ".CLK", "^")
                tc = clk[-1][2] - clk[0][2]
                td = data[-1][2] - data[0][2]
                ee.update(
                    setup_ns=r(ee["max"] - 10),
                    hold_ns=r(10 - ee["min"]),
                    clock_ns=r(tc),
                    data_ns=r(td),
                    boundary_ns=r(tc - td),
                )
                assert ee["setup_ns"] < ee["hold_ns"]
                if sdf:
                    ee.update(sdf.input(data, clk))
            else:
                assert path[0][:2] == ("clk", "^") and path[-1][:2] == (b, MARK[edge])
                assert (a + ".Q", MARK[edge]) in [w[:2] for w in path]
                ee.update(
                    delay_ns=r(path[-1][2] - path[0][2]),
                    early_ns=num(reports["min"], r"([-\d.]+)\s+data arrival time"),
                    late_ns=num(reports["max"], r"([-\d.]+)\s+data arrival time"),
                )
                assert abs(ee["late_ns"] + ee["max"] - 9.75) < 1e-5
                if sdf:
                    ee.update(sdf.output(path))
            obj[edge] = ee
        obj.update({k: min(obj[e][k] for e in POL) for k in KINDS})
    assert not paths
    for k in KINDS:
        assert result["global_slack"][k] > 0
    return result


class SDF:
    """Read selected edges in OpenSTA's single-corner SDF, evaluated with -Tmax."""

    def __init__(self, filename):
        self.table = {}
        self.conditional = {}
        src = filename.read_text()
        assert "(TIMESCALE 1ns)" in src and '(DESIGN "' + TOP + '")' in src

        def ps(val):
            n = val.split(":")[-1]
            return int(n.replace(".", "")) if re.fullmatch(r"\d+\.\d{3}", n) else None

        # Standard-cell arcs use simple pin names. A COND arc occupies an
        # extra-indented IOPATH line. Keep it separate from the default arc.
        pat = re.compile(
            r"^([ ]*)\((INTERCONNECT|IOPATH) (\S+) (\S+) \(([^()]*)\) \(([^()]*)\)", re.M
        )
        for blk in src.split("  (INSTANCE")[1:]:
            inst = blk.split(")", 1)[0].strip()
            for indent, kind, a, b, x, y in pat.findall(blk):
                if kind == "IOPATH":
                    a, b = inst + "." + a, inst + "." + b
                key = (a, b)
                values = (ps(x), ps(y))
                if len(indent) == 4:
                    assert key not in self.table, (key, values)
                    self.table[key] = values
                else:
                    self.conditional.setdefault(key, []).append(values)

    def trace(self, path, quantum=1):
        default = wire = lo = hi = 0
        for (a, prev, _), (b, edge, _) in zip(path, path[1:]):
            key = a, b
            i = 0 if edge == "^" else 1
            arc = self.table[key][i]
            choices = [arc] + [xy[i] for xy in self.conditional.get(key, ())]
            assert arc is not None, (key, choices)
            # The cells declare 1 ns / 10 ps. Quantize each arc *before*
            # summing in the precision sensitivity calculation.
            choices = [((v + quantum // 2) // quantum) * quantum for v in choices]
            arc = choices[0]
            if a.split(".")[0] != b.split(".")[0]:
                assert prev == edge
                wire += arc
            default += arc
            lo += min(choices)
            hi += max(choices)
        return default, wire, lo, hi

    def input(self, data, clk):
        d, dw, dlo, dhi = self.trace(data)
        c, cw, clo, chi = self.trace(clk)
        D, Dw, _, _ = self.trace(data, 10)
        C, Cw, _, _ = self.trace(clk, 10)
        return dict(
            sdfmix_boundary_ps=(C - Cw + cw) - (D - Dw + dw),
            sdf10_boundary_ps=C - D,
            sdf10_cell_only_boundary_ps=(C - Cw) - (D - Dw),
            sdf_data_ps=d,
            sdf_clock_ps=c,
            sdf_boundary_ps=c - d,
            sdf_boundary_range_ps=[clo - dhi, chi - dlo],
            sdf_cell_only_boundary_ps=(c - cw) - (d - dw),
        )

    def output(self, path):
        t, w, lo, hi = self.trace(path)
        T, W, _, _ = self.trace(path, 10)
        return dict(
            sdfmix_delay_ps=T - W + w,
            sdf10_delay_ps=T,
            sdf10_cell_only_delay_ps=T - W,
            sdf_delay_ps=t,
            sdf_delay_range_ps=[lo, hi],
            sdf_cell_only_delay_ps=t - w,
        )


def report(args, reg, logs):
    hashes = {
        f: digest(args.audit / f) for f in [NL, SPEF, SDC] + [x for c in CORNERS for x in libs(c)]
    }
    out = dict(
        schema=1,
        time_unit="ns unless suffixed _ps",
        period_ns=20,
        input_delay_ns=10,
        output_delay_ns=10,
        uncertainty_ns=0.25,
        derate_early=0.95,
        derate_late=1.05,
        sta=logs[0].read_text().split(" Copyright")[0],
        sha256=hashes,
        registers=reg,
        corners={},
    )
    for corner, log in zip(CORNERS, logs):
        name = "nom_" + corner + ".sdf"
        hashes[name] = digest(args.models / name)
        sdf = SDF(args.models / name)
        c = timing(log, reg, sdf)
        out["corners"][corner] = c
        print(corner, c["global_slack"])
        for field in PORTS + ("sync", "commit"):
            paths = [
                item
                for eng in c[field]
                for group in eng
                for item in (group if isinstance(group, list) else [group])
            ]
            print(" ", field, len(paths), {k: min(o[k] for o in paths) for k in KINDS})
    tmp = args.output.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, indent=1) + "\n")
    tmp.replace(args.output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sta", type=Path, required=True)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--logs", type=Path, required=True)
    parser.add_argument(
        "--reuse", action="store_true", help="reparse existing local logs from the same inputs"
    )
    parser.add_argument("--reports-only", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not __debug__:
        parser.error("Validation uses assertions. Run without Python optimization flags.")
    args.logs.mkdir(exist_ok=True)
    for key in ("sta", "audit", "models", "logs"):
        setattr(args, key, getattr(args, key).resolve())
    sdc = (args.audit / SDC).read_text().splitlines()
    for directive in (
        "create_clock -name clk -period 20.0000 [get_ports {clk}]",
        "set_clock_uncertainty 0.2500 clk",
        "set_timing_derate -early 0.9500",
        "set_timing_derate -late 1.0500",
    ):
        assert directive in sdc, directive
    for p in PADS:
        for io, direction in [("in", "input"), ("out", "output"), ("oe", "output")]:
            pin = "uio_" + io + "[" + str(p) + "]"
            directive = (
                "set_"
                + direction
                + "_delay 10.0000 -clock [get_clocks {clk}] -add_delay [get_ports {"
                + pin
                + "}]"
            )
            assert directive in sdc, directive
    reg = regs((args.audit / NL).read_text())
    with ThreadPoolExecutor(3) as pool:
        logs = list(pool.map(lambda c: run(c, reg, args), CORNERS))
    if args.reports_only:
        return
    report(args, reg, logs)


if __name__ == "__main__":
    main()
