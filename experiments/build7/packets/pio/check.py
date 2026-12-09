# SPDX-License-Identifier: Apache-2.0
"""Check the saved paired HX711 samples. Optionally execute the PIO program again."""

import argparse
import csv
from decimal import Decimal
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
CONTROL = "nom_slow_1p08V_125C/uniform-out10"
RECEIPT = "1efd71aca6f78670b10839f4107aad40d1efee28671aa8992a04cf5082df0ce4"


def require(condition, what):
    if not condition:
        raise ValueError(what)


def records(data):
    rows = list(csv.DictReader(StringIO(data.decode("ascii"))))
    require(len(rows) == 625, "Expected 25 frames of 25 clocks")
    return rows


def check_outputs(rises, observations, word, rerun):
    # At 125 MHz, the first eligible input clock follows the 10 ns wire delay.
    # Add three input stages, WAIT to OUT, one output stage and the return wire.
    for i, (edge, (out, data, early, late)) in enumerate(zip(rises, observations)):
        phase = i % 25
        bit = (word >> (23 - phase)) & 1 if phase < 24 else 1
        clock = ((edge + 10_000 + 7_999) // 8_000) * 8_000
        require(out == clock + 5 * 8_000 + 10_000, f"Unexpected PIO clock at row {i}")
        require(edge < out <= edge + 100_000 and data == early == late == bit,
                f"Unexpected PIO output at row {i}")
    if rerun:
        from replay import replay

        require(replay(rises, word) == observations, "Fresh emulator output differs")


def compare(archive, entry, gate_record, rerun):
    name = entry["trace"]
    source = archive.read(f"build7/{name}.csv")
    require(sha256(source).hexdigest() == gate_record["samples_sha256"] == entry["sha256"],
            f"Original Build 7 trace hash mismatch for {name}")
    gate = records(source)
    pio = records(archive.read(f"pio/{name}.csv"))
    rises = []
    observations = []
    for i, (g, p) in enumerate(zip(gate, pio)):
        frame, pulse = divmod(i, 25)
        require((int(g["frame"]), int(g["pulse"])) == (frame, pulse + 1), name)
        rise = int(Decimal(g["clock_rise_ns"]) * 1000)
        require(rise == int(p["edge_ps"]), f"Clock mismatch for {name}")
        expected = 1 - pulse % 2
        require(expected == int(g["expected"]) == int(p["expected"]), name)
        require(expected == int(g["at_100ns"]) == int(p["b7_bit_100ns"]), name)
        require(expected == int(g["late_low"]) == int(p["b7_bit_390ns"]), name)
        rises.append(rise)
        observations.append((int(p["pio_out_ps"]), expected,
                             int(p["pio_bit_100ns"]), int(p["pio_bit_390ns"])))
    check_outputs(rises, observations, 0xAAAAAA, rerun)
    require(entry["matches"] == len(gate), name)
    return tuple(rises)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--emulate", action="store_true", help="also rerun rp2040-pio-emulator")
    args = parser.parse_args()
    for file, digest in (
        ("hx.pio", "bab81c6e115de316c4768f1f0e5e92aa32a7743bf1912a2e760616d58d311c04"),
        ("hx.hex", "bd3bbd65955030d96353f608809d6f1c6e28adda136c010d598439dd748ac6e4"),
        ("checked.json", "3a7c63a45fa8f84600676b00105312e6473727486e53af914f1a407d0e58d457"),
    ):
        require(sha256((ROOT / file).read_bytes()).hexdigest() == digest, file)
    saved = json.loads((ROOT / "checked.json").read_bytes())
    with ZipFile(ROOT / "samples.zip") as archive:
        receipt = archive.read("hx711-sdf.json")
        require(sha256(receipt).hexdigest() == RECEIPT, "Build 7 timing record")
        gates = json.loads(receipt)["records"]
        names = {k for k in gates if k.endswith("-out10")}
        schedules = {}
        for entry in saved["checks"]:
            name = entry["trace"]
            schedules[name] = compare(archive, entry, gates[name], args.emulate)
        require(set(schedules) == names and len(names) == 6, "Incomplete sweep")
        require(len(set(schedules.values())) == 4, "Unexpected clock schedules")
        require(sum(map(len, schedules.values())) == saved["matched"] == 3750, "Sample count")

        control = records(archive.read("control.csv"))
        rises = schedules[CONTROL]
        require(tuple(int(r["edge_ps"]) for r in control) == rises, "Control clock")
        fields = ("pio_out_ps", "out", "pio_bit_100ns", "pio_bit_390ns")
        observed = [tuple(int(r[k]) for k in fields) for r in control]
        check_outputs(rises, observed, 0xAAAAAB, args.emulate)
        errors = [i for i, row in enumerate(observed) if row[2] != 1 - (i % 25) % 2]
        require(errors == list(range(23, 625, 25)), "Expected a mismatch on pulse 24 only")
        require(len(errors) == saved["mutant_errors"], "Control count")

    print("PASS HX711 fixed word, 3,750 paired positions and 25 expected control mismatches")
    print("PASS fresh PIO emulation" if args.emulate else "SKIP fresh PIO emulation (use --emulate)")


if __name__ == "__main__":
    main()
