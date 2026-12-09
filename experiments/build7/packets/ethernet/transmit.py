# SPDX-License-Identifier: Apache-2.0
"""Assemble and simulate one prepared Manchester frame in four configurations."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from itertools import groupby
from pathlib import Path
from zipfile import ZipFile
import zlib

from ...census.bench import Bench
from ...census.interface import delay, new, op, wave
from ...census.run import stimulus


def bit_pairs(packet):
    """Use counted loops for repeated bit pairs, leaving room for the next COUNT."""
    bits = [(byte >> i) & 1 for byte in packet for i in range(8)]
    pairs = list(zip(bits[::2], bits[1::2]))
    # Enable the driver for the first low half-cell of the preamble.
    assert pairs[0] == (1, 0)
    yield pairs[0], 1
    for pair, group in groupby(pairs[1:]):
        size = len(list(group))
        if size >= 3:
            yield pair, size - 1
            size = 1  # LOOP and the following COUNT need different bit cells.
        for _ in range(size):
            yield pair, 1


def check_unrolled(packet, first):
    """Rebuild the original unrolled attempt with its four setup and two exit words."""
    def levels():
        for byte in packet:
            for i in range(8):
                bit = (byte >> i) & 1
                yield bit ^ 1, first
                yield bit, 5 - first

    p = new()
    p.emit(op.wait(99), op.out(0), op.direction(1))
    delay(p, 50)
    wave(p, levels())
    p.emit(op.direction(0))
    p.label("stop")
    p.branch("jmp", "stop")
    if len(p.words) != 2126:
        raise ValueError("Unrolled instruction count changed")
    try:
        p.finish()
    except ValueError as exc:
        if "one through 512 words" not in str(exc):
            raise
        print(f"Unrolled {first * 20} ns program rejected at {len(p.words):,} words")
        return
    raise ValueError("Unrolled example unexpectedly fit")


def build(edge_ns, corrupt):
    """Compute the FCS before assembly. The control flips its first transmitted bit."""
    if edge_ns not in (40, 60):
        raise ValueError("Expected a 40 ns or 60 ns transition")
    first = edge_ns // 20
    body = bytes.fromhex("ffffffffffff02000000000188b5") + bytes(46)
    fcs = (zlib.crc32(body) ^ int(corrupt)).to_bytes(4, "little")
    packet = b"\x55" * 7 + b"\xd5" + body + fcs
    if not corrupt:
        check_unrolled(packet, first)
    plan = list(bit_pairs(packet))
    p = new()
    p.emit(op.wait(99), op.out(0))
    for i, (pair, count) in enumerate(plan):
        following = plan[i + 1][1] if i + 1 < len(plan) else 1
        label = f"group_{i}"
        if count > 1:
            p.label(label)
        for j, bit in enumerate(pair):
            p.emit(op.direction(1) if i == j == 0 else op.out(bit ^ 1))
            delay(p, first - 1)
            p.emit(op.out(bit))
            # The two output instructions, waits and branch must total five clocks.
            control = j == 1 and (count > 1 or following > 1)
            delay(p, 4 - first - int(control))
        if count > 1:
            p.branch("loop", label)
        if following > 1:
            p.emit(op.count(following))
    p.emit(op.direction(0))
    p.label("park")
    p.branch("jmp", "park")
    return p.finish().words


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new simulation directory")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    bench = Bench(args.output / "models")

    def trial(case):
        edge, corrupt = case
        name = f"edge_{edge}ns_{'bad' if corrupt else 'good'}"
        words = build(edge, corrupt)
        rows = bench.compare(words, stimulus(0, 66_000), args.output / name)
        with ZipFile(Path(__file__).with_name("captures.zip")) as saved:
            for model in bench.models:
                for filename in ("image.hex", "host.txt", "pins.csv"):
                    key = f"{name}/{model}/{filename}"
                    if (args.output / key).read_bytes() != saved.read(key):
                        raise ValueError(f"Replay differs from saved {key}")
        print(f"{name} matched {len(words)} words and {len(rows)} records per model")

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(trial, [(edge, bad) for edge in (40, 60) for bad in (False, True)]))


if __name__ == "__main__":
    main()
