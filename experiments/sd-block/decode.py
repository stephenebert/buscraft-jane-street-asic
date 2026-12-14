# SPDX-License-Identifier: Apache-2.0
"""Check the entire host stimulus, MISO ownership and every sampled bit."""

from bisect import bisect_right
from hashlib import sha256


def require(valid, detail):
    if not valid:
        raise ValueError(detail)


def spi_trace(trace, frames, half=1_250_000):
    events = []
    last = -1
    for row in trace.splitlines():
        stamp, pins = row.split()
        t = int(stamp)
        require(
            t >= last and len(pins) == 5 and set(pins) <= set(b"01"),
            "unknown or unordered pin",
        )
        v = tuple(c - 48 for c in pins)
        if t == last:
            events[-1] = (t, v)
        else:
            events.append((t, v))
        last = t

    # Derive every host transition from the transaction plan, independently
    # of the SystemVerilog fixture. Times are relative to the first idle row.
    plan = [(0, (1, 0, 1))]
    edges = []
    t = 0
    for payload, _ in frames:
        t += 4 * half
        samples = []
        for byte in payload:
            for b in reversed(range(8)):
                bit = (byte >> b) & 1
                plan.extend(((t, (0, 0, bit)), (t + half, (0, 1, bit))))
                samples.append(t + half)
                t += 2 * half
        edges.append(samples)
        plan.append((t, (0, 0, bit)))
        plan.append((t + half, (1, 0, 1)))
        t += 2 * half
        for _ in range(8):
            plan.extend(((t + half, (1, 1, 1)), (t + 2 * half, (1, 0, 1))))
            t += 2 * half
    host, drive, data = [], [], []
    last_fall = -1
    for time, (cs, clk, mo, mi, oe) in events:
        if host and host[-1][1][1] and not clk:
            last_fall = time
        if data and data[-1][1] != mi:
            require(not clk, "MISO changed while SCK was high")
            require(data[-1][0] < last_fall, "two MISO changes during one low phase")
        for line, val in [(host, (cs, clk, mo)), (drive, oe), (data, mi)]:
            if not line or line[-1][1] != val:
                line.append((time, val))
        require(oe or mi, "undriven MISO is not pulled high")
        require(not cs or not oe, "selected another device while driving")
    # The fixture closes the trace at the last deselected falling edge.
    # The last recorded sample is the preceding idle rising edge.
    require(plan[:-1] == host, "wrong request, SPI clock, selection or idle clocks")
    require(
        len(drive) == 1 + 2 * len(frames) and drive[0] == (0, 0),
        "extra enable transition",
    )
    require(data[0] == (0, 1), "MISO idle")
    changes = sorted(set(t for t, v in data[1:] + drive[1:]))
    setup = []
    hold = []
    reads = []
    for k, ((tx, rx), sample) in enumerate(zip(frames, edges)):
        enable, release = drive[1 + 2 * k : 3 + 2 * k]
        require(
            sample[47] + half <= enable[0] < sample[48]
            and sample[-1] + half <= release[0] < sample[-1] + 2 * half,
            "wrong MISO window",
        )
        bits = []
        for pos, tick in enumerate(sample):
            bits.append(data[bisect_right(data, (tick, 1)) - 1][1])
            if pos >= 48:
                j = bisect_right(changes, tick)
                setup.append(tick - changes[j - 1])
                hold.append(changes[j] - tick)
        raw = bytes(
            sum(bits[i + j] << (7 - j) for j in range(8))
            for i in range(0, len(bits), 8)
        )
        require(len(raw) == len(rx) + 6, "wrong reply length")
        for j, (seen, expected) in enumerate(zip(raw, b"\xff" * 6 + rx)):
            require(
                seen == expected,
                f"frame {k} byte {j}: read {seen:02x}, expected {expected:02x}",
            )
        if tx[0] == 0x51 and len(raw) > 8:
            block = raw[10:-2]
            require(len(block) == 512, "wrong sector length")
            reads.append(dict(sha256=sha256(block).hexdigest(), crc=raw[-2:].hex()))
    require(min(setup + hold) > 0, "signal changed on sample edge")
    return dict(
        frames=len(frames), readbacks=reads, setup_ps=min(setup), hold_ps=min(hold)
    )
