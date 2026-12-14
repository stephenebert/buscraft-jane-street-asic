# SPDX-License-Identifier: Apache-2.0
"""Predict the first visible effect of a one-bit change in the CRC firmware."""

from argparse import ArgumentParser
from bisect import bisect_right
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from prediction import compare, forecast
from run import (
    HERE,
    ROOT,
    compile_chip,
    diagnostics,
    inputs,
    prepare,
    transactions,
    base,
)
from decode import require, spi_trace

NAMES = ("original", "changed")


def sample(history, when):
    return history[bisect_right(history, (when, 2, 2)) - 1][1:]


def prepare_both(work, seed):
    # The two input directories start identical, down to the loader timing.
    for name in NAMES:
        prepare(work / name, seed)
    code = work / "changed" / "e3.hex"
    words = code.read_text().splitlines()
    require(words[24] == "4421", "wrong instruction")
    words[24] = "4420"
    code.write_text("".join(w + "\n" for w in words))


def predictions(work, seed):
    forecasts = [forecast(work / name, ROOT) for name in NAMES]
    original, altered = forecasts
    require(original[:3] == altered[:3], "host changed")
    frames = original[2]
    events = [f[3] for f in forecasts]
    times = sorted({t for history in events for t, _, _ in history})
    first_t = next(t for t in times if sample(events[0], t) != sample(events[1], t))
    bits = [[sample(history, t)[0] for t in frames[-1]] for history in events]
    index = next(j for j, (a, b) in enumerate(zip(*bits)) if a != b)
    require(index >= len(bits[0]) - 16, "the sector itself changed")
    report = dict(
        seed=seed,
        images=inputs(),
        interpreter=sha256(
            (ROOT / "test/build7_reference/model.py").read_bytes()
        ).hexdigest(),
        first_difference_ps=first_t,
        first_crc_sample=1 + index - (len(bits[0]) - 16),
        sample_time_ps=frames[-1][index],
        cases={},
    )
    for name, history, levels in zip(NAMES, events, bits):
        serial = json.dumps(history, separators=(",", ":")).encode()
        crc = int("".join(str(b) for b in levels[-16:]), 2)
        report["cases"][name] = dict(
            crc=f"{crc:04x}",
            level_at_first_difference=sample(history, first_t)[0],
            changes=len(history) - 1,
            sha256=sha256(serial).hexdigest(),
        )
    return forecasts, report


def check_pair(work, traces):
    """The two digital models produced identical recordings for each program."""
    comparison = json.loads((HERE / "comparison.json").read_text())
    require(comparison["netlist"] == base.FREEZE["files"][base.NET], "wrong netlist")
    for field, filename in (("bench", "block.sv"), ("forecast", "forecast.json")):
        require(comparison[field] == base.digest((HERE / filename).read_bytes()), field)
    for name in NAMES:
        row = comparison["cases"][name]
        require(
            row["host"] == base.digest((work / name / "host.txt").read_bytes()), "host"
        )
        require(
            row["images"]
            == [
                base.digest((work / name / f"e{k}.hex").read_bytes()) for k in range(4)
            ],
            "firmware",
        )
        require(
            row["rtl"] == row["gates"] == base.digest(traces[name]),
            "changed pin recording",
        )
    print("Confirmed hashes for both RTL and functional gate recordings")


def evaluate(read, forecasts, report):
    frames = list(transactions(report["seed"]))
    for name, (_, source, clocks, history, _, _) in zip(NAMES, forecasts):
        raw = read(name)
        compare(raw.decode("ascii"), source, history, clocks)
        try:
            spi_trace(raw, frames)
        except ValueError as error:
            pos = 522 + (report["first_crc_sample"] - 1) // 8
            require(
                name == "changed" and str(error).startswith(f"frame 3 byte {pos}:"),
                str(error),
            )
        else:
            require(name == "original", "bad CRC accepted")
        print(name, "matched all samples and change times")


def main():
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, help="new directory for two simulations")
    cli.add_argument("--seed", help="new sector input, requires --out")
    cli.add_argument(
        "--physical", type=Path, help="use functional gates, requires --out"
    )
    args = cli.parse_args()
    if not args.out and (args.seed is not None or args.physical):
        cli.error("--out is required to simulate")
    with TemporaryDirectory() as tmp:
        if args.out:
            work = args.out.resolve()
            work.mkdir(parents=True, exist_ok=False)
        else:
            work = Path(tmp)
        saved = None
        if args.seed is None:
            saved = json.loads((HERE / "forecast.json").read_text())
        seed = saved["seed"] if saved else args.seed
        prepare_both(work, seed)
        forecasts, report = predictions(work, seed)
        if saved:
            require(saved == report, "prediction changed")
        summary = json.dumps(report, indent=2) + "\n"
        print(summary, flush=True)
        if args.out:
            (work / "forecast.json").write_text(summary)
            compile_chip(work, args.physical)
            for name in NAMES:
                out = work / name
                with (out / "run.log").open("w") as log:
                    subprocess.run(
                        ["vvp", work / "chip"],
                        cwd=out,
                        check=True,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                    )
                diagnostics((out / "run.log").read_text(), None)
            traces = {n: (work / n / "trace.txt").read_bytes() for n in NAMES}
        else:
            with ZipFile(HERE / "challenge.zip") as data:
                traces = {n: data.read(n + ".txt") for n in NAMES}
        evaluate(traces.__getitem__, forecasts, report)
        if saved:
            check_pair(work, traces)


if __name__ == "__main__":
    main()
