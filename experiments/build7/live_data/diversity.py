# SPDX-License-Identifier: Apache-2.0
"""Count unique resolved outputs over all bytes using the separate instruction model."""

import argparse
from hashlib import sha256
import json
from tempfile import TemporaryDirectory
from pathlib import Path

from .bench import base, build, ROLES
from .trial import catalogue
from .lock import validate, OUT, read
from .verify import BUNDLE, unpack
from .model import trace, slot0


def measure(role, root):
    words, end, _ = build(role)
    mask = (1 << len(catalogue()[role]["channels"].split(","))) - 1
    phase = slot0((root / role / "0" / "rtl" / "simulation.log").read_text(), end)
    fingerprints = []
    for x in range(256):
        points = []
        for t, _, _, pads, _ in trace(words, x, end, phase):
            level = pads & mask
            if not points or points[-1][1] != level:
                points.append((t, level))
        if role == "pwm":
            # Duty has 61 possible values. The initial low also encodes how many
            # repeated subtractions ran. Check every high pulse separately.
            base.require(
                len(points) == 12
                and all(
                    points[i + 1][0] - points[i][0] == 20 * (20 + x % 61)
                    for i in range(2, 11, 2)
                )
                and all(
                    points[i + 2][0] - points[i][0] == 2000 for i in range(2, 9, 2)
                ),
                "PWM duty or period",
            )
        # Ignore idle time before the first signal, auxiliary wires and OE-only changes.
        base.require(len(points) > 1, "unchanged output")
        aligned = [(t - points[1][0], level) for t, level in points[1:]]
        fingerprints.append(
            sha256(json.dumps(aligned, separators=(",", ":")).encode()).hexdigest()
        )
    size = {"pwm": 61, "ir_rc5": 64, "stepper_motor": 8}.get(role, 256)
    collisions = [
        (i, j)
        for i in range(256)
        for j in range(i)
        if i % size != j % size and fingerprints[i] == fingerprints[j]
    ]
    return dict(
        input_values=256,
        required_classes=size,
        distinct=len(set(fingerprints)),
        cross_class_collisions=len(collisions),
        first_collision=collisions[:1],
        ordered_sha256=sha256("".join(fingerprints).encode()).hexdigest(),
    )


def run():
    validate()
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        unpack(BUNDLE, root)
        return {role: measure(role, root) for role in ROLES if (root / role).exists()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true")
    report = OUT / "diversity.json"
    result = run()
    if parser.parse_args().record:
        base.require(not report.exists(), "already recorded")
        base.save(report, result)
    base.require(result == read(report), "model sweep changed")
    print(
        "Model only:",
        len(result) * 256,
        "inputs,",
        sum(r["cross_class_collisions"] for r in result.values()),
        "collisions across distinct assigned values.",
    )
