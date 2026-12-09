# SPDX-License-Identifier: Apache-2.0
"""Low-speed host. Bytes are in bus order. Line values are D-:D+."""

J, K, SE0 = 2, 1, 0
SYNC = [K, J, K, J, K, J, K, K]
SETUP, IN, OUT, ACK, STALL, DATA0, DATA1 = 0x2D, 0x69, 0xE1, 0xD2, 0x1E, 0xC3, 0x4B


def bits(data):
    return [(byte >> i) & 1 for byte in data for i in range(8)]


def crc(stream, width, poly):
    r = (1 << width) - 1
    for bit in stream:
        r = (r >> 1) ^ (poly if (r ^ bit) & 1 else 0)
    return r ^ ((1 << width) - 1)


def token(pid, addr, ep=0):
    v = addr | (ep << 7)
    check = crc(bits(v.to_bytes(2, "little"))[:11], 5, 0x14)
    return bytes([pid]) + (v | check << 11).to_bytes(2, "little")


def data(pid, payload=b""):
    return bytes([pid]) + payload + crc(bits(payload), 16, 0xA001).to_bytes(2, "little")


def encode(packet):
    levels = SYNC.copy()
    run = 1
    for bit in bits(packet):
        levels.append(levels[-1] if bit else 3 - levels[-1])
        run = run + 1 if bit else 0
        if run == 6:
            levels.append(3 - levels[-1])
            run = 0
    return levels + [SE0, SE0, J]


def parse(levels):
    if levels[:8] != SYNC or levels[-3:] != [0, 0, J]:
        raise ValueError("invalid SYNC or EOP")
    out = []
    run = 1
    previous = K
    for symbol in levels[8:-3]:
        if symbol not in (J, K):
            raise ValueError("illegal symbol")
        bit = int(symbol == previous)
        previous = symbol
        if run == 6:
            if bit:
                raise ValueError("stuffing")
            run = 0
            continue
        out.append(bit)
        run = run + 1 if bit else 0
    if run == 6 or not out or len(out) % 8:
        raise ValueError("incomplete packet")
    packet = bytes(
        sum(b << j for j, b in enumerate(out[i : i + 8])) for i in range(0, len(out), 8)
    )
    pid = packet[0]
    if (pid ^ (pid >> 4)) & 15 != 15:
        raise ValueError("PID")
    if pid in (DATA0, DATA1) and (
        len(packet) < 3 or crc(out[8:], 16, 0xA001) != 0x4FFE
    ):
        raise ValueError("CRC16")
    if pid in (IN, OUT, SETUP) and (len(packet) != 3 or crc(out[8:], 5, 0x14) != 0x19):
        raise ValueError("CRC5")
    return packet
