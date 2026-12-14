# SPDX-License-Identifier: Apache-2.0
"""Stimulus and public-pin decoder for the fixed exchange."""

from struct import pack
from zlib import crc32

from experiments.build7.blind.run import require


def message(source, kind, seq, obj=None):
    header = (
        0x40
        | (0x120 if source else 0)
        | (seq << 9)
        | (0x1000 if obj is not None else 0)
        | kind
    )
    body = pack("<H", header) + (pack("<I", obj) if obj is not None else b"")
    return body + pack("<I", crc32(body))


SOURCE = message(True, 1, 0, (5000 // 50 << 10) | 1500 // 10)
REQUEST = message(False, 2, 0, (1 << 28) | (100 << 10) | 100)
GOOD0 = message(False, 1, 0)
GOOD1 = message(False, 1, 1)
GOOD2 = message(False, 1, 2)
ACCEPT = message(True, 3, 1)
READY = message(True, 6, 2)
ACK = message(True, 1, 0)
# List 5b codes by wire significance, separately from the source template.
DATA = (
    0x1E,
    0x09,
    0x14,
    0x15,
    0x0A,
    0x0B,
    0x0E,
    0x0F,
    0x12,
    0x13,
    0x16,
    0x17,
    0x1A,
    0x1B,
    0x1C,
    0x1D,
)
HALF = 1660


def signal(start, message):
    symbols = [0x18, 0x18, 0x18, 0x11]
    for b in message:
        symbols.extend([DATA[b % 16], DATA[b // 16]])
    symbols.append(0x0D)
    bits = "01" * 32 + "".join(f"{code:05b}"[::-1] for code in symbols)
    high = 1
    for bit in bits:
        high ^= 1
        yield start, 254 + high, 1
        if bit == "1":
            high ^= 1
            yield start + HALF, 254 + high, 1
        start += 2 * HALF
    yield start, 254 + (high ^ 1), 1
    yield start + 2 * HALF, 255, 0


CASES = ("ok", "late", "bad-crc", "stale-id", "missing-final")
BAD_CRC = REQUEST[:-1] + bytes([REQUEST[-1] ^ 0x80])
LAG = 73_417


def stimulus(case):
    require(case in CASES, "unknown case")
    lag = LAG if case == "late" else 0
    events = [(0, 255, 0)]
    events.extend(signal(680_000, GOOD0))
    events.extend(signal(1_300_000 + lag, BAD_CRC if case == "bad-crc" else REQUEST))
    if case != "bad-crc":
        events.extend(signal(3_110_000 + lag, GOOD0 if case == "stale-id" else GOOD1))
    if case in ("ok", "late"):
        events.extend(signal(34_150_000 + lag, GOOD2))
    end = 5_800_000 if case in ("bad-crc", "stale-id") else 36_000_000 + lag
    return events + [(end, 255, 0)]


def decode(edges):
    """Decode transition intervals, using no template bytes or scratch pads."""
    bits = []
    mid = False
    for a, b in zip(edges, edges[1:]):
        dt = b - a
        if abs(dt - HALF) <= 20:
            if mid:
                bits.append(1)
            mid = not mid
        else:
            require(not mid and abs(dt - 2 * HALF) <= 20, f"invalid BMC gap {dt} ns")
            bits.append(0)
    require(not mid and bits[:64] == [0, 1] * 32, "BMC or preamble")
    coded = bits[64:]
    require(len(coded) in (85, 125), "packet length")
    codes = [
        sum(bit << i for i, bit in enumerate(coded[k : k + 5]))
        for k in range(0, len(coded), 5)
    ]
    require(codes[:4] == [24, 24, 24, 17] and codes[-1] == 13, "SOP or EOP")
    nibbles = [DATA.index(c) for c in codes[4:-1]]
    octets = bytes(a | b << 4 for a, b in zip(nibbles[::2], nibbles[1::2]))
    require(len(octets) == 6 + 4 * ((octets[1] >> 4) & 7), "object count")

    # Independent bitwise CRC calculation, including the received trailer.
    crc = 0xFFFFFFFF
    for b in octets:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ (0xEDB88320 if crc & 1 else 0)
    return octets, crc == 0xDEBB20E3


def packets(rows):
    """Find consecutive drive windows using public ownership and CC levels."""
    active = None
    previous = 1
    edges = []
    for t, host, drive, pad, oe in rows:
        require(drive in (0, 1) and oe in (0, 6, 7, 8), "unexpected drive")
        now = "source" if oe & 1 else "sink" if drive else None
        cc = pad & 1
        if active and active != now:
            require(now is None and cc and edges, "missing idle time")
            require(3320 <= t - edges[-1] <= 3340, "closing hold")
            msg, valid = decode(edges)
            require(bool(msg[1] & 1) == (active == "source"), "power role")
            yield edges[0], edges[-1], msg, valid
            edges = []
        if cc != previous and now:
            edges.append(t)
        previous, active = cc, now
    require(active is None, "unterminated packet")


def inspect(case, rows):
    expected = [SOURCE, GOOD0, REQUEST, ACK, ACCEPT, GOOD1, READY, GOOD2]
    if case == "bad-crc":
        expected = [SOURCE, GOOD0, BAD_CRC]
    elif case == "stale-id":
        expected = expected[:5] + [GOOD0]
    elif case == "missing-final":
        expected = expected[:-1]
    frames = list(packets(rows))
    require([f[2] for f in frames] == expected, f"{case} message sequence")
    require(all(valid == (msg != BAD_CRC) for _, _, msg, valid in frames), "CRC")
    terminal = None
    for t, _, _, pad, oe in rows:
        if oe & 8:
            if terminal is None:
                terminal = t, bool(pad & 8)
        if terminal is not None:
            require(oe == 8 and bool(pad & 8) == terminal[1], "result changed")
    if case == "missing-final":
        require(terminal is None, "premature completion")
        status = "waiting"
    elif case in ("bad-crc", "stale-id"):
        require(
            terminal
            and not terminal[1]
            and frames[-1][0] < terminal[0] < frames[-1][1],
            "mismatch flag",
        )
        status = "mismatch"
    else:
        require(
            terminal and terminal[1] and terminal[0] > frames[-1][1], "completion flag"
        )
        status = "complete"
    print(f"{case:13} {len(frames)} packets, {status}")
    return frames


def check_timing(results):
    times = [packet[0] for packet in results["ok"]]
    shifts = [packet[0] - t for packet, t in zip(results["late"], times)]
    require(shifts[:2] == [0, 0] and shifts[2] == LAG, "peer delay")
    require(
        all(abs(shift - LAG) < 20 for shift in shifts[3:]),
        "response did not follow request",
    )
    print(f"Request moved {shifts[2]} ns, source GoodCRC moved {shifts[3]} ns.")
    print("Nominal packets in wire byte order, including CRC")
    for first, last, msg, _ in results["ok"]:
        owner = "source" if msg[1] & 1 else "sink  "
        print(f"{first:8}–{last:8} ns  {owner}  {msg.hex(' ')}")
