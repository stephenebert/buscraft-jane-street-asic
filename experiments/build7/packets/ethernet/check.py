# SPDX-License-Identifier: Apache-2.0
"""Read the recorded Ethernet test pin directly. No simulator or generator required."""

from bisect import bisect_right
import csv
from hashlib import sha256
from io import StringIO
from pathlib import Path
import re
from zipfile import ZipFile

ARCHIVE = Path(__file__).with_name("captures.zip")
SHA256 = "bc70912f596164ee2c5a3b8a037a34d3297abfdf395ef5741b82a432916281e2"
WORDS = {40: (296, 288), 60: (284, 276)}
PERIOD = 100  # ns
BITS = 576  # seven preamble bytes, delimiter and a 64-byte MAC frame


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read_trace(data):
    rows = csv.reader(StringIO(data.decode("ascii")))
    require(next(rows) == ["ns", "host", "drive", "pads", "oe"], "CSV header")
    times, levels, enables = [], [], []
    for ns, host, drive, pads, oe in rows:
        t, value, enable = int(ns), int(pads, 16), int(oe, 16)
        require(not times or t > times[-1], "Unordered time")
        require((host, drive) == ("f7", "00"), "Unexpected peer stimulus")
        require(enable in (0, 1) and (value | enable) == 0xF7, "Unexpected pad ownership")
        times.append(t)
        levels.append(value & 1)
        enables.append(enable)
    require(times[0] == 0 and times[-1] == 66_000, "Capture bounds")
    return times, levels, enables


def check_timing(times, levels, enables, offset):
    """The enable interval gives the nominal bit boundaries for the timing audit."""
    start = enables.index(1)
    stop = enables.index(0, start)
    require(start > 0 and not any(enables[stop:]), "Unexpected second burst")
    begin = times[start]
    require(times[stop] - begin == BITS * PERIOD, "Wrong transmit duration")
    for i in range(BITS):
        t = begin + i * PERIOD
        left, right = bisect_right(times, t), bisect_right(times, t + PERIOD - 1)
        require(times[left:right] == [t + offset], f"Unexpected edge in bit {i}")
        require(levels[left] != levels[left - 1], f"Missing Manchester transition in bit {i}")


def recover(times, levels):
    """Align on the preamble using only data transitions at a known bit rate."""
    def level(t):
        require(0 <= t <= times[-1], "Sample outside capture")
        return levels[bisect_right(times, t) - 1]

    def preamble(t):
        return all(
            level(t + i * PERIOD - 25) == i % 2
            and level(t + i * PERIOD + 25) != i % 2
            for i in range(56)
        )

    rising = (times[i] for i in range(1, len(times)) if levels[i - 1] < levels[i])
    center = next((t for t in rising if t + BITS * PERIOD <= times[-1] and preamble(t)), None)
    require(center is not None, "Missing preamble or truncated frame")

    packets = set()
    for phase in range(-10, 11):
        bits = []
        for i in range(BITS):
            mid = center + i * PERIOD + phase
            first, second = level(mid - 25), level(mid + 25)
            require(first != second, f"Invalid Manchester cell {i} at offset {phase}")
            bits.append(second)
        packets.add(bytes(sum(bits[i + j] << j for j in range(8)) for i in range(0, BITS, 8)))
    require(len(packets) == 1, "Sampling phases disagree")
    packet = packets.pop()
    require(packet[:8] == bytes.fromhex("55555555555555d5"), "Preamble or delimiter")
    require(packet[8:22] == bytes.fromhex("ffffffffffff02000000000188b5"), "MAC header")
    require(packet[22:68] == bytes(46), "Unexpected payload")
    return packet[8:]


def residue(mac):
    """Feed the FCS back through an MSB-first register in transmitted bit order."""
    reg = 0xFFFFFFFF
    for octet in mac:
        for bit in range(8):
            feedback = (reg >> 31) ^ ((octet >> bit) & 1)
            reg = (reg << 1) & 0xFFFFFFFF
            if feedback:
                reg ^= 0x04C11DB7
    return reg


def check(archive):
    for edge, counts in WORDS.items():
        for index, status in enumerate(("good", "bad")):
            name = f"edge_{edge}ns_{status}"

            def pair(filename):
                data = archive.read(f"{name}/rtl/{filename}")
                require(data == archive.read(f"{name}/gates/{filename}"), f"{name} {filename}")
                return data

            image = pair("image.hex")
            require(re.fullmatch(rb"([0-9a-f]{4}\n)+", image), "Malformed program")
            require(len(image.splitlines()) == counts[index], "Wrong instruction count")
            require(pair("host.txt") == b"0 f7 00\n66000 f7 00\n", "Changed peer")
            times, levels, enables = read_trace(pair("pins.csv"))
            check_timing(times, levels, enables, edge)
            mac = recover(times, levels)
            if status == "good":
                # In the unrolled program each constant level takes OUT and WAIT.
                # Every cell has one internal edge. Some start with an edge too.
                driven = [level for level, on in zip(levels, enables) if on]
                runs = 1 + sum(a != b for a, b in zip(driven, driven[1:]))
                require(2 * runs + 6 == 2126, "Unrolled length differs")
            valid = residue(mac) == 0xC704DD7B
            require(valid == (status == "good"), f"Unexpected FCS verdict for {name}")
            received = int.from_bytes(mac[-4:], "little")
            require(received == (0x87F71B35 ^ index), "Unexpected FCS bit pattern")


def main():
    with ZipFile(ARCHIVE) as archive:
        check(archive)
    require(sha256(ARCHIVE.read_bytes()).hexdigest() == SHA256, "Archive digest mismatch")
    print("PASS Ethernet digital playback, 4 RTL/gate pairs at 10 Mbit/s, "
          "21 sampling offsets each, 2 valid FCS accepted and 2 corrupt FCS rejected")


if __name__ == "__main__":
    main()
