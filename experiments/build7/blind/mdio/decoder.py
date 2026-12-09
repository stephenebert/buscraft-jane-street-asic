# SPDX-License-Identifier: Apache-2.0
"""Independently decode Clause 22 management transactions at rising MDC edges."""


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def integer(bits):
    result = 0
    for bit in bits:
        result = (result << 1) | bit
    return result


def target(row):
    return (row[3] >> 1) & 1 if row[4] & 2 else None


def check(rows, seed):
    rising = []
    transitions = []
    for i, row in enumerate(rows):
        ns, host, drive, pads, oe = row
        require(drive in (1, 3) and oe in (0, 2) and not (oe & drive), "ownership")
        require(not ((host ^ pads) & ~oe), "released wires")
        require(drive == 3 or host & 2, "missing MDIO pull-up")
        if i and (rows[i-1][3] ^ pads) & 1:
            if pads & 1:
                rising.append(row)
            elif rising:
                require(ns - rising[-1][0] == 500, "MDC high time")
        if i and target(row) != target(rows[i-1]):
            transitions.append((ns, target(row)))

    require(rows[0][4] == rows[-1][4] == 0, "idle output enabled")
    require(len(rising) == 9 * 65, "missing clock or frame")
    require(all(b[0]-a[0] == 1000 for a, b in zip(rising, rising[1:])), "MDC period")
    writes, reads, wrong_phy = [], [], []
    saved = None
    expected = []
    for n in range(9):
        frame = rising[n*65:(n+1)*65]
        bits = [(r[3] >> 1) & 1 for r in frame]
        require(all(bits[:32]) and bits[32:34] == [0, 1], "preamble or start")
        op, phy, reg = integer(bits[34:36]), integer(bits[36:41]), integer(bits[41:46])
        require(op in (1, 2) and reg == 16, "operation or register")
        controlled = 64 if op == 1 else 46
        require(all(r[2] == (3 if i < controlled else 1) for i, r in enumerate(frame)),
                "station direction")
        states = [None] * 65
        if op == 1:
            require(phy == 1 and bits[46:48] == [1, 0], "write header")
            saved = integer(bits[48:64])
            writes.append(saved)
        elif phy == 2:
            wrong_phy.append(n)
            require(all(bits[46:]), "unexpected PHY 2 reply")
        else:
            require(phy == 1 and saved is not None, "uninitialized or unexpected read")
            require(bits[46:48] == [1, 0], "turnaround must be Z then 0")
            received = integer(bits[48:64])
            require(received == saved, f"read {received:04X} after write {saved:04X}")
            reads.append(received)
            states[47:64] = bits[47:64]
        require([target(r) for r in frame] == states, "target drive window")
        for j in range(1, 65):
            if states[j] != states[j-1]:
                expected.append((frame[j-1][0], states[j]))

    a = 256 * seed[1] + seed[2]
    b = 256 * seed[2] + seed[1]
    require(writes == [a, b if a != b else b ^ 1, 0, 65535], "write coverage")
    require(wrong_phy == [1] and reads == writes, "negative case and recovery")
    require(integer([(r[3] >> 1) & 1 for r in rising[2*65+34:2*65+41]]) == 0x41,
            "expected PHY 1 read immediately after PHY 2")
    require(len(transitions) == len(expected), "extra or missing output change")
    delays = []
    for (ns, level), (rise, required) in zip(transitions, expected):
        require(level == required and 0 < ns - rise < 500, "late or wrong launch")
        delays.append(ns - rise)
    return {"frames": 9, "mdc_period_ns": 1000, "preamble_bits": 32,
            "writes": [f"{x:04X}" for x in writes], "reads": [f"{x:04X}" for x in reads],
            "phy2_silent": len(wrong_phy), "immediate_recovery": True,
            "turnarounds_z0": len(reads), "observed_output_changes": len(delays),
            "min_launch_ns": min(delays), "max_launch_ns": max(delays),
            "min_setup_to_next_rise_ns": 1000 - max(delays)}


def corrupt(rows):
    # Invert the first returned payload sample, leaving host and directions intact.
    samples = 0
    for i, (ns, host, drive, pads, oe) in enumerate(rows):
        if i and oe == 2 and pads & 1 and not rows[i-1][3] & 1:
            samples += 1
            if samples == 2:
                rows[i] = (ns, host, drive, pads ^ 2, oe)
                return rows
    raise ValueError("no reply to corrupt")
