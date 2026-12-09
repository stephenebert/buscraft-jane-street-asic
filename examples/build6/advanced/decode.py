# SPDX-License-Identifier: Apache-2.0
"""Decode captured host, resolved pin and drive-enable transitions independently."""
import argparse
import csv
import json
from pathlib import Path

from examples.build6.decode import line, msb, pulses, require


def expand(path):
    host, pins, oe = bytearray(), bytearray(), bytearray()
    with path.open() as f:
        rows = csv.reader(f)
        require(next(rows) == ["cycle", "host", "pins", "oe"], "recording header")
        prev = None
        for cycle, h, p, e in rows:
            t = int(cycle)
            if prev is None:
                require(t == 0, "recording start")
            else:
                require(len(host) < t <= 452_000, "transition ordering")
                duration = t - len(host)
                for column, value in zip((host, pins, oe), prev):
                    column.extend(bytes([value]) * duration)
            prev = int(h, 16), int(p, 16), int(e, 16)
            h, p, e = prev
            require(e & 0x5E == 0x1E and h & 0x1E == 0x1E, "loopback or SCL ownership")
            require(p & 0xE1 == h & ~e & 0xE1, "unexpected bus level")
    require(len(host) == 452_000, "capture length")
    return host, pins, oe


def check_can(host, pins, oe, bad):
    bus = line(host, 0)
    sof = bus.index(0)
    pos = sof
    raw, centers = [], []
    run, last = 0, None
    while len(raw) < 42 or run == 5:
        bit = bus[pos]
        require(bus[pos:pos+320] == bytes([bit])*320, "CAN bit width")
        if run == 5:
            require(bit != last, "CAN stuffing violation")
        else:
            raw.append(bit)
            centers.append(pos + 160)
        run = run + 1 if last == bit else 1
        pos += 320
        last = bit
    require(not bus[pos:].count(0), "CAN delimiter or trailer drive")
    value = int("".join(map(str, raw)), 2)
    ident, data = (value >> 30) & 0x7FF, (value >> 15) & 0xFF
    require(raw[0] == 0 and (value >> 23) & 127 == 1, "CAN format or DLC")
    checksum = 0
    for bit in raw[:27]:
        feedback = (checksum >> 14) ^ bit
        checksum = ((checksum << 1) & 0x7FFF) ^ (0x4599 if feedback else 0)
    require((value & 0x7FFF) ^ checksum == int(bad), "CAN CRC control")
    strobes = pulses(line(pins, 1))
    require(len(strobes) == 42, "CAN bit forwarding count")
    for (a, b), bit, center in zip(strobes, raw, centers):
        require(center <= a < b < center + 160 and (pins[(a+b)//2] >> 2) & 1 == bit,
                "CAN forwarded bit or sample phase")
    slot = pos + 320
    drives = pulses(line(oe, 0))
    require(len(drives) == int(not bad), "CAN ACK decision")
    require(((pins[slot+160] >> 3) & 1) == int(not bad), "CAN CRC verdict pin")
    if drives:
        a, b = drives[0]
        require(slot <= a < slot+160 < b <= slot+320, "CAN ACK outside slot")
    return {"id": ident, "data": data, "crc15": value & 0x7FFF, "ack": bool(drives)}


def serial_byte(wire, start):
    # A nominal 19,200 bit/s period is 2083 1/3 core clocks.
    bits = [wire[start + round((i + 0.5)*40_000_000/19_200)] for i in range(10)]
    require(bits[0] == 0 and bits[-1] == 1, "LIN framing")
    for i, bit in enumerate(bits):
        middle = start + round((i + 0.5)*40_000_000/19_200)
        require(wire[middle-800:middle+800] == bytes([bit])*1600, "LIN bit stability")
    return sum(bit << i for i, bit in enumerate(bits[1:9]))


def check_lin(host, pins, oe, bad):
    commander = line(host, 5)
    brk, delimiter = pulses(commander, 0)[0]
    require(delimiter - brk == round(13*40_000_000/19_200), "LIN break")
    sync = commander.index(0, delimiter)
    require(abs(sync - delimiter - 2083) <= 1 and serial_byte(commander, sync) == 0x55,
            "LIN delimiter or sync")
    pid = serial_byte(commander, sync + round(10*40_000_000/19_200))
    end = sync + round(20*40_000_000/19_200)
    ident = pid & 63
    a, b, c, d, e, f = [(ident >> i) & 1 for i in range(6)]
    parity = (a ^ b ^ c ^ e) | ((1 ^ b ^ d ^ e ^ f) << 1)
    require((pid >> 6) ^ parity == int(bad), "LIN parity control")
    require(not commander[end:].count(0), "LIN commander after PID")
    drive = line(oe, 5)
    require(not any(drive[:end]), "LIN early drive")
    reply = []
    if bad:
        require(not any(drive), "LIN answered bad parity")
    else:
        wire = line(pins, 5)
        for _ in range(3):
            start = drive.index(1, end)
            require(start - end < 2084, "LIN reply gap")
            reply.append(serial_byte(wire, start))
            end = start + 10*2083
        require(not any(drive[end:]), "extra LIN data")
        require(reply[:2] == {0x12: [0x3C, 0xA7], 0x21: [0xC0, 0x5D]}[ident],
                "LIN response payload")
        total = pid + sum(reply[:2])
        while total > 255:
            total = (total & 255) + (total >> 8)
        require(reply[2] == 255 - total, "LIN enhanced checksum")
    return {"pid": pid, "reply": reply}


def check_smbus(host, pins, oe, bad):
    scl, sda = line(pins, 6), line(pins, 7)
    peer, drive = line(host, 7), line(oe, 7)
    transitions = [t for t in range(1, len(sda)) if scl[t-1] and scl[t] and sda[t-1] != sda[t]]
    require([sda[t] for t in transitions] == ([0, 1] if bad else [0, 0, 1]),
            "SMBus START, repeated START or STOP")
    require(all(peer[t] == sda[t] and not drive[t] for t in transitions), "unexpected START/STOP")
    clocks = pulses(scl, 0)
    require(len(clocks) == (19 if bad else 65), "SMBus clock count")
    require(all(b-a == 200 for a, b in clocks), "SMBus SCL low time")
    require(not any(drive[:transitions[0]]) and not any(drive[transitions[-1]:]),
            "SMBus drive outside request")
    values = []
    for part, (start, stop) in enumerate(zip(transitions, transitions[1:])):
        rises = [b for a, b in clocks if start < a < b < stop]
        nbytes = 2 if bad else (4 if part == 0 else 3)
        require(len(rises) == 9*nbytes + 1, "SMBus byte count")
        require(all(b-a == 400 for a, b in zip(rises, rises[1:])), "SMBus SCL period")
        for index in range(nbytes):
            times = [t+100 for t in rises[9*index:9*(index+1)]]
            for t in times:
                require(sda[t-95:t+95] == bytes([sda[t]])*190, "SMBus SDA stability")
            values.append(msb(sda, times[:8]))
            reading = part == 1 and index > 0
            nack = (bad and index == 1) or (reading and index == 2)
            ack = times[-1]
            if reading:
                require(all(peer[t] for t in times[:8]) and not drive[ack], "SMBus read ownership")
            else:
                require(not any(drive[t] for t in times[:8]) and peer[ack], "SMBus write ownership")
            require(sda[ack] == int(nack), f"SMBus ACK after byte {len(values)}")
    require(values[0] == 0x54, "SMBus write address")
    if bad:
        require(values == [0x54, 0x91], "unsupported command control")
    else:
        _, command, lo, hi, address, rlo, rhi = values
        expected = (lo + {0x90: 0x53, 0x7E: 0xFE}[command]) & 255
        require(address == 0x55 and rlo == expected and rhi == hi, "SMBus Process Call result")
    return {"bytes": values, "command_ack": not bad}


def check(path):
    all_signals = expand(path)
    expected = [
        (0x123, 0xAD, 0x92, [0x90, 0xAE, 0x3F]),
        (0x123, 0xAD, 0xD2, [0x91]),
        (0x73F, 0xFF, 0x61, [0x7E, 0x16, 0x4D]),
    ]
    results = {}
    for i, name in enumerate(("valid", "malformed", "recovery")):
        begin = i * 150_000
        end = (i+1) * 150_000 if i < 2 else len(all_signals[0])
        host, pins, oe = [s[begin:end] for s in all_signals]
        bad = name == "malformed"
        can = check_can(host, pins, oe, bad)
        lin = check_lin(host, pins, oe, bad)
        smb = check_smbus(host, pins, oe, bad)
        require((can["id"], can["data"], lin["pid"], smb["bytes"][1:4]) == expected[i],
                "fixture request changed")
        overlap = sum((e & 0xA1) == 0xA1 for e in oe)
        require((overlap > 0) == (not bad), "dominant output overlap")
        results[name] = {"can": can, "lin": lin, "smbus": smb,
                         "concurrent_drive_cycles": overlap}
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording", type=Path)
    print(json.dumps(check(parser.parse_args().recording), indent=2))
