# SPDX-License-Identifier: Apache-2.0
"""Time a qualified Buscraft data transition on a fixed 50 MHz routed build."""

import argparse
from decimal import Decimal, ROUND_CEILING
import json
from pathlib import Path
import sys
from functools import lru_cache

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[1]
READERS = ROOT.parent / "reader-assignment/protocol"
sys.path.insert(0, str(REPO))
from experiments.build7.certificates.analyze import interval, require  # noqa: E402

T = 20000
KINDS = ("jtag", "microwire", "hx711", "packed")
POL = ("rise", "fall")


def words_at(path):
    return [int(x, 16) for x in Path(path).read_text().split()]


def response(words, entry, end, branch=None):
    """Decode a waiting or known aligned branch instruction and its actual data write."""
    require(0 <= entry < len(words) and 0 <= end < len(words), "entry/end PC required")
    start, stop = words[entry], words[end]
    edge = start & 0xFFE0 == 0x8100
    wait = start >> 12 == 8
    if wait:
        src, level = start & 3, (start >> 2) & 1
    else:
        require(
            start >> 12 == 12 and branch and branch.get(entry) is True,
            "need a qualifying wait or a known aligned taken JUMP_PIN",
        )
        src, level = (start >> 6) & 3, (start >> 8) & 1
    (a, b), states = interval(words, entry, end, predicates=branch, matched=wait, armed=edge)
    require(
        not any(words[s.pc] >> 12 in (1, 5, 11, 15) for s in states if s.pc != end),
        "intervening pin or OE write",
    )
    if edge:
        require(entry == end, "EDGE_SHIFT writes at entry")
        dst = (start >> 3) & 3
    elif stop >> 12 == 5:
        require(not (stop & 4), "enable shift is outside this data-only check")
        dst = stop & 3
    else:
        require(
            stop >> 12 == 1 and (stop & 15) in (1, 2, 4, 8),
            "require SHIFT or single-bit OUT from low",
        )
        dst = (stop & 15).bit_length() - 1
    require(src != dst, "input and output must be distinct")
    return dict(
        logical_in=src,
        logical_out=dst,
        clock=POL[1 - level],
        data=["rise"] if stop >> 12 == 1 else list(POL),
        min_clocks=a,
        extra=b,
        entry=entry,
        end=end,
        visited=sorted(set(s.pc for s in states)),
    )


def case(kind):
    if kind in ("jtag", "microwire"):
        base = ROOT / "fresh/targets"
        r = json.loads((base / "images.json").read_text())[kind]
        w = words_at(base / (kind + ".hex"))
        require(len(w) == r["words"], "wrong firmware")
        return response(w, r["qualifier_pc"], r["data_pc"])
    if kind == "hx711":
        rows = []
        for e in range(4):
            w = words_at(READERS / f"e{e}.hex")
            ix = [i for i, v in enumerate(w) if v == 0x810C]
            require((len(w), len(ix)) == (401, 25), "readout image changed")
            rows.extend(response(w, i, i) for i in ix)
        require(
            all(
                all(
                    r[k] == rows[0][k]
                    for k in ("extra", "clock", "logical_in", "logical_out", "data")
                )
                for r in rows
            ),
            "inconsistent shifts",
        )
        return rows[0]
    require(kind == "packed", "case")
    return response(words_at(ROOT / "cases/packed.hex"), 3, 10, {3: True, 9: False})


@lru_cache(None)
def views():
    return {
        n.split("_")[0]: v
        for n, v in json.loads((ROOT / "routes/routes.json").read_text())["corners"].items()
    }


def ps(ns):
    return int((Decimal(str(ns)) * 1000).to_integral_value(rounding=ROUND_CEILING))


def route(step, e, clk, out, corner, deadline, back=10000):
    require(
        0 <= e < 4 and clk in range(8) and out in range(8) and clk != out, "invalid engine or pins"
    )
    require(deadline >= 0 and back >= 0, "negative time")
    i, j = step["logical_in"], step["logical_out"]
    v = views()[corner]
    p, q = v["inputs"][e][i][clk], v["outputs"][e][j][out]
    for check in [v["global_slack"], p, q, v["sync"][e][i], v["commit"][e][i][j]]:
        require(min(check["min"], check["max"]) >= 0, "timing checks did not close")
    # Deliberately keep both input and output polarities for the static screen.
    cost = step["extra"] * T
    bound = 90000 + cost + back + ps(-Decimal(str(p["max"])) - Decimal(str(q["max"])))
    edge = p[step["clock"]]
    cut = edge["sdfmix_boundary_ps"]
    delays = {pol: q[pol]["sdfmix_delay_ps"] for pol in step["data"]}
    peak = 70000 + cost + back + max(delays.values()) - cut
    return dict(
        engine=e,
        input=clk,
        output=out,
        corner=corner,
        extra=step["extra"],
        return_ps=back,
        deadline_ps=deadline,
        bound_ps=bound,
        slack_ps=deadline - bound,
        screen="meets" if bound <= deadline else "uncertified",
        model_peak_ps=peak,
        model_slack_ps=deadline - peak,
        model_late=peak > deadline,
        boundary_ps=cut % T,
        signed_cut_ps=cut,
        output_ps=delays,
        aperture_ps=[ps(edge["setup_ns"]), ps(edge["hold_ns"])],
    )


def sample(r, phase, direction):
    """Phase from the previous falling reference edge. Exact ties choose the later capture."""
    require(0 <= phase < T and direction in r["output_ps"], "unsupported phase or direction")
    d = phase - r["signed_cut_ps"]
    capture = 10000 + (d // T + 1) * T
    return capture - phase + (2 + r["extra"]) * T + r["output_ps"][direction] + r["return_ps"]


def ranked(step, clk, out, deadline, back=10000):
    rows = [[route(step, e, clk, out, c, deadline, back) for c in views()] for e in range(4)]
    return sorted(rows, key=lambda g: (max(r["bound_ps"] for r in g), g[0]["engine"]))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("program", help="jtag, microwire, hx711, packed, spi, or path to word hex")
    ap.add_argument("--entry", type=int)
    ap.add_argument("--end", type=int)
    ap.add_argument("--pins", nargs=2, type=int, metavar=("UIO_IN", "UIO_OUT"))
    ap.add_argument("--deadline-ns", type=Decimal)
    ap.add_argument("--return-ns", type=Decimal, default=Decimal(10))
    ap.add_argument("--phase-ps", type=int)
    ap.add_argument("--engine", type=int, choices=range(4))
    ap.add_argument("--corner", choices=tuple(views()))
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.program == "spi":
        import subprocess

        require(len(sys.argv) == 2, "SPI uses its own fixed historical timing grid")
        raise SystemExit(subprocess.call([sys.executable, "-B", str(ROOT / "spi_review.py")]))
    if a.program in KINDS:
        require(a.entry is None and a.end is None, "provide PCs only for custom images")
        step = case(a.program)
    else:
        require(a.entry is not None and a.end is not None, "provide --entry and --end")
        step = response(words_at(a.program), a.entry, a.end)
    clk, out = a.pins or ([0, 1] if a.program == "packed" else [2, 3])
    budget = (
        a.deadline_ns
        if a.deadline_ns is not None
        else Decimal(110 if a.program == "microwire" else 90 if a.program == "jtag" else 100)
    )
    require(budget.is_finite() and a.return_ns.is_finite(), "use finite times")
    require(budget * 1000 == ps(budget) and a.return_ns * 1000 == ps(a.return_ns), "use integer ps")
    table = ranked(step, clk, out, ps(budget), ps(a.return_ns))
    rows = [
        r
        for group in table
        for r in group
        if (a.engine is None or a.engine == r["engine"])
        and (not a.corner or r["corner"] == a.corner)
    ]
    for r in rows:
        if a.phase_ps is not None:
            r["at_phase_ps"] = {pol: sample(r, a.phase_ps, pol) for pol in r["output_ps"]}
            edge = views()[r["corner"]]["inputs"][r["engine"]][step["logical_in"]][clk][
                step["clock"]
            ]
            signed = (a.phase_ps + 10000) % T - 10000
            r["in_aperture"] = 1000 * edge["setup_ns"] < signed < 1000 * edge["hold_ns"]
    if a.json:
        print(json.dumps(dict(step=step, rows=rows), indent=2))
        return
    print(
        f"PC {step['entry']} → {step['end']}, {step['clock']} on UIO{clk} → data on UIO{out}, "
        f"{step['min_clocks']}..{step['extra']} extra clocks"
    )
    print(
        f"50 MHz, 10 ns in, {a.return_ns} ns back, deadline {budget} ns. "
        "Ranked by worst bound across the three views."
    )
    print("Engine  view   bound/ns   margin/ns    screen        model peak/ns   jump/ns")
    for r in rows:
        print(
            f"E{r['engine']}      {r['corner']:5}  {r['bound_ps'] / 1000:8.3f}   "
            f"{r['slack_ps'] / 1000:+8.3f}    {r['screen']:11}    "
            f"{r['model_peak_ps'] / 1000:8.3f}    {r['boundary_ps'] / 1000:8.3f}"
        )
        if a.phase_ps is not None:
            times = ", ".join(
                f"{pol} {value / 1000:.3f} ns" for pol, value in r["at_phase_ps"].items()
            )
            flag = "inside" if r["in_aperture"] else "outside"
            print(
                f"        At phase {a.phase_ps / 1000:.3f} ns, {times} ({flag} setup/hold window)."
            )
    print("Assumes a qualified input, prepared data, stable output enable and clean capture.")
    print("Model peaks can differ from grid maxima. No pad or metastability guarantee.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as ex:
        raise SystemExit(str(ex))
