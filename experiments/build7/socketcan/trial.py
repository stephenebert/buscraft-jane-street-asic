# SPDX-License-Identifier: Apache-2.0
"""Deterministic one-byte requests, bound to four pre-existing firmware images."""

from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESULTS = HERE.parents[2] / "results/build7/socketcan"
IDS = [0x223, 0x258, 0x155, 0x755, 0x554, 0x655, 0x455, 0x755, 0x155, 0x655, 0x554, 0x755]


def messages():
    seed = bytes.fromhex(json.loads((HERE / "lock.json").read_text())["seed"])
    return [(ident, sha256(seed + bytes([i])).digest()[0]) for i, ident in enumerate(IDS)]


def bindings():
    from ..can_transceiver.firmware import images

    return [
        dict(
            route=f"{route:04x}",
            words=len(image.words),
            sha256=sha256(b"".join(w.to_bytes(2, "little") for w in image.words)).hexdigest(),
        )
        for route, image in images()
    ]
