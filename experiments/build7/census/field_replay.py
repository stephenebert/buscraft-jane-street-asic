# SPDX-License-Identifier: Apache-2.0
"""Recheck the AM230x humidity byte and AC'97 slot 3 in both archived studies."""

import argparse
from hashlib import sha256
from importlib import import_module
import json
from zipfile import Path as ZipPath, ZipFile

from . import draw, grade, run
from .bench import base
from .external import inventory
from ..live_data import bench as live
from ..live_data import lock


def swap_intervals(pins, first, second):
    """Exchange two complete fields, preserving every edge and the total duration."""
    a, b = first
    c, d = second
    base.require(a < b <= c < d <= pins[-1][0], "overlapping or incomplete fields")
    segments = [(0, a), (c, d), (b, c), (a, b), (d, pins[-1][0] + 1)]
    result = []
    start = 0
    for left, right in segments:
        result.extend((start + t - left, *rest) for t, *rest in pins if left <= t < right)
        start += right - left
    return result


def check_wrong_field(role, pins, annotations, expected, protocol):
    if role == "am230x":
        # The decoder sees time expanded by four. Exchange humidity-low and
        # temperature-high on the recorded wire. Their sum stays the same.
        slots = [
            (r["start_ns"] // 4, r["end_ns"] // 4)
            for r in annotations
            if r["text"].startswith("Byte:")
        ]
        moved = swap_intervals(pins, slots[1], slots[2])
        decoded = run.outside(role, moved, protocol)
        data = [r["text"] for r in decoded if r["text"].startswith("Byte:")]
        base.require(
            data[1:3] == ["Byte: 0x00", f"Byte: 0x{expected:02x}"]
            and grade.check(role, decoded, 0, moved),
            "AM230x control did not decode as a valid zero-humidity-low frame",
        )
    else:
        # Slot 4 immediately follows slot 3 on this fixed-rate link. Move the
        # sample there in the first frame only. The second frame stays intact.
        word = f"{expected:02x}000"
        sample = next(r for r in annotations if r["text"] == word)
        start, end = sample["start_ns"], sample["end_ns"]
        slot_width = end - start
        moved = swap_intervals(pins, (start, end), (end, end + slot_width))
        decoded = run.outside(role, moved, protocol)
        first_slot = [r["text"] for r in decoded if (r["start_ns"], r["end_ns"]) == (start, end)]
        occurrences = {r["start_ns"] for r in decoded if r["text"] == word}
        original = {r["start_ns"] for r in annotations if r["text"] == word}
        base.require(
            first_slot == ["00000", "00000"] and occurrences == (original - {start}) | {end},
            "AC'97 control did not move only the first frame's sample to slot 4",
        )
        base.require(
            not grade.check(role, decoded, 0, moved),
            "AC'97 accepted zero although the second frame's active sample is nonzero",
        )
    base.require(not grade.check(role, decoded, expected, moved), f"{role} accepted the moved byte")
    print(f"PASS {role}: sigrok decoded the moved byte, and the grader rejected its wrong field.")


def check_capture(role, path, expected, stimulus, live_input, decode, wrong_field=False):
    gate_pins = path / "gates" / "pins.csv"
    base.require(
        gate_pins.read_bytes() == (path / "rtl" / "pins.csv").read_bytes(),
        f"{role}: RTL and gate captures differ",
    )
    pins = base.capture(gate_pins, stimulus)
    if live_input:
        pins = live.response(pins)
    annotations = json.loads((path / "decoded.json").read_text())
    if decode:
        protocol = import_module(f"{__package__}.{role}")
        base.require(
            run.outside(role, pins, protocol) == annotations,
            f"{role}: fresh sigrok output differs from the archive",
        )
        if wrong_field:
            check_wrong_field(role, pins, annotations, expected, protocol)

    # The other fields really contain some of these bytes. In particular, zero
    # occurs in the temperature or in idle PCM slots in these captures.
    accepted = [x for x in range(256) if grade.check(role, annotations, x, pins)]
    base.require(
        accepted == [expected], f"{role}: expected only 0x{expected:02X}, accepted {accepted}"
    )


def replay(decode):
    census = base.ROOT / "results/build7/census/tasks"
    census_key = bytes.fromhex((draw.HERE / "test-key.hex").read_text().strip())
    replies = lock.read(lock.OUT / "beacon.json")
    signature = bytes.fromhex(replies[lock.SERVERS[0]]["signature"])
    live_seed = sha256(signature).digest()
    if decode:
        base.require(
            inventory.image() == lock.read(lock.OUT / "lock.json")["decoder_image"],
            "sigrok image differs from the registered image",
        )

    with ZipFile(lock.OUT / "traces.zip") as archive:
        live_traces = ZipPath(archive)
        for role in ("am230x", "ac97"):
            program, values, _ = run.parameters(role, census_key)
            for i, x in enumerate(values):
                check_capture(
                    role,
                    census / role / str(i),
                    x,
                    run.stimulus(i, program.END_NS),
                    live_input=False,
                    decode=decode,
                    wrong_field=(i == 0),
                )
            _, end, _ = live.build(role)
            live_values = lock.values(live_seed, role)
            for i, x in enumerate(live_values):
                check_capture(
                    role,
                    live_traces / role / str(i),
                    x,
                    live.stimulus(x, end),
                    live_input=True,
                    decode=decode,
                )
            print(
                f"PASS {role}: prepared {' '.join(f'{x:02X}' for x in values)}, "
                f"live {' '.join(f'{x:02X}' for x in live_values)}"
            )
    print("8 captured values matched in the assigned fields. All 2,040 wrong values were rejected.")
    print(
        "Fresh sigrok decode: "
        + (
            "8 captures matched, 2 wire mutations rejected."
            if decode
            else "SKIPPED, including 2 wire mutations (saved annotations)."
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--decode", action="store_true", help="rerun the registered sigrok image")
    replay(parser.parse_args().decode)
