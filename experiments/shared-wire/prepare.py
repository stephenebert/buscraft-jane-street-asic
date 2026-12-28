"""Decode the recorded low/high intervals or extract them from the original sigrok file."""

from pathlib import Path
from zipfile import ZipFile
from itertools import groupby
from hashlib import sha256

D = Path(__file__).resolve().parent / "data"


def crc(data):
    c = 0
    for x in data:
        c ^= x
        for _ in range(8):
            c = (c >> 1) ^ (0x8C if c & 1 else 0)
    return c


def raw():
    return [
        tuple(map(int, line.split()))
        for line in (D / "train.txt").read_text().splitlines()
    ]


def from_capture(f):
    assert (
        sha256(f.read_bytes()).hexdigest()
        == "8f9c7fe5e016e157974631f9ee41abdb2d368c99ed67d22da3c90f2639f2a2b4"
    )
    with ZipFile(f) as z:
        assert b"samplerate=1 MHz" in z.read("metadata") and b"unitsize=1" in z.read(
            "metadata"
        )
        src = z.read("logic-1-1") + z.read("logic-1-2")
    assert len(src) == 2000000
    i = 0
    edges = []
    for k, group in groupby(x & 1 for x in src):
        w = sum(1 for _ in group)
        if k == 0:
            edges.append((i, w))
        i += w
    assert edges[0][0] == 100000 and edges[404][0] == 131323
    assert [j for j, (s, w) in enumerate(edges[:405]) if w > 400] == [0, 202, 404]
    # Exact inter-edge intervals on DQ, end at last high sample before third reset.
    return [(w, edges[i + 1][0] - s - w) for i, (s, w) in enumerate(edges[:404])]


def split(trace):
    assert len(trace) == 404
    found = []
    triples = []
    for pos in (0, 202):
        sub = trace[pos : pos + 202]
        assert 480 <= sub[0][0] <= 600 and 60 <= sub[1][0] <= 240
        bits = [int(w < 15) for w, g in sub[2:]]
        assert bits[:8] == [0] * 4 + [1] * 4
        rows = list(zip(*[iter(bits[8:])] * 3))
        value = sum(c << j for j, (a, b, c) in enumerate(rows))
        assert crc(value.to_bytes(8, "little")) == 0
        triples.append(rows)
        found.append(value)
    assert len(set(found)) == 2
    for i, rows in enumerate(triples):
        pool = found
        for j, (a, b, c) in enumerate(rows):
            bits = {x >> j & 1 for x in pool}
            assert (a, b) == (int(0 not in bits), int(1 not in bits)) and c in bits
            pool = [x for x in pool if x >> j & 1 == c]
        assert pool == [found[i]]
    return found, triples


def test_pair():
    # Unrelated synthetic control, same family, different unique long common prefix.
    pair = []
    for s in ("284632c7803f5d", "284632c7803fdd"):
        x = bytes.fromhex(s)
        pair.append(int.from_bytes(x + bytes([crc(x)]), "little"))
    out = []
    for chosen in pair[::-1]:
        pool = pair
        out.extend([(490, 28), (117, 341)] + [(61, 10)] * 4 + [(7, 64)] * 4)
        for j in range(64):
            bits = {x >> j & 1 for x in pool}
            c = chosen >> j & 1
            for val in [int(0 not in bits), int(1 not in bits), c]:
                low = 6 if val else 58
                out.append((low, 73 - low))
            pool = [x for x in pool if x >> j & 1 == c]
    return out


def as_text(tr):
    return "".join("%d %d\n" % pair for pair in tr)
