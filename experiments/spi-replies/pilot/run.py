# SPDX-License-Identifier: Apache-2.0
"""Compare two polling schedules on the same SPI transactions."""
import argparse
from collections import defaultdict
from itertools import product
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from check import DATA, GRID, ROOT, decode, frames, require  # noqa: E402
from firmware import assemble  # noqa: E402

LOADER = ROOT / "experiments/hx711_timing"
RAM = ROOT / "test/models/ihp"
PHASES = (0, 6250, 12500, 18750)
SWEEPS = {
    "bytes": list(product([190_000], PHASES, range(256))),
    "phase": list(product([190_000, 195_000], range(0, 20_000, 500), (0, 127, 255, 165))),
    "slower": list(product([200_000, 210_000, 225_000, 350_000], PHASES, (0, 127, 255, 165))),
}
BOUNDARY = [r for r in GRID if r[0] >= 190_000]


def score(raw, grid):
    trials = defaultdict(list)
    for _, params, events in frames(raw, [(*r, 0) for r in grid], "20"):
        _, setup, hold = decode(events, *params[:3])
        trials[params[0]].append((min(setup), min(hold)))
    return {str(half): dict(count=len(rows), passed=sum(min(row) >= 50_000 for row in rows),
                            setup_ps=min(s for s, _ in rows), hold_ps=min(h for _, h in rows))
            for half, rows in trials.items()}


def recovery(log, half):
    """The existing abort peer uses host-side enables and a fixed 1.6 µs retry gap."""
    pairs = log.split("SELECT ")[1:]
    require(len(pairs) == 88 and log.count("DONE") == 1, "missing attempt")
    releases, margins = [], []
    retry = None
    for i, block in enumerate(pairs):
        header, *lines = block.splitlines()
        n, cut, offset, data, start = header.split()
        start = int(start)
        request = ((0x36 if i % 2 else 0x91) + 37 * (i // 2)) & 255
        require(int(n) == i and int(data, 16) == request, "wrong retry order")
        pins = [(int(r[1]), "".join(r[2:])) for r in map(str.split, lines) if r[0] == "PIN"]
        idle, = [line.split() for line in lines if line.startswith("IDLE ")]
        end = min(t for t, p in pins if p[0] == "1")
        require(int(idle[1]) == i and int(idle[2]) == end + 800_000
                and idle[3:] == ["00", "20"] and pins[-1][1][3:] == "z00", "release")
        if i % 2 == 0:
            k = i // 2
            if k < 32:
                expected = (k // 2, half // 2 if k % 2 else 0)
            elif k < 38:
                expected = (7, (25_000, 75_000, 125_000, 225_000, 425_000, 825_000)[k - 32])
            else:
                expected = (0, -(50_000 << (k - 38)))
            require((int(cut), int(offset)) == expected and pins[0][0] == start, "interruption")
            bit, after = expected
            edge = 1_600_000 + 2 * half * bit
            width = -after if after < 0 else edge + (after or -half // 2)
            if not bit and not after:
                width = 800_000
            require(end - start == width, "wrong chip-select width")
            driven = [j for j, (_, p) in enumerate(pins) if p[4:] == "02"]
            if driven:
                release = pins[driven[-1]+1][0] - end
                require(0 <= release <= 800_000, "late release")
                releases.append(release)
            retry = end + 1_600_000
        else:
            require(int(cut) == -1 and int(offset) == 0 and start == retry, "missing retry")
            _, setup, hold = decode([(start, "100z00")] + pins, half,
                                    (start - 10_001) % 20_000, request)
            margins.append(min(setup + hold))
    require(min(margins) >= 50_000, "retry setup or hold")
    return dict(retries=len(margins), release_ps=max(releases), margin_ps=min(margins))


def compile_rtl(out, name):
    sources = [ROOT / "src" / (s + ".v") for s in ("flex_core", "flex_loader", "flex_top_6", "shared_sram")]
    subprocess.run(["iverilog", "-g2012", "-DFUNCTIONAL", "-s", name, "-I", LOADER,
                    "-o", out / name, *sorted(RAM.glob("*.v")), *sources, HERE / (name + ".sv")],
                   check=True)


def test(out, image, label, grid, sdf=None):
    stem = f"{image}-{label}"
    (out / (stem + ".txt")).write_text("".join(f"{t} {p} {x} 0\n" for t, p, x in grid))
    words = (out / (image + ".hex")).read_bytes().splitlines()
    cmd = ["vvp", "timing", f"+file={image}.hex", f"+size={len(words)}",
           f"+commands={stem}.txt", f"+trace={stem}.pins"]
    if sdf:
        cmd.append(f"+SDF={sdf}")
    with (out / (stem + ".log")).open("w") as log:
        subprocess.run(cmd, cwd=out, stdout=log, stderr=subprocess.STDOUT, check=True)
    return score((out / (stem + ".pins")).read_bytes(), grid)


def run(out):
    out.mkdir(parents=True, exist_ok=False)
    compile_rtl(out, "timing")
    compile_rtl(out, "crc_abort_tb")
    results = {}
    require(assemble(False) == (DATA / "spi-target.hex").read_bytes(), "different baseline")
    for name in ("base", "candidate"):
        image = assemble(name == "candidate")
        (out / (name + ".hex")).write_bytes(image)
        results[name] = {k: test(out, name, k, g) for k, g in SWEEPS.items()}
        results[name]["aborts"] = {}
        for half in (190_000, 195_000, 350_000, 1_600_000):
            run = subprocess.run(["vvp", "crc_abort_tb", f"+IMAGE={name}.hex",
                                  f"+WORDS={len(image.splitlines())}", f"+HP={half}"],
                                 cwd=out, check=True, text=True, stdout=subprocess.PIPE)
            (out / f"{name}-{half}.log").write_text(run.stdout)
            results[name]["aborts"][str(half)] = recovery(run.stdout, half)
        print(name, results[name]["bytes"], flush=True)
    (out / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    data = run(parser.parse_args().out.resolve())
    require(data == json.loads((HERE / "rtl.json").read_text()), "RTL results differ")
    print("RTL sweeps and retries match the saved results.")
