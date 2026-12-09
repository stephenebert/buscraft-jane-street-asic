# SPDX-License-Identifier: Apache-2.0
"""Cross-check these HX711 endpoint reports from OpenSTA arrival/required tables."""

import argparse
import csv
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re


def number(section, phrase):
    matches = re.findall(r"^\s*([\d.]+)\s+" + phrase + r"$", section, re.M)
    if len(set(matches)) != 1:
        raise ValueError(f"ambiguous {phrase}")
    return Decimal(matches[0])


def require(value, message):
    if not value:
        raise ValueError(message)


def review_pin_times(trace, bound=None, phase_offset_ps=0):
    """Recover the sampled clock phases from external edge times at 1 ps resolution."""
    coverage = set()
    worst = Decimal(0)
    misses = 0
    with trace.open(newline="") as stream:
        previous = None
        for i, row in enumerate(csv.DictReader(stream)):
            frame, bit = divmod(i, 25)
            pulse = bit + 1
            require(frame < 25 and (int(row["frame"]), int(row["pulse"])) == (frame, pulse),
                    "unexpected frame or pulse order")
            rise = Decimal(row["clock_rise_ns"])
            # The fixture's first core rising edge is at 12.5 ns. Its external
            # driver waits the requested whole-ns phase plus a 1 ps offset.
            phase = (rise - Decimal("12.501") - Decimal(phase_offset_ps) / 1000) % 25
            require(phase == phase.to_integral_value() and phase == int(row["phase_ns"]),
                    "external rising edge disagrees with its phase label")
            if previous is not None:
                require(rise > previous, "clock trace is not monotonic")
                if bit:
                    require(rise - previous >= 400, "within-frame clock period below 400 ns")
            previous = rise
            coverage.add((pulse, int(phase)))
            expected = "1" if bit == 24 else str((0xAAAAAA >> (23 - bit)) & 1)
            require(row["expected"] == row["late_low"] == expected, "wrong held data at the reader")
            sample = row["at_100ns"]
            require(sample in ("0", "1"), "unknown at the deadline")
            delay = Decimal(row["transition_delay_ns"])
            require(0 < delay <= 200, "missing or out-of-window transition")
            if delay != 100:
                require((delay < 100) == (sample == expected), "deadline sample and edge disagree")
            misses += sample != expected
            worst = max(worst, delay)
    require(coverage == {(b, p) for b in range(1, 26) for p in range(25)}, "incomplete phase coverage")
    if bound is not None:
        require(worst <= bound + Decimal("0.001"), "sampled transition exceeds the calculated bound")
    return worst, misses


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", type=Path)
    parser.add_argument("netlist", type=Path)
    parser.add_argument("--implementation", choices=("release", "prepared"), required=True)
    parser.add_argument("--matrix", type=Path, help="cross-check actual external edge times in the three SDF traces")
    args = parser.parse_args()
    receipt = json.loads((args.reports / "results.json").read_text())
    net = args.netlist.read_bytes()
    require(hashlib.sha256(net).hexdigest() == receipt["netlist"], "routed netlist SHA-256")
    source = net.decode()
    for field, signal in (("capture", "input_meta[0]"), ("launch", "pins[1]")):
        cell = receipt[field]
        body = re.search(r"sg13cmos5l_d\w+\s+" + re.escape(cell) + r"\s*\(([^;]+)\);", source)
        require(
            body
            and re.search(r"\.Q\(\\engines\[0\]\.core\." + re.escape(signal) + r"\s*\)", body[1]),
            field + " Q endpoint",
        )
    intervals = 3 if args.implementation == "release" else 2
    require(receipt["response_core_cycles"] == intervals + 1, "response interval count")
    require(len(receipt["corners"]) == 3, "expected three library corners")
    for corner, values in receipt["corners"].items():
        log = (args.reports / (corner + ".log")).read_text()
        sections = {}
        for part in ("input", "output"):
            match = re.search(f"BEGIN {part}\n(.*?)END {part}", log, re.S)
            require(match, f"missing {part} section")
            sections[part] = match[1]
        inp, out = sections["input"], sections["output"]
        require(
            "Startpoint: uio_in[0] " in inp
            and f"Endpoint: {receipt['capture']} " in inp
            and f"{receipt['capture']}/D " in inp,
            "input path endpoints",
        )
        require(
            f"Startpoint: {receipt['launch']} " in out
            and "Endpoint: uio_out[1] " in out
            and f"{receipt['launch']}/Q " in out
            and f"{receipt['launch']}/CLK " in out,
            "output path endpoints",
        )
        for part in (inp, out):
            require(
                "Path Type: max" in part
                and "clock network delay (propagated)" in part
                and "clock uncertainty" in part
                and "Path Group: clk" in part,
                "clock accounting",
            )
        # Arbitrary phase can cost one full period beyond the internal intervals.
        # Read actual OpenSTA path rows; this does not use the recorded slack fields.
        T = Decimal("25")
        bound = (intervals + 1) * T + sum(
            T + number(s, "data arrival time") - number(s, "data required time") for s in (inp, out)
        )
        error = abs(bound - Decimal(str(values["upper_bound_ns"])))
        require(error <= Decimal("0.00003"), f"{corner} differs by {error}")
        summary = f"{corner} {bound:.5f} ns bound, {100 - bound:.5f} ns modeled margin"
        if args.matrix:
            worst, misses = review_pin_times(args.matrix / ("hx711-nom_" + corner) / "pins.csv", bound)
            summary += f", {worst:.3f} ns latest sampled, {misses}/625 late"
        print(summary)
    print("PASS endpoints, clock allowances and independently reconstructed bounds")


if __name__ == "__main__":
    main()
