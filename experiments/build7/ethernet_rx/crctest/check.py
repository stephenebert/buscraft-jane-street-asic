import collections
import random
import zlib
import crc
import sys
from experiments.build7.blind.run import ROOT

sys.path.insert(0, str(ROOT / "test" / "build7_reference"))
from model import Engine

if not __debug__:
    raise RuntimeError("Checks require assertions")


def run(first_slot, cases):
    program = crc.build()
    e = Engine(dict(enumerate(program)))
    counts = collections.Counter()
    mem = [0] * 512
    previous, older = 15, 15
    t = first_slot

    def tick(ready):
        nonlocal previous, older, t
        inp = (e.pins & 14) | ready
        e.step(older, t % 4 == 1, mem, counts)
        previous, older = inp, previous
        t += 1
        assert not e.fault

    for i in range(10):
        tick(0)
    times = []
    for frame in cases:
        mem[:64] = [0xAC00 | n for n in frame]
        start = t
        trace = []
        for i in range(60000):
            tick(1)
            trace.append(e.pins)
            if e.pins & 8:
                break
        assert e.pins & 8
        elapsed = t - start
        times.append(elapsed)
        expected = zlib.crc32(frame) ^ 0xFFFFFFFF
        got = sum((mem[crc.STATE + i] & 255) << (8 * i) for i in range(4))
        assert got == expected, (hex(got), hex(expected))
        assert bool(e.pins & 4) == (expected == crc.RESIDUE)
        assert mem[:64] == [0xAC00 | n for n in frame]
        edges = [i for i, v in enumerate(trace) if (v & 12) == 4 and not trace[i - 1] & 4]
        decoded = bytes(
            sum(((trace[i + 3 + 4 * j] >> 1) & 1) << j for j in range(8)) for i in edges
        )
        assert decoded == frame
        for i in range(12):
            tick(1)
            assert e.pins & 8
        for i in range(10):
            tick(0)
        assert e.pins == 0
    print(
        "words",
        len(program),
        "phase",
        first_slot,
        "cases",
        len(cases),
        "cycles",
        min(times),
        max(times),
        flush=True,
    )


r = random.Random(7)
cases = [bytes(64), bytes([255]) * 64]
for i in range(8):
    body = r.randbytes(60)
    fcs = zlib.crc32(body).to_bytes(4, "little")
    cases.append(body + fcs)
    bad = bytearray(body + fcs)
    bad[r.randrange(64)] ^= 1 << r.randrange(8)
    cases.append(bytes(bad))
for phase in range(4):
    run(phase, cases)
