# SPDX-License-Identifier: Apache-2.0
"""Judge the two SPI transactions, mailbox handshakes and UART stream from pins."""
import argparse
import csv
import json
from pathlib import Path

from examples.build7.bridge.decode import crc8, line, msb, pulses, require


def decode_uart(tx):
    require(tx[0] == tx[-1] == 1, "UART idle")
    data = bytearray()
    pos = 0
    while (start := tx.find(b"\x00", pos)) != -1:
        pos = start + 500
        require(pos <= len(tx), "short UART frame")
        bits = tx[start + 25:pos:50]
        require(bits[0] == 0 and bits[9] == 1, "UART framing")
        for i, bit in enumerate(bits):
            require(tx[start+50*i:start+50*(i+1)] == bytes([bit])*50, "UART width")
        data.append(sum(b << i for i, b in enumerate(bits[1:9])))
    return bytes(data)


def decode(path, mode, phase, gap):
    with path.open() as stream:
        samples = [(int(t), int(p, 16), int(e, 16)) for t, p, e in csv.reader(stream)]
    require(all(t == samples[0][0] + 20000*i for i, (t, _, _) in enumerate(samples)),
            "missing or uneven capture")
    pads = bytes(p for _, p, _ in samples)
    enables = bytes(e for _, _, e in samples)
    require(set(enables) == {0x81, 0x89}, "unexpected pin ownership")
    selects = pulses(line(pads, 6), 0)
    busy = pulses(line(pads, 0))
    clocks = pulses(line(pads, 5))
    require(len(selects) == 2 and len(clocks) == 32, "SPI count")
    require(selects[0][0] == 100 + phase and len(pads) == selects[1][1] + 2000,
            "phase or observation length")
    require(busy and selects[0][0] < busy[0][0] < selects[0][1] < busy[0][1],
            "missing ready assertion during first transfer")
    reference = selects[0][1] if mode == "fixed" else busy[0][1]
    require(selects[1][0] == reference + gap, "host gap")
    mosi, miso, drive = line(pads, 2), line(pads, 3), line(enables, 3)
    replies = []
    for i, (start, end) in enumerate(selects):
        require(end - start == 875, "SPI frame length")
        burst = clocks[16*i:16*i+16]
        for j, (rise, fall) in enumerate(burst):
            require(rise == start + 25 + 50*j + 50*(j >= 8) and fall-rise == 25,
                    "SPI clock spacing")
        rises = [r for r, _ in burst]
        data = msb(mosi, rises[:8])
        require(data == (0xc7, 0x35)[i] and msb(mosi, rises[8:]) == 0, "SPI input")
        if any(drive[r] == 0 for r in rises):
            replies.append(None)
        else:
            require(all(miso[r-1] == miso[r] == miso[r+1] for r in rises[8:]),
                    "unstable CRC")
            require(msb(miso, rises[8:]) == crc8(data), "SPI CRC")
            replies.append(f"{crc8(data):02x}")

    received = decode_uart(line(pads, 7))
    first = bytes([0xc7, crc8(0xc7)])
    expected = first + bytes([0x35, crc8(0x35)])
    early = mode == "fixed" and gap < 625
    require((selects[1][0] < busy[0][1]) == early, "unexpected busy timing")
    require(len(busy) == (1 if early and gap == 25 else 2), "busy pulse count")
    if early:
        require(replies == ["5b", None], "expected incomplete MISO drive")
        require(all(drive[selects[1][1]:]), "expected MISO held after deselect")
        if gap == 25:
            require(received == first, "expected lost second request")
            outcome = "lost"
        else:
            require(received == first + bytes([0x40, crc8(0x40)]), "expected shifted input")
            outcome = "misframed"
    else:
        windows = pulses(drive)
        require(len(windows) == 2 and replies == ["5b", "8b"], "missing SPI reply")
        for (a, b), (on, off) in zip(selects, windows):
            require(a <= on < a + 25 and b <= off <= b + 10, "MISO release")
        if mode == "wrong-address":
            require(received == bytes(4) and received != expected, "wrong-address control")
            outcome = "wrong-address detected"
        else:
            require(received == expected, "forwarded payload or CRC")
            outcome = "delivered"
    return dict(outcome=outcome, uart=received.hex(" "), spi_crc=replies,
                first_ack_after_cs_cycles=busy[0][1]-selects[0][1],
                miso_driven_at_end=bool(drive[-1]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    root = parser.parse_args().directory
    for mode in ("fixed", "ack", "wrong-address"):
        for phase in range(4):
            for gap in (25, 250, 625) if mode != "wrong-address" else (25,):
                case = f"{mode}-{phase}-{gap}"
                print(case, json.dumps(decode(root / case / "pins.csv", mode, phase, gap)))
