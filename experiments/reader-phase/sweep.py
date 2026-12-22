# SPDX-License-Identifier: Apache-2.0
"""Move the reader's launch time through a complete 20 ns clock period."""

from bisect import bisect_left
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
REF = HERE.parent / "matched-reader"
sys.path.insert(0, str(REF))
import replay  # noqa: E402
import check as ref  # noqa: E402
from check import require  # noqa: E402
from experiments.build7.blind import run as base  # noqa: E402

PHASES = range(500, 20000, 1000)
CLOCKS = list(ref.clock_edges())


def schedule(index):
    # Choose the last core edge before each original rise. Move both edges
    # by the same amount. Actual high times, wire delays and data stay fixed.
    for n, (t, level, delay) in enumerate(ref.schedule()):
        if level:
            phase = PHASES[(index + n // 2) % 20]
            delta = CLOCKS[bisect_left(CLOCKS, t) - 1] + phase - t
        yield t + delta, level, delay


def simulate(work, name, index, sdf=None):
    folder = work / name
    folder.mkdir()
    for file, raw in replay.firmware().items():
        (folder / file).write_bytes(raw)
    (folder / "schedule.txt").write_text(
        "".join(f"{t} {v} {d}\n" for t, v, d in schedule(index))
    )
    cmd = [
        "vvp",
        work / ("timed.vvp" if sdf else "rtl.vvp"),
        "+LOAD=1",
        f"+SDF={sdf or 'unused'}",
    ]
    with (folder / "run.log").open("w") as f:
        launch = replay.wire_delay.run_verified if sdf else subprocess.run
        launch(cmd, cwd=folder, stdout=f, stderr=subprocess.STDOUT, check=True)
    lines = (folder / "run.log").read_text().splitlines()
    require(
        lines[-2] == "PASS running=4 origin=154475596"
        and "$finish called" in lines[-1],
        "simulation failed",
    )
    if sdf:
        require(
            len(lines) == 3046
            and len(set(lines)) == 3046
            and all(
                line.startswith("SDF WARNING:")
                and sdf.name in line
                and line.endswith("TIMINGCHECK not supported.")
                for line in lines[:-2]
            ),
            "different timing diagnostics",
        )
    else:
        require(len(lines) == 2, "unexpected simulator output")
    print(name, "complete", flush=True)


def build_rtl(work):
    src = [base.ROOT / "src" / n for n in base.RTL]
    models = [base.ROOT / "test/models/ihp" / n for n in base.RAM]
    for f in src + models:
        require(
            base.digest(f.read_bytes()) == base.FREEZE["files"][f.name], "different HDL"
        )
    tb = work / "reader.sv"
    tb.write_text(
        (REF / "reader.sv").read_text().replace("$sdf_annotate(sdf,dut);", "")
    )
    subprocess.run(
        [
            "iverilog",
            "-g2012",
            "-DFUNCTIONAL",
            "-s",
            "reader",
            "-I",
            base.LOADER.parent,
            "-o",
            work / "rtl.vvp",
            *models,
            *src,
            tb,
        ],
        check=True,
    )


def analyse(raw, index):
    # Reuse the matched-reader checks for every input and SPI/UART transition.
    # Give the parser this case's clock rather than the original jitter schedule.
    original = ref.schedule
    try:
        shifted = tuple(schedule(index))
        ref.schedule = lambda: iter(shifted)
        pins, drive, source, returned = ref.parse(raw, True)
    finally:
        ref.schedule = original
    serial, busy = ref.serial(pins, drive, True)
    require(
        returned == [(0, 1)] + [(t + 10_000, v) for t, v in pins[1][1:]], "output delay"
    )
    require(pins[1][0] == (0, 1), "DOUT idle")
    pos = 1
    arm = 0
    prev_fall = 0
    valid = []
    stress = []
    offsets = set()
    concurrent = []
    for f, (length, word) in enumerate(zip(ref.COUNTS, ref.WORDS), 1):
        t, v = returned[arm + 1]
        require(prev_fall < t <= source[pos][0] - 100_000 and v == 0, "data ready")
        arm += 1
        for bit in range(1, length + 1):
            start = source[pos][0]
            end = source[pos + 1][0]
            value = (word >> (24 - bit)) & 1 if bit <= 24 else 1
            phase = start - CLOCKS[bisect_left(CLOCKS, start) - 1]
            require(phase in PHASES, "launch phase")
            if v != value:
                arm += 1
                t, v = returned[arm]
                require(
                    pins[0][pos][0] < t - 10_000 < t < end and v == value,
                    "DOUT transition",
                )
                if bit <= 24:
                    (valid if f != 6 else stress).append((t - start, f, bit))
                    if f != 6 and any(a <= start < t < b for a, b in busy):
                        concurrent.append((t - start, f, bit))
            require(ref.level(returned, end - 1) == value, "wrong final bit")
            if bit <= 24 and f != 6:
                offsets.add(phase)
                require(
                    ref.level(returned, start + 100_000) == value,
                    "wrong sample at 100 ns",
                )
            pos += 2
            prev_fall = end
    require(
        arm + 2 == len(returned)
        and prev_fall < returned[-1][0]
        and returned[-1][1] == 0,
        "unexpected final transition",
    )
    require(
        len(valid) == 87 and len(stress) == 7 and offsets == set(PHASES),
        "incomplete sweep",
    )
    return dict(
        peak_ps=max(valid)[0],
        changes=len(valid),
        during_both=len(concurrent),
        peak_during_both_ps=max(concurrent)[0],
        stress_late=[p for t, f, p in stress if t > 100_000],
        spi=serial["requests"],
        uart=serial["uart_bytes"],
    )


def jobs(timed):
    if timed:
        for corner in ("fast", "typ", "slow"):
            yield corner, 0
    else:
        for i in range(len(PHASES)):
            yield f"rtl_{i:02}", i


def record(read):
    import json

    inventory = json.loads(ref.MANIFEST.read_text())
    result = dict(
        programs={
            k: base.digest(v)
            for k, v in replay.firmware().items()
            if k.endswith(".hex")
        },
        testbench=base.digest((REF / "reader.sv").read_bytes()),
        runs={},
    )
    for timed in (False, True):
        for label, i in jobs(timed):
            raw = read(label)
            r = analyse(raw, i)
            r["trace"] = base.digest(raw)
            if timed:
                (v,) = [
                    v for n, v in inventory["views"].items() if n.split("_")[1] == label
                ]
                r["sdf"] = v["adapted"]
            result["runs"][label] = r
    return result


def main():
    from argparse import ArgumentParser
    import json
    import tarfile

    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    parser.add_argument(
        "--physical",
        type=Path,
        help="run SDF instead of RTL, with Buscraft-physical.zip",
    )
    parser.add_argument("--jobs", type=int, default=1)
    args = parser.parse_args()
    if args.physical and not args.out:
        parser.error("specify a new --out directory for simulation")
    expected = json.loads((HERE / "results.json").read_text())
    if args.out:
        work = args.out.resolve()
        work.mkdir(parents=True, exist_ok=False)
        timed = bool(args.physical)
        if timed:
            views = replay.build(args.physical, work)
            models = {n.split("_")[1]: work / (n + ".sdf") for n in views}
        else:
            build_rtl(work)
            models = {}
        with ThreadPoolExecutor(args.jobs) as pool:
            futures = [
                pool.submit(simulate, work, label, i, models.get(label))
                for label, i in jobs(timed)
            ]
            for future in futures:
                future.result()
        for label, _ in jobs(timed):
            require(
                base.digest((work / label / "events.txt").read_bytes())
                == expected["runs"][label]["trace"],
                f"changed trace {label}",
            )
    with tarfile.open(HERE / "captures.tar.xz", "r:xz") as archive:
        traces = {m.name: archive.extractfile(m).read() for m in archive if m.isfile()}
    actual = record(lambda label: traces[label + ".txt"])
    require(actual == expected, "capture or result changed")
    for timing in (False, True):
        rows = [actual["runs"][label] for label, _ in jobs(timing)]
        print(
            "SDF" if timing else "RTL",
            len(rows) * 144,
            "correct nominal samples,",
            max(r["peak_ps"] for r in rows),
            "ps peak,",
            sum(len(r["stress_late"]) for r in rows),
            "late stress bits of",
            24 * len(rows),
        )


if __name__ == "__main__":
    main()
