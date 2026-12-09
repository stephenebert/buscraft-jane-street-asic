# SPDX-License-Identifier: Apache-2.0
"""Digital Manchester stimulus. Rate is the transmitter offset in ppm."""

from dataclasses import asdict, dataclass
import random
import zlib


@dataclass(frozen=True)
class Trial:
    seed: int
    phase: int = 3000
    ppm: int = 0
    jitter: int = 0
    damage: str = "none"


def frame(t):
    rng = random.Random(t.seed)
    header = bytes.fromhex("ffffffffffff02000000000188b5")
    payload = rng.randbytes(46)
    body = header + payload
    data = bytearray(body + zlib.crc32(body).to_bytes(4, "little"))
    if t.damage == "payload":
        data[29] ^= 8
    elif t.damage == "fcs":
        data[63] ^= 128
    elif t.damage not in ("none", "delimiter"):
        raise ValueError(t.damage)
    delimiter = 0x95 if t.damage == "delimiter" else 0xD5
    return b"\x55" * 7 + bytes([delimiter]) + data


def signal(t):
    rng = random.Random(t.seed ^ 0xAB7210)
    data = frame(t)
    at = 0
    level = 0
    edges = []
    for byte in data:
        for i in range(8):
            bit = (byte >> i) & 1
            for value in [bit ^ 1, bit]:
                if value != level:
                    offset = rng.randint(-t.jitter, t.jitter) if t.jitter else 0
                    edges.append((round(at * 50_000_000_000 / (1_000_000 + t.ppm)) + offset, value))
                    level = value
                at += 1
    if level:
        edges.append((round(at * 50_000_000_000 / (1_000_000 + t.ppm)), 0))
    assert all(a[0] < b[0] for a, b in zip(edges, edges[1:]))
    return edges


def batch(trials, spacing, tie_shift=0):
    assert spacing % 80_000 == 0
    edges, specs = [], []
    for j, t in enumerate(trials):
        start = spacing * j + 2_000_000 + t.phase
        edges.extend((start + dt, v) for dt, v in signal(t))
        specs.append(dict(**asdict(t), start=start, packet=frame(t).hex()))
    if tie_shift:
        assert tie_shift in (-1, 1)
        edges = [(at + tie_shift if at % 20_000 == 10_000 else at, value) for at, value in edges]
    edges.append((spacing * len(trials), 0))
    return edges, specs
