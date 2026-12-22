#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Verify the pre-draw choices, reconstruct the host and score all sixteen pin records."""

import argparse
import csv
from hashlib import sha256
import itertools
import json
from pathlib import Path
import random
import re
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import scorer as s
from draw import MAPPINGS, generate
from protocol.firmware import firmware

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
ROUTES = HERE.parent / "pin-deadlines/routes/routes.json"
CAPTURES = HERE / "captures.zip"
LOCKS = {
    "lock.json": "23bbe923cc426beba92319e8a62823db40dea44590f416dc2240388791ae222c",
    "seed.json": "b8a2831cb07c5b236ef186cce4c1110741e3b8b850c809e3518766d2f630d985",
    "units.json": "6df86f4a1fa032919e8c8502863fa3518ae9c2b105e65c106a7e6b81e33a33b2",
}
ARCHIVE = "db505406a3cc54e9f2f6a313fa33552cd90aaa40064961ebcf63909d6498950a"
HOST = "cd3a808a16ede3ab8b93c2b0b8f489ff79a59934a8bcc7818b5ca829a1bb86aa"
SLOW = "nom_slow_1p08V_125C.sdf"


def sha(data):
    return sha256(data).hexdigest()


def load(path):
    return json.loads(path.read_bytes())


def require(ok, problem):
    if not ok:
        raise ValueError(problem)


def records():
    for name, digest in LOCKS.items():
        require(sha((HERE / "records" / name).read_bytes()) == digest, name)
    lock, stamp, control = (load(HERE / "records" / name) for name in LOCKS)
    require(lock["utc"] < stamp["utc"] < control["utc"], "receipt order")
    require(stamp["lock_sha256"] == control["previous"] == LOCKS["lock.json"], "draw")
    require(control["prior_seed"] == LOCKS["seed.json"], "paired control")
    require(lock["jobs"] == [[v, m] for v in ("slow", "rtl", "gates") for m in MAPPINGS], "jobs")
    require(control["jobs"] == lock["jobs"][:4], "repeat jobs")
    require(sha(CAPTURES.read_bytes()) == ARCHIVE, "recording archive")
    require(sha(ROUTES.read_bytes()) == control["files"]["routes.json"], "timing table")
    require(sha((HERE / "scorer.py").read_bytes()) == lock["files"]["verify.py"], "pin scorer")
    for key in ("PLAN.md", "inputs.json"):
        require(sha((HERE / "records" / key).read_bytes()) == control["files"][key], key)
    for key in (
        "RULES.md",
        "rank.json",
        "layout.json",
        "draw.py",
        "census.py",
        "readers.sv",
        "e0.hex",
        "e1.hex",
        "e2.hex",
        "e3.hex",
    ):
        name = "protocol/" + key
        require(sha((HERE / name).read_bytes()) == lock["files"][name], name)
    name = "independent/decode.py"
    require(sha((HERE / name).read_bytes()) == lock["files"][name], name)
    require(lock["files"]["models/timed.vvp"] == control["files"]["models/timed.vvp"], "binary")
    timing = REPO / "results/build7/census/delay-inputs.json"
    require(sha(timing.read_bytes()) == lock["files"]["reference/delay-inputs.json"], "layout kit")
    for name, info in load(HERE / "records/inputs.json").items():
        view = load(timing)["views"][name[:-4]]
        require(view["adapted"] == lock["files"]["models/" + name] == info["standard"], name)
        require(control["files"]["models/" + name] == info["runtime_only"], name)
        require(view["arcs"]["INTERCONNECT"] == info["changed"] == 62854, name)
    return lock, stamp, control


def sealed_members(z, lock, control):
    """Check the original build and measurement inputs carried in the archive."""
    for name in z.namelist():
        if name.startswith("sealed/wirecheck/"):
            expected = control["files"][name[len("sealed/wirecheck/") :]]
        elif name.startswith("sealed/"):
            expected = lock["files"][name[len("sealed/") :]]
        else:
            continue
        require(sha(z.read(name)) == expected, name)
    src = (HERE / "protocol/firmware.py").read_bytes()
    original = z.read("sealed/protocol/firmware.py")
    require(
        src
        == original.replace(b".parents[2]/'buscraft-jane-street-asic'", b".parents[3]").rstrip() + b"\n",
        "firmware source changed beyond checkout location or final newline",
    )


def rank(z, control):
    """Rebuild the four latency classes from the paths, before looking at traces."""
    routes = load(ROUTES)["corners"]
    views = load(HERE / "protocol/layout.json")["timings"]
    require(len(routes) == 3 and routes.keys() == views.keys(), "STA corners")
    for corner, table in views.items():
        source = z.read(f"sealed/reference/{corner}.log").decode().split("BEGIN ")
        segments = dict(block.split("\n", 1) for block in source[1:])
        paths, full = table["paths"], routes[corner]
        require(len(paths) == 40 and len(segments) == 80, corner)
        for key, slacks in paths.items():
            for kind in ("max", "min"):
                block = segments[key + " " + kind]
                value = float(re.search(r"([-\d.]+)\s+slack \(MET\)", block)[1])
                require(value == slacks[kind] and value > 0, (corner, key, kind))
        for lane, engine in itertools.product(range(4), repeat=2):
            inp = paths[f"{engine}-{lane}-in"]["max"]
            out = paths[f"{engine}-{lane}-out"]["max"]
            require(
                inp == full["inputs"][engine][0][2 * lane]["max"]
                and out == full["outputs"][engine][1][2 * lane + 1]["max"],
                "pin binding",
            )
            require(table["bounds"][lane][engine] == round(100 - inp - out, 6), "slack budget")
    choices = []
    for perm in itertools.permutations(range(4)):
        worst = max(view["bounds"][lane][e] for view in views.values() for lane, e in enumerate(perm))
        choices.append([worst, sum(i != e for i, e in enumerate(perm)), "".join(map(str, perm))])
    choices.sort()
    require(choices == load(HERE / "protocol/rank.json"), "all 24 assignments")
    winners = {}
    for bound, _, m in choices:
        winners.setdefault(bound, m)
    require(tuple(winners.values()) == MAPPINGS, "representatives")
    for m in MAPPINGS:
        for view in views.values():
            bounds = [view["bounds"][lane][int(e)] for lane, e in enumerate(m)]
            require(max(bounds) == bounds[1], "limiting reader")
    slow = routes["slow_1p08V_125C"]
    for m in MAPPINGS:
        engine = int(m[1])
        for k, prefix in [("original", "sdf10_cell_only"), ("units_control", "sdfmix")]:
            boundary = slow["inputs"][engine][0][2]["rise"][prefix + "_boundary_ps"]
            output = slow["outputs"][engine][1][3]
            delays = {d: output[d][prefix + "_delay_ps"] for d in ("rise", "fall")}
            require(
                control["forecast"][m][k] == dict(boundary_ps=boundary % 20000, output_ps=delays),
                "pre-run arc sums",
            )
    return dict(zip(winners.values(), winners.keys()))


def stimulus(stamp):
    """Regenerate the registered sequence without drawing a new seed."""
    seed = bytes.fromhex(stamp["seed"])
    raw = generate(seed)["paired"]
    require(sha(raw) == HOST, "host generator")
    rng = random.Random(int.from_bytes(sha256(seed + b"samples").digest(), "big"))
    words = [[rng.getrandbits(24) for _ in range(32)] + [0xAAAAAA] * 32 for _ in range(4)]
    images = {}
    for e in range(4):
        code = firmware(e * 128)
        name = f"e{e}.hex"
        images[name] = "".join(f"{word:04x}\n" for word in code).encode()
        require(len(code) == 401 and images[name] == (HERE / "protocol" / name).read_bytes(), name)
    return {"input.txt": raw, **images}, s.parse(raw, words)


def unpack(z, mode, trial, files, temp, after):
    """Give the unchanged scorer the original directory layout in temporary storage."""
    path = temp / mode / trial
    path.mkdir(parents=True)
    for name, data in files.items():
        (path / name).write_bytes(data)
    prefix = f"{mode}/{trial}/"
    for name in ("job.json", "result.json", "paths.json", "run.log", "edges.txt", "probe.txt"):
        if name != "probe.txt" or trial.startswith("slow-"):
            (path / name).write_bytes(z.read(prefix + name))
    job = load(path / "job.json")
    require(job["utc_start"] > after, "job started before its plan")
    directory = "wirecheck/models" if mode == "wire" else "models"
    if trial.startswith("slow-"):
        require(job["args"][-1] == f"+SDF={directory}/{SLOW}", "wrong SDF path")
    paths = load(path / "paths.json")
    for name in ("job.json", "run.log"):
        require(sha((path / name).read_bytes()) == paths[name]["relative"], name)
    result = load(path / "result.json")
    require(result["log"] == paths["run.log"]["original"], "original log digest")
    # Only the relative log digest changes, in this temporary copy of the receipt.
    result["log"] = paths["run.log"]["relative"]
    (path / "result.json").write_text(json.dumps(result))
    return path


def predict(rows, forecast):
    """Separate an input capture slip from drift on the output path."""
    before, after, errors = [], [], []
    ties = 0
    for r in rows:
        if r["lane"] != "B":
            continue
        phase = r["phase_ps"]
        # The first register Q clusters near 32 or 52 ns from cycle zero.
        # Pin grading never uses this probe. It disambiguates exact phase ties here.
        slipped = phase + r["meta_ps"] > 40000
        (after if slipped else before).append(phase)
        cut = forecast["boundary_ps"]
        ties += phase == cut
        later = slipped if phase == cut else phase > cut
        delay = forecast["output_ps"][r["direction"]]
        expected = 70000 + 20000 * later + delay + 22000 - phase
        error = r["at22_ps"] - expected
        residual = -10 if r["engine"] == 1 and r["direction"] == "fall" else 0
        require(error == residual, ("B arc residual", r["mapping"], phase, error))
        errors.append(error)
    require(len(errors) == 768 and max(before) < min(after), "B capture sequence")
    return dict(
        cut_ps=cut,
        bracket_ps=[max(before), min(after)],
        ties=ties,
        different=sum(x != 0 for x in errors),
        max_abs_error_ps=max(map(abs, errors)),
    )


def summarize(table, summary, rows, forecast):
    stress = table["22000"]
    for lane, report in stress["lanes"].items():
        require(lane == "B" or report["clean"], "unexpected lane error")
    peaks = {
        lane: max(p["peak_ps"] for p in by_direction.values())
        for lane, by_direction in summary["by_lane"].items()
    }
    require(peaks["B"] == summary["peak_ps"], "peak lane")
    return dict(
        peak_ps=summary["peak_ps"],
        lane_peaks_ps=peaks,
        fresh_wrong_words=summary["fresh_words_wrong"],
        fresh_wrong_bits=summary["fresh_bits_wrong"],
        sweep_late_bits=summary["late"],
        sweep_wrong_words=summary["diagnostic_words_wrong"],
        busy_late=stress["counts"]["busy"],
        B=predict(rows, forecast),
    )


def controls(plan, history):
    """A 1 ps miss and a sub-sample glitch must both be observable to the scorer."""
    inp = plan["B"]
    t, fall = inp["play"][0]
    edges = history["B"]
    at = next(i for i, (q, _) in enumerate(edges) if q > t)
    require(edges[at][1] == 1, "first response")
    for lag in (100000, 100001):
        copy = edges.copy()
        copy[at] = (t + lag - 22000, 1)
        sample, _ = s.score("B", inp, copy, 22000)
        require(sample["counts"]["bits"] == lag - 100000, "deadline comparator")
    for start, value in [(t + 12000, 1), (fall + 10000, 0)]:
        copy = sorted(edges + [(start, value), (start + 1000, 1 - value)])
        sample, _ = s.score("B", inp, copy, 22000)
        require(sample["counts"]["bits"] == 0 and sample["counts"]["anomalies"] == 1, "glitch")


def first_bit(plan, table, history, path, engine):
    t, _ = plan["B"]["play"][0]
    seen = next(q for q, v in history["B"] if q > t and v)
    misses = table["22000"]["lanes"]["B"]["wrong_words"]
    source = f"{plan['B']['words'][0]:06x}"
    value = next((w["sampled"] for w in misses if w["frame"] == 1), source)
    probes = (line.split() for line in (path / "probe.txt").read_text().splitlines())
    stages = [(edge, int(time) - t) for time, edge, v in probes if t < int(time) < seen and v == "1"]
    require([edge for edge, _ in stages] == ["M", "S", "Q"], "first bit stages")
    # Ten ns flight to the port cancels the half-period from fall to rise.
    to_rise = t % 20000 - 20000
    route = load(ROUTES)["corners"]["slow_1p08V_125C"]["inputs"][engine][0][2]["rise"]
    window = [route["setup_ns"], route["hold_ns"]]
    return dict(
        source=source,
        sampled=value,
        clock_ps=t,
        port_ps=seen,
        delay_ps=seen + 22000 - t,
        stages_ps=dict(stages),
        input_relative_to_rise_ps=to_rise,
        setup_hold_ns=window,
        inside_window=window[0] <= to_rise / 1000 <= window[1],
    )


def regrade(z, temp, export):
    lock, stamp, control = records()
    sealed_members(z, lock, control)
    limits = rank(z, control)
    files, plan = stimulus(stamp)
    require(z.read("input.txt") == files["input.txt"], "host bytes")
    s.ROOT = temp  # never read or write cached results in the source tree
    rtl = {}
    result = dict(bound_ns=limits, original={}, wire={}, first_B={})
    for mode, jobs, after in [
        ("original", lock["jobs"], stamp["utc"]),
        ("wire", control["jobs"], control["utc"]),
    ]:
        for view, m in jobs:
            path = unpack(z, mode, f"{view}-{m}", files, temp, after)
            table, history, _ = s.run(path, lock, stamp, {"paired": HOST}, {"paired": plan}, False)
            for key, report in table.items():
                if view != "slow" or key != "22000" or m == "1023":
                    require(report["clean"], f"{mode}/{view}-{m} return {key} ps")
                require(
                    not any(
                        report["counts"][k]
                        for k in (
                            "ready",
                            "pre_fall_words",
                            "pre_fall_bits",
                            "pre_fall_busy",
                            "anomalies",
                        )
                    ),
                    "handoff or pre-fall check",
                )
            if view == "rtl":
                rtl[m] = history
                if m == "1023":
                    controls(plan, history)
            elif view == "gates":
                require(history == rtl[m], "functional output mismatch")
            else:
                summary, rows = s.analyze(path, plan, history, table)
                prediction = control["forecast"][m][
                    "original" if mode == "original" else "units_control"
                ]
                result[mode][m] = summarize(table, summary, rows, prediction)
                if mode == "wire":
                    result["first_B"][m] = first_bit(plan, table, history, path, int(m[1]))
                if export is not None:
                    export.extend(dict(view=mode, **r) for r in rows)
        require(list(result[mode]) == list(MAPPINGS), "missing trial")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, help="write a new CSV of all 24,576 diagnostic changes")
    args = parser.parse_args()
    rows = [] if args.csv else None
    with TemporaryDirectory() as temp, ZipFile(CAPTURES) as z:
        result = regrade(z, Path(temp), rows)
    require(result == load(HERE / "results.json"), "different score")
    print("RTL and functional gates agree on all four assignments.")
    print("All 16 records pass at 10 and 20 ns return. Slow view with 22 ns return:")
    print("             order   peak ns   fresh wrong /128   sweep late /3072   busy late /256")
    for mode in ("original", "wire"):
        peaks = []
        for m in MAPPINGS:
            r = result[mode][m]
            peaks.append(r["peak_ps"])
            print(
                f"{mode:12} {m} {r['peak_ps'] / 1000:9.3f} {r['fresh_wrong_words']:16}"
                f" {r['sweep_late_bits']:18} {r['busy_late']:16}"
            )
        require(all(a < b for a, b in zip(peaks, peaks[1:])), "predicted order failed")
    for m in ("0123", "1023"):
        b = result["first_B"][m]
        print(
            f"{m}  source B 0x{b['source'].upper()}, sampled 0x{b['sampled'].upper()}, "
            f"bit 1 arrived in {b['delay_ps'] / 1000:.3f} ns"
        )
    print("Peak order holds. Each falling B sweep edge on engine 1 arrived 10 ps early vs. prediction.")
    if rows is not None:
        with args.csv.open("x", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    main()
