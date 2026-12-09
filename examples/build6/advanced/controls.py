# SPDX-License-Identifier: Apache-2.0
"""Mutate copies of a good three-bus capture to exercise the independent checks."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from examples.build6.advanced.decode import check, expand


def alter(signals, pin, start, stop):
    # Invert a device-driven low to a release or vice versa. The host is idle
    # on that wire, so both the resolved pad and the output enable must change.
    host, pins, oe = signals
    for t in range(start, stop):
        if not (host[t] & (1 << pin)):
            raise ValueError("host still drives this bit")
        pins[t] ^= 1 << pin
        oe[t] ^= 1 << pin


def delay_can(signals):
    # Keep valid CAN traffic but move its ACK beyond the complete SMBus reply.
    for data in signals:
        for t in reversed(range(150_000)):
            data[t] = (data[t] & 0xE0) | (data[max(t - 20_000, 0)] & 0x1F)


def save(path, signals):
    with path.open("w") as f:
        print("cycle,host,pins,oe", file=f)
        previous = None
        for i, row in enumerate(zip(*signals)):
            if previous != row:
                print(f"{i},{row[0]:02x},{row[1]:02x},{row[2]:02x}", file=f)
                previous = row
        print(f"{i+1},{row[0]:02x},{row[1]:02x},{row[2]:02x}", file=f)


def controls(path):
    check(path)
    original = expand(path)
    # Cycle positions refer to the fixed stimulus used by this fixture.
    mutations = {
        "lost CAN ACK": (lambda s: alter(s, 0, 75_856, 76_149), "CAN ACK decision"),
        "spurious CAN ACK": (lambda s: alter(s, 0, 225_860, 226_140), "CAN ACK decision"),
        "wrong LIN checksum": (lambda s: alter(s, 5, 117_968, 120_051), "LIN enhanced checksum"),
        "LIN reply to bad PID": (lambda s: alter(s, 5, 226_000, 228_083), "LIN answered bad parity"),
        "wrong SMBus reply": (lambda s: alter(s, 7, 75_800, 76_150), "SMBus Process Call result"),
        "SMBus accepted bad command": (lambda s: alter(s, 7, 213_950, 214_310), "SMBus ACK"),
        "valid but nonoverlapping": (delay_can, "dominant output overlap"),
    }
    detected = {}
    with TemporaryDirectory() as tmp:
        edited = Path(tmp) / "mutated.csv"
        for name, (mutate, reason) in mutations.items():
            signals = [column.copy() for column in original]
            mutate(signals)
            save(edited, signals)
            try:
                check(edited)
            except ValueError as error:
                if reason not in str(error):
                    raise
                detected[name] = str(error)
            else:
                raise ValueError(f"decoder accepted {name}")
    return detected


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording", type=Path)
    print(json.dumps(controls(parser.parse_args().recording), indent=2))
