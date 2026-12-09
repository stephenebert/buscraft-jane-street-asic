# SPDX-License-Identifier: Apache-2.0
"""Check the decoder path using actual MDIO recordings and deliberately bad copies."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json

from .inventory import HERE, collect
from .runner import decode, inventory, project, read_csv

CAPTURES = HERE.parents[3] / "results/build7/blind"
PINS = {"mdc": 0, "mdio": 1}


def probe(name):
    spec = inventory()[name]
    channels = {key: i for i, key in enumerate(spec["required"] + spec["one_of"][:1])}
    rows = [(i * 1000, 0, 0, state, 255) for i, state in enumerate([0, 255, 0, 255, 255])]
    try:
        decode(rows, name, channels)
    except ValueError as error:
        if str(error) != "the selected decoder produced no annotations":
            raise
    # A launch test uses arbitrary transitions, so a silent decoder is normal.
    return name


def frames(rows):
    return decode(rows, "mdio", PINS, annotations="decode")


def expected(first, second):
    answers = []
    for index, value in enumerate([first, second, "0000", "FFFF"]):
        answers.append(f"WRITE: {value} PHYAD: 01 REGAD: 16")
        if index == 0:
            answers.append("READ:  FFFF PHYAD: 02 REGAD: 16 ERROR")
        answers.append(f"READ:  {value} PHYAD: 01 REGAD: 16")
    return [dict(start_ns=1700 + 65000 * i, end_ns=65700 + 65000 * i,
                 decoder="mdio", text=s) for i, s in enumerate(answers)]


def pilot():
    if collect() != inventory():
        raise ValueError("installed decoder inventory or code hashes differ")
    eligible = [name for name, item in inventory().items() if item["status"] == "eligible"]
    with ThreadPoolExecutor(3) as pool:
        started = list(pool.map(probe, eligible))
    if len(started) != 49:
        raise ValueError("unexpected number of decoder roles")
    swim = [(0, 0, 0, 2, 2), (20000, 0, 0, 0, 2), (30600, 0, 0, 2, 2),
            (66600, 0, 0, 2, 2)]
    if decode(swim, "swim", {"swim": 1}) != [
            dict(start_ns=20000, end_ns=30600, decoder="swim", text="synchronization frame")]:
        raise ValueError("native session sample rate")
    records = {}
    for case, words in [("mdio", ("EDC6", "C6ED")), ("mdio-alt", ("FA94", "94FA"))]:
        reference = expected(*words)
        hashes = {}
        for model in ("rtl", "gates"):
            source = CAPTURES / case / model / "pins.csv"
            hashes[model] = sha256(source.read_bytes()).hexdigest()
            rows = read_csv(source)
            if frames(rows) != reference:
                raise ValueError(f"{case}/{model} differs from expected transactions")
            # Change only the public response sampled on the first data clock.
            changed = [(ns, host, drive, pads ^ (2 if ns == 179700 else 0), oe)
                       for ns, host, drive, pads, oe in rows]
            bad = frames(changed)
            wrong = f"READ:  {int(words[0], 16) ^ 0x8000:04X} PHYAD: 01 REGAD: 16"
            if len(bad) != 9 or bad[2]["text"] != wrong or bad[:2] + bad[3:] != reference[:2] + reference[3:]:
                raise ValueError("mutation did not change precisely the requested payload bit")
        records[case] = dict(trace_sha256=hashes, annotations=reference, altered_read=wrong)
    try:
        project([(0, 0, 0, 0, 0), (19, 0, 0, 1, 0), (80, 0, 0, 1, 0)], [0])
    except ValueError as error:
        if "collide" not in str(error):
            raise
    else:
        raise ValueError("accepted colliding samples")
    return dict(launch_checks=len(started), synthetic_swim_sync=True,
                collision_rejected=True, captures=records, altered_recordings_detected=4)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    data = pilot()
    record = HERE / "pilot.json"
    if args.write:
        record.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    elif json.loads(record.read_text()) != data:
        raise SystemExit("decoder pilot differs from the retained observations")
    print("49 decoder launch checks, four nine-frame MDIO recordings, four altered reads detected")


if __name__ == "__main__":
    main()
