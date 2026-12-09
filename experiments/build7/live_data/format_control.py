# SPDX-License-Identifier: Apache-2.0
"""Separate SDA2506 public regression. Never edit the registered scoring function."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

from .bench import Bench, base, build, grade, image, outside, response, stimulus
from .lock import OUT, read
from .verify import unpack


def inspect(folder, decode=False, run=False):
    role = "sda2506"
    words, end, options = build(role)
    if run:
        bench = Bench(folder / "models")
    for value in (0x35, 0xCA):
        loc = folder / f"{value:02X}"
        events = stimulus(value, end)
        if run:
            bench.compare(words, events, loc)
        rows = []
        for name in ("rtl", "gates"):
            p = loc / name
            base.require(
                (p / "image.hex").read_text() == image(words), "program changed"
            )
            base.require(
                (p / "host.txt").read_text() == base.stimulus_text(events),
                "stimulus changed",
            )
            base.require(
                f"verified_words={len(words)} arms=1 engine=0"
                in (p / "simulation.log").read_text(),
                "readback",
            )
            rows.append(base.capture(p / "pins.csv", events))
        base.require(rows[0] == rows[1], "public trace mismatch")
        pins = response(rows[0])
        if run or decode:
            new = outside(role, pins, options)
            if run:
                base.save(loc / "decoded.json", new)
            base.require(new == read(loc / "decoded.json"), "annotations changed")
        ann = read(loc / "decoded.json")
        expected = [
            *f"{18:08b}"[::-1],
            "addr: 12",
            "CB: 00",
            "read: 12",
            "read",
            *f"{value:08b}"[::-1],
            f"{value:02X}",
        ]
        base.require(
            [row["text"] for row in ann] == expected, "device or data bits changed"
        )
        # The data is valid on falling clocks in this composite exchange.
        bits = [
            (b[3] >> 1) & 1
            for a, b in zip(pins, pins[1:])
            if (a[3] & 1) and not (b[3] & 1) and b[4] & 7 == 7 and not b[3] & 4
        ]
        base.require(
            bits == [int(k) for k in f"{value:08b}"[::-1]], "independent wire decode"
        )
        base.require(
            grade.check(role, ann, value, pins) == (value == 53),
            "original grading behavior changed",
        )
        print(
            f"SDA2506 0x{value:02X} wires and annotation match. Registered grade {grade.check(role, ann, value, pins)}."
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path)
    parser.add_argument("--decode", action="store_true")
    args = parser.parse_args()
    dest = OUT / "format-control.zip"
    if args.run:
        inspect(args.run, run=True)
        with ZipFile(dest, "x", ZIP_DEFLATED) as z:
            for p in sorted(args.run.glob("[C3]*/**/*")):
                if p.is_file():
                    z.writestr(
                        p.relative_to(args.run).as_posix(),
                        p.read_bytes().replace((str(base.ROOT) + "/").encode(), b""),
                    )
    with TemporaryDirectory() as tmp:
        unpack(dest, Path(tmp))
        inspect(Path(tmp), decode=args.decode)
    if not args.decode:
        print("Fresh decoder on archive SKIPPED. Used saved annotations.")
