# SPDX-License-Identifier: Apache-2.0
"""Decode saved wire states first, then compare with the adapter and study plan.

No firmware, assembler or controller decoder imports. Run on one or more
<driver>-<errno> case directories, or call verify(folder) from the report.
"""

import csv
import json
from pathlib import Path
from typing import NamedTuple


class Pin(NamedTuple):
    ns: int
    host: int
    drive: int
    pads: int
    oe: int


SDA, SCL, MARK, LAST, ALARM = 1, 2, 4, 8, 16
# Address, temperature command, read length, baseline, changed, wrong.
PROFILES = {
    "lm75": (0x48, "00", 2, 24, 28, 31),
    "lm73": (0x48, "00", 2, 12, 14, 16),
    "lm77": (0x48, "00", 2, 1, 2, 3),
    "lm92": (0x48, "00", 2, 12, 14, 16),
    "tmp103": (0x48, "00", 1, 24, 28, 31),
    "tmp108": (0x48, "00", 2, 24, 28, 31),
    "ad7414": (0x48, "00", 2, 24, 28, 31),
    "max1619": (0x4C, "00", 1, 24, 28, 31),
    "ds1621": (0x48, "aa", 2, 24, 28, 31),
    "sht21": (0x40, "e3", 2, 0x61, 0x68, 0x70),
    "sht4x": (0x44, "", 6, 0x61, 0x68, 0x70),
}
FAULTS = {2: "stale", 4: "wrong", 6: "zero", 8: "nack", 10: "late", 12: "crc"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def temp_crc(high):
    """Polynomial long division of a two-byte sample with initial remainder FF."""
    bits = (high ^ 0xFF) << 16
    for i in range(15, -1, -1):
        if bits & (0x100 << i):
            bits ^= 0x131 << i
    return bits


def expected(profile, phase):
    _, _, n, baseline, changed, wrong = profile
    if phase == 8:
        return None
    high = {1: baseline, 2: baseline, 4: wrong, 6: 0, 10: 128 | (changed >> 1)}.get(phase, changed)
    if n == 6:
        # A slipped bit affects only the first byte. CRC is for the unslipped word.
        crc = temp_crc(changed if phase == 10 else high) ^ int(phase == 12)
        return bytes([high, 0, crc, 0x90, 0, temp_crc(0x90)]).hex()
    return bytes([high, 0][:n]).hex()


def decode(path):
    """Group START ... Sr ... STOP from SDA edges while SCL stays high."""
    with path.open() as f:
        rows = csv.reader(f)
        require(next(rows) == ["ns", "host", "drive", "pads", "oe"], "CSV header")
        pins = [Pin(int(t), *(int(x, 16) for x in states)) for t, *states in rows]
    require(
        pins and pins[0] == Pin(0, 3, 14, 3, ALARM) and pins[-1][1:] == pins[0][1:],
        "missing idle state or final release",
    )
    # Controller releases SDA for a one. The target can only pull it low.
    # OE bit 4 is the independent watcher output, continuously enabled.
    for s in pins:
        require(
            s.oe in (ALARM, ALARM | SDA)
            and 0 <= s.host < ALARM
            and s.drive == (15 ^ (s.host & SDA))
            and not (s.oe & s.drive)
            and s.pads & ~ALARM == s.host & ~s.oe,
            f"pin ownership at {s.ns}",
        )

    frames, parts, rises, falls, strobes, alarms, setup = [], [], [], [], [], [], []
    start = None
    last_change = 0
    for a, b in zip(pins, pins[1:]):
        require(a.ns < b.ns, f"time order at {b.ns}")
        change = a.pads ^ b.pads
        if change & MARK:
            strobes.append(b.ns)
        if change & ALARM:
            require(b.pads & MARK and start is not None, f"unmarked alarm at {b.ns}")
            alarms.append(b.ns)
        if change & SDA:
            last_change = b.ns
        if change & SCL:
            require(start is not None, f"stray SCL at {b.ns}")
            if b.pads & SCL:
                require(not change & SDA, f"SDA changes at rising edge {b.ns}")
                rises.append(b)
                setup.append(b.ns - last_change)
            else:
                falls.append(b.ns)
        elif change & SDA and b.pads & SCL:
            require(not (a.oe | b.oe) & SDA, f"target START/STOP at {b.ns}")
            if start is not None:
                # The final rise sets up Sr or STOP, outside the byte clocks.
                require(
                    len(rises) == len(falls) and len(rises) >= 10 and len(rises) % 9 == 1,
                    f"partial byte at {b.ns}",
                )
                parts.append((start, rises, falls, b.ns))
                rises, falls = [], []
            if b.pads & SDA:
                require(start is not None, f"stray STOP at {b.ns}")
                frames.append(parts)
                start, parts = None, []
            else:
                start = b
        elif start is None:
            require(b.pads & 3 == 3, f"bus not idle at {b.ns}")
    require(frames and start is None, "no complete trace")
    require(min(setup) >= 100, "SDA setup under 100 ns")
    return frames, strobes, alarms, min(setup)


def segment(part, half, address, read, totals, lows):
    start, clocks, falls, end = part
    mark = bool(start.pads & MARK)
    require(
        falls[0] - start.ns == end - clocks[-1].ns == half,
        f"START hold or STOP/Sr setup at {start.ns}",
    )
    for i, edge in enumerate(clocks):
        low = edge.ns - falls[i]
        lows.append(low)
        # This peer adds a turnaround after transmitting a byte and before
        # driving a read ACK. The last clock is setup for the next boundary.
        extra = (i > 0 and i % 9 == 0 and (i == 9 or not read)) or (read and i >= 9 and i % 9 == 8)
        require(low == half + (half // 3 if extra else 0), f"SCL low at {edge.ns}")
        if i < len(clocks) - 1:
            require(falls[i + 1] - edge.ns == half, f"SCL high at {edge.ns}")
            require(
                bool(edge.pads & MARK) == mark
                and bool(edge.pads & LAST) == (not read and i >= len(clocks) - 10),
                f"sidebands at {edge.ns}",
            )
    data = bytearray()
    for i in range(0, len(clocks) - 1, 9):
        group = clocks[i : i + 9]
        target_data = read and i > 0
        for j, edge in enumerate(group):
            target_owns_slot = target_data ^ (j == 8)
            require(
                not ((edge.drive if target_owns_slot else edge.oe) & SDA),
                f"wrong SDA owner at {edge.ns}",
            )
        value = sum((edge.pads & SDA) << (7 - j) for j, edge in enumerate(group[:8]))
        nack = bool(group[8].pads & SDA)
        if not i:
            require(value == 2 * address + int(read), f"address or R/W at {start.ns}")
            if read and nack:
                require(len(clocks) == 10, "data after NACK")
                totals["address_nacks"] += 1
                return mark, None
        else:
            data.append(value)
        if target_data:
            require(nack == (i + 10 == len(clocks)), f"controller ACK at {group[8].ns}")
            totals["controller_nacks" if nack else "controller_acks"] += 1
        else:
            require(not nack, f"unexpected target NACK at {group[8].ns}")
            totals["target_acks"] += 1
    require(data, f"empty ACKed segment at {start.ns}")
    totals["read_bytes" if read else "write_bytes"] += len(data)
    return mark, data.hex()


def verify(folder):
    """Return JSON-ready observations. Raise ValueError on a wire/plan mismatch."""
    folder = Path(folder)
    driver = folder.name.split("-")[0]
    profile = PROFILES[driver]
    address, command, length = profile[:3]
    limit = 13 if driver == "sht4x" else 11
    frames, strobes, alarms, setup = decode(folder / "pins.csv")
    log = [json.loads(line) for line in (folder / "exchanges.jsonl").read_text().splitlines()]
    require(len(frames) == len(log), "transaction count")
    half = frames[0][0][0].ns // 3
    require(half in (1260, 1320), "unrecognized bench half-cycle")
    totals = dict(
        write_bytes=0,
        read_bytes=0,
        target_acks=0,
        address_nacks=0,
        controller_acks=0,
        controller_nacks=0,
        unmarked_measurement_reads=0,
    )
    measurements, alarm_phases, want_strobes, lows = [], [], [], []
    previous_phase = completed = used = 0
    for seq, (parts, row) in enumerate(zip(frames, log), 1):
        phase, n = row["phase"], row["n"]
        where = f"{folder.name} exchange {seq}"
        require(
            row["seq"] == seq and previous_phase <= phase <= limit and 0 <= n <= 6,
            f"{where}: phase or sequence",
        )
        previous_phase = phase
        require(parts[0][0].ns == completed + 3 * half, f"{where}: bus-free interval")
        completed = parts[-1][-1] + 2 * half
        require(row["ns"] == completed, f"{where}: completion time")
        tx, rx, mark = "", "", False
        require(len(parts) in (1, 2), f"{where}: START count")
        # The eighth address clock, not the adapter record, gives R/W.
        first_read = bool(parts[0][1][7].pads & SDA)
        require(not first_read or len(parts) == 1, f"{where}: repeated START after read")
        if not first_read:
            flag, tx = segment(parts[0], half, address, False, totals, lows)
            require(not flag, f"{where}: marked write")
        if first_read or len(parts) == 2:
            mark, rx = segment(parts[-1], half, address, True, totals, lows)
        require(
            tx == row["tx"]
            and rx == row["rx"]
            and mark == row["mark"]
            and (n == length if rx is None else 2 * n == len(rx)),
            f"{where}: adapter mismatch",
        )
        candidate = bool(phase and n and tx == command)
        require(mark == (candidate and phase > len(measurements)), f"{where}: measurement strobe")
        if not mark:
            totals["unmarked_measurement_reads"] += int(candidate)
            require(rx == "00" * n, f"{where}: auxiliary reply")
            continue
        require(
            phase == len(measurements) + 1 and n == length and rx == expected(profile, phase),
            f"{where}: missing or incorrect phase {phase}",
        )
        if driver == "sht4x":
            require(
                seq >= 2
                and log[seq - 2]["tx"] == "fd"
                and log[seq - 2]["phase"] == phase
                and log[seq - 2]["n"] == 0,
                f"{where}: missing measurement command",
            )
        start, clocks, falls, end = parts[-1]
        want_strobes.extend([start.ns - 2 * half, end + half])
        fault = FAULTS.get(phase)
        result = dict(
            phase=phase,
            seq=seq,
            kind=fault or ("baseline" if phase == 1 else "normal"),
            rx=rx,
            alarm_ns=None,
        )
        if driver == "sht4x" and rx:
            result["temperature_crc_valid"] = temp_crc(int(rx[:2], 16)) == int(rx[4:6], 16)
        if fault:
            # NACK is visible while SCL is high. Byte mismatch is decided
            # after the last data fall and before the controller ACK rise.
            bit = 35 if fault == "crc" else 17
            lo, hi = (clocks[8].ns, falls[9]) if fault == "nack" else (falls[bit], clocks[bit].ns)
            require(
                used + 2 <= len(alarms) and lo < alarms[used] < alarms[used + 1] < hi,
                f"{where}: missing or mistimed alarm",
            )
            require(alarms[used + 1] - alarms[used] == 180, f"{where}: alarm width")
            result["alarm_ns"] = alarms[used]
            alarm_phases.append(phase)
            used += 2
        measurements.append(result)
    require(strobes == want_strobes and len(measurements) == limit, "strobe history or recovery")
    require(used == len(alarms), "extra alarm edges")
    return dict(
        driver=driver,
        address=address,
        exchanges=len(log),
        starts=len(frames),
        repeated_starts=sum(len(x) - 1 for x in frames),
        stops=len(frames),
        marked_reads=len(measurements),
        alarms=len(alarms) // 2,
        expected_alarms=limit // 2,
        alarm_phases=alarm_phases,
        recoveries=sum(x["kind"] == "normal" for x in measurements),
        timing_ns=dict(
            scl_high=half,
            scl_low_min=min(lows),
            scl_low_max=max(lows),
            min_period=half + min(lows),
            min_sda_setup=setup,
            alarm_width=180,
        ),
        measurements=measurements,
        **totals,
    )


if __name__ == "__main__":
    import sys

    for case in sys.argv[1:]:
        print(json.dumps(verify(case), sort_keys=True))
