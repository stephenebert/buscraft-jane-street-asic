# SPDX-License-Identifier: Apache-2.0
"""Reconstruct the schedules, check the seals and regrade the original pin events."""

from collections import Counter
import csv
import io
from pathlib import Path
from tempfile import TemporaryDirectory

from deadline import ROOT, case, response, views, words_at
import decode
from fresh.targets import firmware
import prospect
from records import Receipts, load, CONTROLS
import spi_review


def rebuild(db):
    with TemporaryDirectory() as tmp:
        firmware.build(tmp)
        for p in Path(tmp).iterdir():
            assert p.read_bytes() == (ROOT / "fresh/targets" / p.name).read_bytes(), p.name
    for name, text in prospect.render():
        assert text.encode() == db.files["predictions/" + name], name


def stable(edges):
    # Only for the RTL vs functional control. Collapse simultaneous delta updates.
    traces = [{} for _ in range(4)]
    for line in edges.decode().splitlines():
        i, t, oe, data = line.split()
        state = None if int(oe, 16) == 0 else (int(data, 16) >> 3) & 1
        trace = traces[int(i)]
        if not trace or state != next(reversed(trace.values())):
            trace[int(t)] = state
    return traces


def score(view, spec, observed):
    kind, engine, checks, measured = observed
    assert (kind, engine) == (spec["kind"], spec["engine"])
    assert [list(c) for c in checks] == spec["checks"] and len(measured) == len(spec["bits"]) == 84
    r = spec["screen"]
    rows = []
    for b, x in zip(spec["bits"], measured):
        assert all(b[k] == v for k, v in x.items() if k != "delay")
        lag = x["delay"]
        rows.append(
            dict(
                view=view,
                kind=kind,
                engine=engine,
                **b,
                delay=lag,
                error=lag - b["prediction"],
                late=lag > spec["stress"],
                pred_late=b["prediction"] > spec["stress"],
                exceeds=lag > r["bound_ps"],
            )
        )
    peak = max(row["delay"] for row in rows)
    cut = r["boundary_ps"]
    before = []
    after = []
    for row in rows:
        p = row["phase"]
        slipped = (
            row["delay"]
            + p
            - (2 + r["extra"]) * 20000
            - r["return_ps"]
            - r["output_ps"][row["direction"]]
        ) > 40000
        (after if slipped else before).append(p)
    bracket = [max(before, default=None), min(after, default=None)]
    return dict(
        kind=kind,
        engine=engine,
        checks=len(checks),
        transitions=len(rows),
        bound=r["bound_ps"],
        forecast=spec["grid_peak"],
        peak=peak,
        gap=r["bound_ps"] - peak,
        max_abs_error=max(abs(row["error"]) for row in rows),
        cut=cut,
        bracket=bracket,
        screen_misses=sum(row["exceeds"] for row in rows),
        deadline_misses=sum(row["delay"] > r["deadline_ps"] for row in rows),
        forecast_stress=spec["late"],
        stress_misses=sum(row["late"] for row in rows),
        unexpected_late=sum(row["late"] and not row["pred_late"] for row in rows),
        unexpected_early=sum(not row["late"] and row["pred_late"] for row in rows),
    ), rows


def grade(db):
    results = {}
    control = {}
    csvrows = []
    inside = misses = 0
    for view in db.get("freeze.json")["jobs"]:
        grid = "slow" if view in CONTROLS else view
        specs = db.get(f"predictions/{grid}.json")
        (edges,) = db.job(view)
        observations = decode.extract(db.files[f"predictions/{grid}.txt"], edges)
        assert len(observations) == len(specs) == 4
        if view in CONTROLS:
            control[view] = stable(edges)
        scores = []
        for spec, observed in zip(specs, observations):
            out, rows = score(view, spec, observed)
            if view in CONTROLS:
                out = {
                    k: out[k]
                    for k in ("kind", "engine", "checks", "transitions", "peak", "stress_misses")
                }
            else:
                csvrows += rows
                kind, e, _, measured = observed
                n, m = decode.check_phase_table(views()[view], kind, e, measured, spec)
                inside += n
                misses += m
            scores.append(out)
        results[view] = scores
    assert control["rtl"] == control["gates"]
    measured = [s for v in ("slow", "typ", "fast") for s in results[v]]
    tests = dict(
        screen=all(x["gap"] >= 0 for x in measured),
        useful=all(0 <= x["gap"] <= 2000 for x in measured),
        ordered=all(
            results[v][i]["peak"] < results[v][i + 1]["peak"]
            for v in ("slow", "typ", "fast")
            for i in (0, 2)
        ),
        cut=all(
            None not in x["bracket"] and x["bracket"][0] < x["cut"] < x["bracket"][1]
            for x in measured
        ),
        perfect_model=all(x["max_abs_error"] == 0 for x in measured),
        stress=all(x["unexpected_late"] == x["unexpected_early"] == 0 for x in measured),
    )
    assert dict(results=results, tests=tests) == load(ROOT / "scores.json")
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(csvrows[0]), lineterminator="\n")
    w.writeheader()
    w.writerows(csvrows)
    assert buf.getvalue().encode() == (ROOT / "transitions.csv").read_bytes()
    assert (inside, misses) == (292, 13)
    assert Counter(r["error"] for r in csvrows) == {0: 672, -10: 334, -20010: 2}
    print("JTAG and Microwire, RTL and functional gate controls agree.")
    print("View    test        engine   bound/ns    peak/ns   stress misses   largest error/ps")
    for view in views():
        for r in results[view]:
            print(
                f"{view:7} {r['kind']:10}  E{r['engine']}       {r['bound'] / 1000:8.3f}   {r['peak'] / 1000:8.3f}        "
                f"{r['stress_misses']}/{r['transitions']}              {r['max_abs_error']:5}"
            )
    print("Original success criteria " + ", ".join(f"{k}={v}" for k, v in tests.items()))
    print(
        f"{len(csvrows)} stress classifications, {sum(r['late'] != r['pred_late'] for r in csvrows)} wrong. "
        f"{sum(r['late'] for r in csvrows)} late, all inside the setup/hold window."
    )
    print(
        "Delay errors in ps (observed minus predicted)", dict(Counter(r["error"] for r in csvrows))
    )
    return csvrows


def classify(view, kind, engine, p):
    a = views()[view]["inputs"][engine][0][2]["fall" if kind == "jtag" else "rise"]
    signed = (p + 10000) % 20000 - 10000
    if signed <= 1000 * a["setup_ns"]:
        return "before"
    if signed >= 1000 * a["hold_ns"]:
        return "after"
    return "uncertain"


def pairs(db):
    for view in ("slow", "typ", "fast"):
        specs = db.get(f"predictions/{view}.json")
        for i in (0, 2):
            a, b = specs[i : i + 2]
            kind = a["kind"]
            assert b["kind"] == kind and (a["engine"], b["engine"]) == (0, 3)
            for x, y in zip(a["bits"], b["bits"]):
                assert all(x[k] == y[k] for k in x if k != "prediction")
                p = x["phase"]
                yield dict(
                    view=view,
                    kind=kind,
                    phase=p,
                    direction=x["direction"],
                    E0=classify(view, kind, 0, p),
                    E3=classify(view, kind, 3, p),
                    a=x["prediction"],
                    b=y["prediction"],
                    stress=a["stress"],
                )


def aperture(db, rows):
    plan = db.get("sensitivity/plan.json")
    assert plan["rows"] == list(pairs(db))
    assert all(db.get(f"runs/{view}/result.json")["utc"] < plan["utc"] for view in CONTROLS)
    assert all(
        db.get(f"runs/{view}/job.json")["utc"]
        < plan["utc"]
        < db.get(f"runs/{view}/result.json")["utc"]
        for view in views()
    )
    observed = {
        (r["view"], r["kind"], r["phase"], r["direction"], r["engine"]): r["delay"] for r in rows
    }
    assert len(observed) == len(rows) == 2 * len(plan["rows"]) == 1008
    outside = opposite = 0
    for x in plan["rows"]:
        if "uncertain" in (x["E0"], x["E3"]):
            continue
        outside += 1
        key = x["view"], x["kind"], x["phase"], x["direction"]
        a, b = [observed[key + (e,)] for e in (0, 3)]
        assert (b - a > 10000) == (x["E0"] != x["E3"]) and a - b < 10000
        if x["E0"] != x["E3"]:
            assert (x["view"], x["phase"], a, b) == ("slow", 18500, x["a"], x["b"])
            opposite += 1
            print(
                f"  {x['kind']:10} {x['direction']} at 18.5 ns, E0 {a / 1000:.3f} ns, E3 {b / 1000:.3f} ns"
            )
    assert (outside, opposite) == (220, 4)
    print(f"{outside}/504 phase pairs outside both windows, {opposite} on opposite sides.")


def packed():
    single = response(words_at(ROOT / "cases/single.hex"), 3, 3)
    dual = case("packed")
    assert single["extra"] == 0 and dual["extra"] == 2 and dual["visited"] == [3, 9, 10]
    lines = iter((ROOT.parent / "four-readers/three.txt").read_text().splitlines())
    for strategy in ("ignore_b", "packed"):
        assert next(lines) == strategy
        for mask in range(16):
            assert next(lines) == f"mask {mask:x}"
            early = mask & (13 if strategy == "ignore_b" else 12)
            late = mask if strategy == "packed" else early
            if early:
                assert next(lines) == f"79000 D {early:x}"
            assert next(lines) == f"100000 sample {early:x}"
            if late != early:
                assert next(lines) == f"{79000 + 20000 * dual['extra']} D {late:x}"
            assert next(lines) == f"120000 sample {late:x}"
    assert next(lines, None) is None
    print("Packed branch adds two clocks. All 32 archived RTL cases accounted for.")


def main():
    db = Receipts()
    rebuild(db)
    rows = grade(db)
    aperture(db, rows)
    packed()
    spi_review.verify(db)
    print("Regrade agrees with the archived results, including the misses.")


if __name__ == "__main__":
    main()
