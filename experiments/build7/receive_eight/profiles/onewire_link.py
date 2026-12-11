"""Standard-speed DS18B20 scratchpad master and independent pin scorer."""
from copy import deepcopy
from bisect import bisect_left
from .native_peer import Peer, bits
from .native_trace_support import PinTrace, controls, ideal_trace

CLOCKS_US = 50


def crc8(data):
    value = 0
    for byte in data:
        value ^= byte
        for _ in range(8):
            value = (value >> 1) ^ (0x8c if value & 1 else 0)
    return value


def scratch(th):
    prefix = [0x50, 0x05, th, 0, 0x7f, 0xff, 0x0c, 0x10]
    return prefix + [crc8(prefix)]


def make(values, phase):
    peer = Peer()
    peer.wait(phase)
    resets, response_slots, expected = [], [], []

    def pulse(low, total):
        peer.hold(low * CLOCKS_US, 254, 1)
        peer.hold((total - low) * CLOCKS_US, 255, 0)

    def reset():
        resets.append(peer.cycle + 480 * CLOCKS_US)
        pulse(480, 980)

    def send(byte):
        for bit in bits(byte, 8, lsb=True):
            pulse(6 if bit else 60, 70)

    for index, x in enumerate(values):
        reset()
        send(0xcc)
        send(0x4e)
        if index != 2:
            for byte in (x, 0, 0x7f):
                send(byte)
            old = x
        # In case 3 this reset aborts the write before TH bit zero.
        reset()
        send(0xcc)
        send(0xbe)
        window = []
        for _ in range(72):
            window.append(peer.cycle)
            pulse(6, 70)
        response_slots.append(window)
        expected.append(scratch(old))
        peer.wait(100 * CLOCKS_US)
    return peer.finish(100 * CLOCKS_US), dict(values=list(values), phase=phase,
        resets=resets, slots=response_slots, expected=expected)


def low_pulses(rows):
    pulses = []
    start = None
    for t, _, _, _, oe, out in rows:
        if oe & out & 1:
            raise ValueError(f"active high on open-drain DQ at {t} ns")
        if oe & 1 and start is None:
            start = t
        if not (oe & 1) and start is not None:
            pulses.append((start, t))
            start = None
    if start is not None:
        raise ValueError("device still pulls DQ at the end")
    return pulses


def check(rows, meta):
    points, schedule = make(meta["values"], meta["phase"])
    trace = PinTrace(rows, points, 1)
    # Independently parse only the master's captured low pulses. Durations tell
    # reset from data and zero from one; later read initiations all encode one.
    incoming = []
    start = None
    for ns, host, drive, _, _, _ in rows:
        if drive & 1:
            if host & 1:
                raise ValueError("1-Wire peer drove a high level")
            if start is None:
                start = ns
        elif start is not None:
            width, start = ns-start, None
            if width == 480_000:
                incoming.append([])
            elif incoming and width in (6_000, 60_000):
                incoming[-1].append(int(width == 6_000))
            else:
                raise ValueError(f"unexpected master low time {width} ns")
    if len(incoming) != 8:
        raise ValueError("wrong number of 1-Wire reset transactions")
    for index, x in enumerate(meta["values"]):
        def decoded(stream):
            if len(stream) % 8:
                raise ValueError("non-byte incoming word")
            return [sum(bit << j for j,bit in enumerate(stream[k:k+8]))
                    for k in range(0, len(stream), 8)]
        expected_write = [0xcc, 0x4e] if index == 2 else [0xcc, 0x4e, x, 0, 0x7f]
        if decoded(incoming[2*index]) != expected_write:
            raise ValueError("wire WRITE commands did not carry the expected values")
        if decoded(incoming[2*index+1]) != [0xcc,0xbe]+[255]*9:
            raise ValueError("wire READ command or strobe count differs")
    pulses = low_pulses(rows)
    starts = [a for a, b in pulses]
    claimed = set()

    def in_window(a, b):
        start, stop = bisect_left(starts, a), bisect_left(starts, b)
        for i in range(start, stop):
            if pulses[i][1] > b:
                raise ValueError("low pulse extends beyond its slot")
            claimed.add(i)
        return pulses[start:stop]

    for release in schedule["resets"]:
        t = 20 * release
        hits = in_window(t, t + 480_000)
        if len(hits) != 1:
            raise ValueError(f"expected one presence pulse after reset at {t} ns, got {hits}")
        a, b = hits[0]
        if not (15_000 <= a-t <= 60_000 and 60_000 <= b-a <= 240_000):
            raise ValueError(f"invalid presence interval {(a-t, b-a)} ns")

    results = []
    for i, slots in enumerate(schedule["slots"]):
        received = []
        for cycle in slots:
            t = 20 * cycle
            hits = in_window(t + 6_000, t + 69_000)
            bit = trace.state(t + 14_000)[3] & 1
            if (bit == 1 and hits) or (bit == 0 and (
                    len(hits) != 1 or hits[0][0] > t+14_000 or hits[0][1] <= t+14_000)):
                raise ValueError(f"inconsistent read slot at {t} ns")
            received.append(bit)
        data = [sum(bit << j for j, bit in enumerate(received[k:k+8]))
                for k in range(0, 72, 8)]
        if crc8(data[:-1]) != data[-1] or data != meta["expected"][i]:
            raise ValueError(f"scratchpad {i+1} yielded {bytes(data).hex()}")
        results.append(bytes(data).hex())
    if len(claimed) != len(pulses):
        raise ValueError("unexpected DQ response outside reset and read windows")
    return dict(presence_pulses=len(schedule["resets"]), scratchpads=results,
                invalid_write_kept_previous=results[1] == results[2])


def wrong(meta):
    changed = deepcopy(meta)
    changed["expected"][0] = scratch(meta["expected"][0][2] ^ 1)
    return changed


def selftest():
    points, meta = make([0x18, 0xe5, 0x6a, 0x49], 311)
    changes = []
    for cycle in meta["resets"]:
        changes.extend([(20*cycle+25_000, 0, 1), (20*cycle+125_000, 0, 0)])
    for slots, data in zip(meta["slots"], meta["expected"]):
        stream = [b for d in data for b in bits(d, 8, lsb=True)]
        for cycle, bit in zip(slots, stream):
            if not bit:
                changes.extend([(20*cycle+8_000, 0, 1), (20*cycle+55_000, 0, 0)])
    rows = ideal_trace(points, changes)
    controls(check, rows, meta, wrong)
    return check(rows, meta)


if __name__ == "__main__":
    print(selftest())
