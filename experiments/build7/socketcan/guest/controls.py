# SPDX-License-Identifier: Apache-2.0
"""Inject failures in memory and require rejection by the guest checker."""
import argparse
from copy import deepcopy
import json
from pathlib import Path

from .check import audit, check, provenance


def controls(root):
    root = Path(root)
    check(root)
    path = root / "guest.log"
    if not path.exists():
        path = root / "guest.txt"
    lines = path.read_text().splitlines()
    stream = json.loads((root / "stream.json").read_text())
    meta = json.loads((root / "guest-build.json").read_text())
    rx = next(i for i, s in enumerate(lines) if s.startswith("CANDUMP "))
    altered = deepcopy(stream)
    altered[0]["serial"] = altered[0]["serial"].rstrip("\r")
    binary = deepcopy(meta)
    binary["guest"][1] = "0" * 64 + "  bin/cansend"
    trials = {
        "echo": (lines[:rx] + [lines[rx].replace(" RX ", " TX ")] + lines[rx + 1:], stream, meta),
        "duplicate": (lines[:rx] + lines[rx:rx + 1] + lines[rx:], stream, meta),
        "missing": (lines[:rx] + lines[rx + 1:], stream, meta),
        "wrong counter": ([s.replace("tx=12 rx=11", "tx=12 rx=12") for s in lines], stream, meta),
        "missing terminator": (lines, altered, meta),
        "cansend digest": (lines, stream, binary),
    }
    for name, (rows, entries, record) in trials.items():
        try:
            provenance(record)
            audit("\n".join(rows), entries)
        except ValueError:
            continue
        raise ValueError("accepted control " + name)
    return list(trials)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    print("Rejected:", ", ".join(controls(parser.parse_args().trace)))
