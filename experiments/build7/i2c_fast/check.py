# SPDX-License-Identifier: Apache-2.0
"""Compare full RTL and functional gate recordings and replay the release-time sweeps."""

import argparse
from collections import Counter
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from ..blind import run as rig
from ..controller_decode import RESTART, WRITE, inventory, measure, read, runner, triple
from ..i2c_controller.run import HERE
from .decode import EXPECTED, SCL, controls, decode, load, require
from .firmware import combined
from .run import CASES, PHASES, VARIANTS

DEFAULT = rig.ROOT / "results/build7/i2c_fast"
ANNOTATIONS = {
    "combined": triple("69 A3 5C"),
    "alternate": triple("00 FF 87"),
    "stretched": triple("69 A3 5C"),
    "nack_address": WRITE[:3] + ["NACK", "Stop"],
    "nack_data": WRITE[:-1] + ["NACK", "Stop"],
    "nack_restart": RESTART + ["NACK", "Stop"],
}
FILES = ("pins.csv", "loader.csv", "image.hex", "readback.txt")


def trials():
    for variant in VARIANTS:
        for case in CASES:
            for model in ("rtl", "gates"):
                yield Path(model) / variant / case
        for ns in PHASES:
            if ns != 403:  # Reuse the standard stretched RTL recording once.
                yield Path("rtl") / variant / f"phase{ns}"
                if variant == "adaptive":
                    yield Path("gates") / variant / f"phase{ns}"


def pack(raw, target):
    """Retain each model's own CSVs and loader evidence, omitting absolute simulator paths."""
    for model in ("rtl", "gates"):
        sources = rig.RAM if model == "rtl" else (*rig.RAM, *rig.CELLS, rig.NET)
        for name in sources:
            require(
                rig.digest((raw / model / name).read_bytes()) == rig.FREEZE["files"][name], name
            )
    with ZipFile(target, "x") as archive:
        for trial in trials():
            folder = raw / trial
            lines = (folder / "simulation.log").read_text().splitlines()
            require(len(lines) == 2 and "$finish called at" in lines[1], f"{trial}: simulation log")
            for name in FILES:
                data = (
                    (lines[0] + "\n").encode()
                    if name == "readback.txt"
                    else (folder / name).read_bytes()
                )
                archive.writestr(
                    ZipInfo((trial / name).as_posix()), data, compress_type=ZIP_DEFLATED
                )


def unpack(source, work):
    """Read only enumerated relative paths, rejecting duplicate or extra files."""
    with ZipFile(source) as archive:
        paths = [trial / name for trial in trials() for name in FILES]
        require(sorted(p.as_posix() for p in paths) == sorted(archive.namelist()), "recording list")
        for path in paths:
            dst = work / path
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(archive.read(path.as_posix()))


def verify_program(folder, image):
    require((folder / "image.hex").read_bytes() == image, f"{folder.name}: assembled image")
    line = f"verified_words={len(image.splitlines())} arms=1 engine=0\n"
    require((folder / "readback.txt").read_text() == line, f"{folder.name}: program readback")


def stretch_probe(folder, response, variant, result):
    """Locate the target's SCL assertion and release, then time the following bit."""
    rows, _ = load(folder)
    i = next(i for i, row in enumerate(rows) if row.drive & SCL)
    fall = max(b.ns for a, b in zip(rows[:i], rows[1 : i + 1]) if a.pads & SCL and not b.pads & SCL)
    offset = rows[i].ns - fall
    require(offset == response, "measured stretch phase differs from trial label")
    rises = [b.ns for a, b in zip(rows, rows[1:]) if not a.pads & SCL and b.pads & SCL]
    release = next(j for j, t in enumerate(rises) if t > rows[i].ns)
    before = rises[release] - rises[release - 1]
    after = rises[release + 1] - rises[release]
    # Of 52 same-message periods, one is stretched and one follows the release.
    counts = Counter([2520 if variant == "guard" else 2500] * 50 + [after])
    require(result["period_counts_ns"] == {str(n): c for n, c in counts.items()}, "ordinary clocks")
    require(
        result["short_intervals_ns"] == ([after] if after < 2500 else []), "unexpected short clock"
    )
    require(variant == "fixed" or after >= 2500, "guard did not prevent overspeed")
    return dict(
        response_ns=offset,
        stretch_period_ns=before,
        next_period_ns=after,
        short_periods=result["short_periods"],
    )


def compare_times(rtl, gates, response):
    """Compare every state transition, separating pin timing from loader polling."""
    differences = {}
    for name in ("pins.csv", "loader.csv"):
        a, b = [(folder / name).read_bytes() for folder in (rtl, gates)]
        if a == b:
            continue
        require(response == 400, f"off-edge difference at {response} ns: {name}")
        left, right = [list(csv.reader(data.decode().splitlines())) for data in (a, b)]
        require(len(left) == len(right) and left[0] == right[0], f"{name}: shape")
        deltas = Counter()
        for x, y in zip(left[1:], right[1:]):
            require(x[1:] == y[1:], f"{name}: different pin or loader state")
            deltas[int(y[0]) - int(x[0])] += 1
        differences[name] = {str(k): n for k, n in sorted(deltas.items())}
    return differences


def compare(work, variant, saved):
    guard, adaptive = VARIANTS[variant]
    image = "".join(f"{w:04x}\n" for w in combined(guard, adaptive=adaptive)).encode()
    rtl = work / "rtl" / variant
    gates = work / "gates" / variant
    cases = {}
    for case in CASES:
        trial = rtl / case
        verify_program(trial, image)
        for name in FILES:
            require(
                (trial / name).read_bytes() == (gates / case / name).read_bytes(),
                f"{variant}/{case}: RTL and gates differ in {name}",
            )
        # Equality above lets one pin decode and one set of mutations cover both models.
        values = decode(trial, case)
        if case != "stretched":
            count = sum(9 * len(message) - 1 for message in EXPECTED[case])
            require(
                values["period_counts_ns"] == {str(2500 + 20 * guard): count}
                and values["short_periods"] == 0,
                f"{case}: wrong clock",
            )
        pins = gates / case / "pins.csv"
        annotations = measure(read(pins), "i2c") if saved is None else saved[case]["sigrok"]
        require(annotations == {"bus": ANNOTATIONS[case]}, f"{case}: sigrok annotations")
        cases[case] = dict(
            observations=values,
            controls=controls(trial, case),
            sigrok=annotations,
            pins_sha256=rig.digest(pins.read_bytes()),
            loader_sha256=rig.digest((trial / "loader.csv").read_bytes()),
        )

    phases = []
    gate_sweep = []
    for response in PHASES:
        trial = rtl / ("stretched" if response == 403 else f"phase{response}")
        verify_program(trial, image)
        values = decode(trial, "stretched")
        phases.append(stretch_probe(trial, response, variant, values))
        if adaptive:
            gate_trial = gates / trial.name
            verify_program(gate_trial, image)
            actual = decode(gate_trial, "stretched")
            observed = stretch_probe(gate_trial, response, variant, actual)
            # Only the 400 ns input coincides with a sampling clock.
            # Do not count semantic agreement as timestamp agreement.
            observed["gate_minus_rtl_ns"] = compare_times(trial, gate_trial, response)
            gate_sweep.append(observed)
    periods = [item["next_period_ns"] for item in phases]
    return dict(
        words=len(image.splitlines()),
        image_sha256=rig.digest(image),
        cases=cases,
        rtl_sweep=phases,
        gate_sweep=gate_sweep,
        after_release_ns=[min(periods), max(periods)],
        short_trials=sum(t < 2500 for t in periods),
    )


def grade(archive, saved=None):
    rig.check_inputs()
    require(set(CASES) == set(EXPECTED) == set(ANNOTATIONS), "case manifest")
    decoder = runner.inventory()["i2c"]
    if saved is None:
        require(inventory.collect()["i2c"] == decoder, "sigrok decoder identity")
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        unpack(archive, work)
        variants = {}
        for variant in VARIANTS:
            recorded = None if saved is None else saved["variants"][variant]["cases"]
            variants[variant] = compare(work, variant, recorded)
    return dict(
        clock_hz=50_000_000,
        sdf=False,
        models=["rtl", "gates"],
        netlist_sha256=rig.FREEZE["netlist"],
        peer_sha256=rig.digest((HERE / "peer_tb.sv").read_bytes()),
        decoder_sha256=decoder["sha256"],
        captures_sha256=rig.digest(archive.read_bytes()),
        variants=variants,
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--results", type=Path, default=DEFAULT, help="recording and summary directory"
    )
    cli.add_argument(
        "--collect", type=Path, help="pack a fresh paired run into a new results directory"
    )
    cli.add_argument("--decode", action="store_true", help="run the pinned local sigrok decoder")
    args = cli.parse_args()
    archive = args.results / "captures.zip"
    record = args.results / "result.json"
    if args.collect:
        if not args.decode or args.results.exists():
            cli.error("--collect requires --decode and a new results directory")
        with TemporaryDirectory() as tmp:
            fresh = Path(tmp) / archive.name
            pack(args.collect, fresh)
            result = grade(fresh)
            args.results.mkdir(parents=True)
            archive.write_bytes(fresh.read_bytes())
            rig.save(record, result)
    else:
        saved = json.loads(record.read_text())
        result = grade(archive, None if args.decode else saved)
        require(result == saved, "recorded evidence changed")
    for variant, data in result["variants"].items():
        checks = sum(len(row["controls"]) for row in data["cases"].values())
        print(
            variant,
            data["words"],
            "words,",
            len(data["cases"]),
            "identical RTL/gate pairs,",
            checks,
            "controls,",
            data["short_trials"],
            "of",
            len(data["rtl_sweep"]),
            "short after release, range (ns)",
            data["after_release_ns"],
        )
    sweep = result["variants"]["adaptive"]["gate_sweep"]
    changed = [r["response_ns"] for r in sweep if r["gate_minus_rtl_ns"]]
    print(
        "Adaptive sweep:",
        len(sweep),
        "matched state sequences. Timing differences (ns inputs):",
        changed,
    )
    print("PASS fresh sigrok decode" if args.decode else "SKIP fresh sigrok decode (use --decode)")


if __name__ == "__main__":
    main()
