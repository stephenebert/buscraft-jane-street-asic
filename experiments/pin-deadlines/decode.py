# SPDX-License-Identifier: Apache-2.0
"""Decode both host schedules and pin changes independently of the generator."""

PS = 1_000_000  # one microsecond
LEG = 10_000  # chip output pin to reader in ps
CONTROLS = {"rtl", "gates"}


def decode(kind, events, duration):
    """Decode rising-edge requests and return host checks, OE windows and reads."""
    idle, prev = 0, -1
    rises, falls, select, release = [], [], [], []
    for t, val in events:
        assert prev < t < duration and val & ~0x34 == 0
        assert not (idle & val & 4)  # no host changes during the high phase
        if (idle ^ val) & 4:
            if val & 4:
                assert idle ^ val == 4
                rises.append((t, (val >> 4) & 1, val >> 5))
            else:
                falls.append(t)
        if (idle ^ val) & 32:
            (select if val & 32 else release).append(t)
        prev, idle = t, val
    assert idle == 0 and len(rises) == len(falls)
    assert all(t < f for (t, _, _), f in zip(rises, falls))
    assert all(f < t for f, (t, _, _) in zip(falls, rises[1:]))
    checks, windows, reads = {}, [], []
    n = len(rises)
    if kind == "jtag":
        assert n == 12 * 43
        # Exact rising-edge TMS path through Reset, Idle, IR and two DR scans.
        # Capture -> Shift precedes the first sampled bit. The last exits Shift.
        scans = "1100" + "0001" + "10" + ("100" + "00000001" + "10") * 2
        tms = "1111110" + scans
        for k in range(12):
            i = k * 43
            frame = rises[i : i + 43]
            assert "".join(str(s) for _, _, s in frame) == tms
            di = sum(b << j for j, (_, b, _) in enumerate(frame))
            x = (di >> 20) & 255
            assert di == ((2 << 11) | (x << 20))
            assert x == [0x55, 0xAA][k % 2]
            for t, _, _ in frame:
                checks[t] = None
            # IR captures 01, initial USER is zero, second DR captures the write.
            for start, width, capture in ((11, 4, 1), (20, 8, 0), (33, 8, x)):
                a = i + start
                windows.append(
                    (falls[a - 1], rises[a][0], falls[a + width - 1], rises[a + width][0])
                )
                for j in range(width):
                    launch, sample = falls[a + j - 1], rises[a + j][0]
                    assert sample - launch == PS
                    checks[sample] = (capture >> j) & 1
                    if start == 33 and j:
                        reads.append((launch, sample, x, j + 1))
            checks[falls[i + 42] + PS] = None
        # The low half is fixed. Phase offsets affect the high half.
        assert all(abs(f - t - PS) <= 20000 for (t, _, _), f in zip(rises, falls))
    else:
        assert n == 24 * 18 and len(select) == len(release) == 24
        for k, (cs, end) in enumerate(zip(select, release)):
            i = k * 18
            frame = rises[i : i + 18]
            assert cs < frame[0][0] < falls[i + 17] < end
            assert all(s == 1 for _, _, s in frame)
            di = int("".join(str(b) for _, b, _ in frame), 2)
            op, addr, data = di >> 15, (di >> 8) & 127, di & 255
            assert addr == 0x12 and op == (6 if k % 2 else 5)
            for j in range(i, i + 18):
                assert falls[j] - rises[j][0] == PS // 2
                if j != i:
                    assert abs(rises[j][0] - falls[j - 1] - PS // 2) <= 20000
                checks[falls[j]] = None
            checks[end + PS // 2] = None
            if op == 5:
                x = data
                assert x == [0x55, 0xAA][(k // 2) % 2]
                continue
            assert data == 0 and cs - release[k - 1] == 3 * PS // 2
            windows.append((rises[i + 9][0], falls[i + 9], end, end + PS // 2))
            checks[falls[i + 9]] = 0
            for j in range(8):
                launch, sample = rises[i + 10 + j][0], falls[i + 10 + j]
                checks[sample] = (x >> (7 - j)) & 1
                if j:
                    reads.append((launch, sample, x, j + 1))
    assert len(reads) == 84 and len(checks) == (528 if kind == "jtag" else 456)
    return checks, windows, reads


def measure(kind, events, pins, duration):
    checks, windows, reads = decode(kind, events, duration)
    assert pins[0][0:2] == (0, 0) and pins[-1][1] == 0
    assert all(a[0] <= b[0] for a, b in zip(pins, pins[1:]))
    changes, enable, disable = [], [], []
    level = None
    for t, oe, po in pins:
        assert 0 <= t < duration and oe in (0, 8) and 0 <= po < 256
        v = (po >> 3) & 1 if oe else None
        if level != v:
            if v is None:
                disable.append(t + LEG)
            if level is None:
                enable.append(t + LEG)
            changes.append((t + LEG, v))
            level = v
    assert len(windows) == len(enable) == len(disable)
    for (a, b, c, d), on, off in zip(windows, enable, disable):
        assert a < on <= b < c < off <= d, (a, b, c, d, on, off)
    for t, expected in checks.items():
        actual = next((v for h, v in reversed(changes) if h <= t), None)
        assert actual == expected, (kind, t, actual, expected)
    rows = []
    for launch, sample, x, bit in reads:
        (previous,) = [v for t, v in reversed(changes) if t <= launch][:1]
        assert previous == 1 - checks[sample]
        ((when, value),) = [(t, v) for t, v in changes if launch < t <= sample]
        assert value == checks[sample]
        rows.append(
            dict(
                launch=launch,
                read=sample,
                byte=x,
                index=bit,
                phase=launch % 20_000,
                direction="rise" if value else "fall",
                delay=when - launch,
            )
        )
    assert len({(r["phase"], r["direction"]) for r in rows}) == 84
    return sorted((t, int(v is not None), v) for t, v in checks.items()), rows


def extract(stimulus, edges):
    it = iter(stimulus.decode().splitlines())
    pins = [[] for _ in range(4)]
    for line in edges.decode().splitlines():
        case, t, oe, po = line.split()
        assert 0 <= int(case) < 4
        pins[int(case)].append((int(t), int(oe, 16), int(po, 16)))
    out = []
    for i in range(4):
        role, engine, count, duration = map(int, next(it).split())
        assert (role, engine) == (i // 2, (i % 2) * 3)
        kind = ["jtag", "microwire"][role]
        events = []
        for _ in range(count):
            ts, h = next(it).split()
            events.append((int(ts), int(h, 16)))
        checks, rows = measure(kind, events, pins[i], duration)
        out.append((kind, engine, checks, rows))
    assert next(it, None) is None
    return out


def check_phase_table(route, kind, e, rows, spec):
    # Search rising ticks explicitly. The routes store clock minus data delay.
    jtag = kind == "jtag"
    path = route["inputs"][e][0][2]["fall" if jtag else "rise"]
    out = route["outputs"][e][1][3]
    inside = misses = 0
    for row, forecast in zip(rows, spec["bits"]):
        a = row["launch"]
        ticks = range(a // 20_000 * 20_000 + 10_000, a + 100_000, 20_000)
        capture = next(c for c in ticks if a + LEG < c + path["sdfmix_boundary_ps"])
        data = out[row["direction"]]["sdfmix_delay_ps"]
        predicted = capture + (40_000 if jtag else 60_000) + data + LEG - a
        assert predicted == forecast["prediction"]
        phase = (a + LEG) % 20_000 - LEG
        if path["setup_ns"] * 1000 < phase < path["hold_ns"] * 1000:
            inside += 1
            misses += predicted > spec["stress"]
    return inside, misses
