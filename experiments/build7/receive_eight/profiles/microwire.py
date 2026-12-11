"""Independent 93xx46A x8 controller peer and pin-only readback checker."""
from bisect import bisect_right
from copy import deepcopy


def _bits(value, count):
    return [(value >> n) & 1 for n in reversed(range(count))]


def make(values, phase):
    events = [(0, 0xf8, 7)]
    now = phase
    def level(at, cs, ck, di):
        pins = 0xf8 | cs | (ck << 1) | (di << 2)
        if pins != events[-1][1]:
            events.append((at, pins, 7))
    def transact(bits):
        nonlocal now
        level(now, 1, 0, bits[0])
        for bit in bits:
            level(now, 1, 0, bit)
            level(now + 25, 1, 1, bit)
            now += 50
        level(now, 1, 0, bits[-1])
        now += 10
        level(now, 0, 0, 0)
    stored = 0
    reads = []
    for i, x in enumerate(values):
        data = _bits(x, 8)
        transact([1, 0, 1] + _bits(0x12, 7) + (data[:4] if i == 2 else data))
        if i != 2:
            stored = x
        now += 500_000    # 10 ms write-cycle allowance at 50 MHz
        transact([1, 1, 0] + _bits(0x12, 7) + [0]*8)
        reads.append(stored)
        now += 250
    events.append((now, *events[-1][1:]))
    return events, {"values": list(values), "readback": reads}


def wrong(meta):
    result = deepcopy(meta)
    result["readback"][1] ^= 0x01
    return result


def check(rows, meta):
    # Recover selects and rising clock events from the client's actual pads.
    frames, current = [], None
    times = [r[0] for r in rows]
    before = 0
    for ns,h,d,pads,oe,out in rows:
        if d != 7 or oe & 0xf7 or d & oe or ((pads ^ out) & oe) or ((pads ^ h) & ~oe):
            raise ValueError(f"invalid pad ownership or resolution at {ns} ns")
        if pads & 1 and not before & 1:
            if current is not None:
                raise ValueError("nested chip select")
            current = {"rise": [], "input": []}
        if pads & 1 and pads & 2 and not before & 2:
            current["rise"].append(ns)
            current["input"].append((pads >> 2) & 1)
        if before & 1 and not pads & 1:
            current["end"] = ns
            frames.append(current)
            current = None
        before = pads
    if current is not None or len(frames) != 8:
        raise ValueError(f"expected 8 completed chip-select assertions, saw {len(frames)}")
    reads, intervals = [], []
    def state(t):
        return rows[bisect_right(times, t)-1]
    def word(bits):
        return int("".join(str(bit) for bit in bits), 2)
    for i, packet in enumerate(frames):
        payload = packet["input"]
        if len(payload) < 10 or payload[0] != 1 or word(payload[3:10]) != 0x12:
            raise ValueError(f"invalid start/address in transaction {i}")
        op = word(payload[1:3])
        if i % 2 == 0:
            required = 4 if i == 4 else 8
            if op != 1 or len(payload) != 10+required or word(payload[10:]) != meta["values"][i//2] >> (8-required):
                raise ValueError(f"invalid peer WRITE in transaction {i}")
            continue
        if op != 2 or len(payload) != 18:
            raise ValueError(f"invalid peer READ in transaction {i}")
        rises = packet["rise"][9:]
        intervals.append((rises[0], packet["end"]+300))
        decoded = []
        for edge in rises:       # address A0 -> dummy, next eight edges -> D7 .. D0
            lo, hi = edge+400, edge+620
            probes = [state(lo), *rows[bisect_right(times,lo):bisect_right(times,hi)]]
            levels = {int(bool(r[3] & 8)) for r in probes}
            if len(levels) != 1 or any(not r[4] & 8 for r in probes):
                raise ValueError(f"DO released or unstable at read {i//2 + 1}, {lo}..{hi} ns")
            decoded.append(levels.pop())
        if decoded[0] or word(decoded[1:]) != meta["readback"][i//2]:
            raise ValueError(f"read {i//2+1} gave dummy={decoded[0]} data={word(decoded[1:]):02x}, expected 0 and {meta['readback'][i//2]:02x}")
        reads.append(word(decoded[1:]))
    # Check the entire interval, even when no transitions occurred at its boundaries.
    for j,row in enumerate(rows):
        if not row[4] & 8:
            continue
        end = times[j+1] if j+1 < len(rows) else row[0]
        if not any(lo <= row[0] <= end <= hi for lo,hi in intervals):
            raise ValueError(f"DO driven outside read turnaround at {row[0]} ns")
    return {"source":"pin-only 93xx46A transaction parser","transactions":8,"readback":reads,
            "invalid_write_data_bits":4,"recovered":True}
