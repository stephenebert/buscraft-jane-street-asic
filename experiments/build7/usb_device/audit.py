# SPDX-License-Identifier: Apache-2.0
"""Read USB low-speed recordings using the two bus pins and drive ownership.

This decoder is independent of the packet builder, device firmware, sampler
strobe and host's expected results. All timing is in integer picoseconds.
"""

from bisect import bisect_right
import csv
from pathlib import Path

K, J = 1, 2
THREE_BITS = 2_000_000
SKEW_PS = 5_000  # accommodate separate D+ and D- propagation delays
EDGE_PS = 30_000  # one 20 ns clock of rounding plus room for model skew
PID = {
    0xE1: "OUT",
    0x69: "IN",
    0x2D: "SETUP",
    0xC3: "DATA0",
    0x4B: "DATA1",
    0xD2: "ACK",
    0x5A: "NAK",
    0x1E: "STALL",
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read(path):
    """Validate uncollapsed records, then project the two lines and their owners."""
    result = []
    previous_ps = -1
    with Path(path).open(newline="") as f:
        reader = csv.reader(f)
        require(next(reader, []) == ["ps", "active", "peer", "pads", "oe"], "pin header")
        for t, active, peer, pads, oe in reader:
            t, active, peer, pads, oe = int(t), int(active), int(peer), int(pads, 16), int(oe, 16)
            require(t >= previous_ps, "timestamp order")
            previous_ps = t
            require(
                active in (0, 1) and 0 <= peer < 4 and 0 <= pads < 256 and 0 <= oe < 256,
                "pin value",
            )
            require(not (active and oe & 3), "bus contention")
            require(active or peer == J, "host idle")
            require((pads ^ peer) & ~oe == 0, "floating input or peer mismatch")
            state = (4 if active else oe & 3, pads & 3)
            if not result or result[-1][1:] != state:
                result.append((t, *state))
    require(result and result[0] == (0, 0, J) and result[-1][1:] == (0, J), "idle bounds")
    return result


def packets(rows):
    """Group by driver ownership. Partial output enables are allowed only at endpoints."""
    begin = None
    for index, (t, owner, value) in enumerate(rows):
        if owner and begin is None:
            begin = index
        if not owner and begin is not None:
            sender = "host" if rows[begin][1] == 4 else "device"
            full = 4 if sender == "host" else 3
            # A partial release must still leave the bus at idle J.
            lo, hi = begin, index
            if rows[lo][1] in (1, 2):
                lo += 1
            if rows[hi - 1][1] in (1, 2):
                hi -= 1
                require(rows[hi][2] == J, "glitch during release")
            require(lo < hi and all(o == full for _, o, _ in rows[lo:hi]), "broken ownership")
            require(rows[lo][0] - rows[begin][0] <= SKEW_PS, "enable skew")
            require(t - rows[hi][0] <= SKEW_PS, "release skew")
            yield sender, [(ps, v) for ps, _, v in rows[lo:hi]], t
            begin = None


def crc(payload, width, polynomial):
    """MSB-first polynomial division over the received bits including the CRC."""
    remainder = (1 << width) - 1
    for byte in payload:
        for n in range(8):
            invert = (remainder >> (width - 1)) ^ ((byte >> n) & 1)
            remainder = ((remainder << 1) & ((1 << width) - 1)) ^ (polynomial if invert else 0)
    return remainder


def valid(packet):
    pid, payload = packet[0], packet[1:]
    if pid in (0xE1, 0x69, 0x2D):
        return len(payload) == 2 and crc(payload, 5, 0x05) == 0x0C
    if pid in (0xC3, 0x4B):
        return 2 <= len(payload) <= 10 and crc(payload, 16, 0x8005) == 0x800D
    return pid in PID and not payload


def nrzi(symbols):
    require(symbols[:8] == [K, J, K, J, K, J, K, K], "SYNC")
    bits = []
    previous, ones, stuffed = K, 1, 0
    for level in symbols[8:]:
        require(level in (K, J), "invalid differential symbol")
        bit = int(level == previous)
        if ones == 6:
            require(not bit, "missing stuffed zero")
            stuffed += 1
        else:
            bits.append(bit)
        previous = level
        ones = ones + 1 if bit else 0
    require(ones < 6, "omitted final stuff bit")
    require(bits and not len(bits) % 8, "truncated byte")
    return bytes(
        sum(x << i for i, x in enumerate(bits[j : j + 8])) for j in range(0, len(bits), 8)
    ), stuffed


def decode(sender, raw, release):
    # A differential transition may cross SE0 or SE1 briefly. Collapse only
    # opposite-wire changes around the same edge, never a pulse on one wire.
    edges = []
    for ps, level in raw:
        if edges and ps - edges[-1][0] <= SKEW_PS:
            prior = J if len(edges) == 1 else edges[-2][1]
            require(
                sender == "device"
                and prior in (K, J)
                and level == 3 - prior
                and edges[-1][1] in (0, 3),
                "non-differential glitch",
            )
            edges[-1] = (ps, level)
        else:
            edges.append((ps, level))
    start = edges[0][0]
    times, levels = zip(*edges)
    require(levels[0] == K and levels[-2:] == (0, J), "SOP or EOP")
    require(all(v in (K, J) for v in levels[:-2]), "premature SE0 or SE1")
    cells = [round((ps - start) * 3 / THREE_BITS) for ps in times]
    require(len(set(cells)) == len(cells) and cells[-1] - cells[-2] == 2, "edge count or SE0")
    error = max(abs((ps - start) * 3 - n * THREE_BITS) for ps, n in zip(times, cells))
    require(error <= 3 * EDGE_PS, "transition off bit grid")
    require(abs((release - times[-1]) * 3 - THREE_BITS) <= 3 * EDGE_PS, "end J duration")
    require(16 <= cells[-2] <= 128, "packet length")
    centers = [start + ((2 * i + 1) * THREE_BITS) // 6 for i in range(cells[-2])]
    symbols = [levels[bisect_right(times, t) - 1] for t in centers]
    packet, stuffed = nrzi(symbols)
    return dict(
        sender=sender,
        packet=packet.hex(),
        start_ps=start,
        eop_ps=times[-1],
        valid=valid(packet),
        stuffed=stuffed,
        timing_error_ps=(error + 2) // 3,
    )


def audit(path):
    """Report even bad checksums and late replies. Reject malformed physical records."""
    reports = []
    for sender, raw, release in packets(read(path)):
        report = decode(sender, raw, release)
        gap = report["start_ps"] - reports[-1]["eop_ps"] if reports else None
        report["gap_ps"] = gap
        if sender == "device":
            report["turnaround_ok"] = bool(
                reports
                and reports[-1]["sender"] == "host"
                and 2 * THREE_BITS <= gap * 3 <= 15_000_000
            )
        reports.append(report)
    require(reports, "empty packet capture")
    return reports


def expected_sigrok(reports):
    """All fields of the stacked decoder, including its checksum diagnostics."""
    lines = []
    for report in reports:
        packet = bytes.fromhex(report["packet"])
        name = PID[packet[0]]
        error = "" if report["valid"] else " ERROR"
        lines.extend(["SYNC: 00000001", f"PID: {name}"])
        if name in ("IN", "OUT", "SETUP"):
            token = int.from_bytes(packet[1:], "little")
            addr, ep = token & 127, (token >> 7) & 15
            lines.extend(
                [
                    f"Address: {addr}",
                    f"Endpoint: {ep}",
                    f"CRC5{error}: 0x{token >> 11:02X}",
                    f"{name} ADDR {addr} EP {ep}",
                ]
            )
        elif name in ("DATA0", "DATA1"):
            fields = [f"{value:02X}" for value in packet[1:-2]]
            lines.extend(f"Databyte: {value}" for value in fields)
            residue = int.from_bytes(packet[-2:], "little")
            lines.extend([f"CRC16{error}: 0x{residue:04X}", " ".join([name, "[", *fields, "]"])])
        else:
            lines.append(name)
    return lines


def sigrok(path):
    """Fresh independent packet annotations. Requires the pinned local sigrok container."""
    from ..census.external.inventory import offline
    from ..census.external.runner import vcd

    reports = audit(path)
    # Project only the raw bus pair, settling differential skew within 5 ns
    # before sampling at 50 MHz. The audit above checks the original edges.
    points = []
    for ps, _, level in read(path):
        if points and ps - points[-1][0] <= SKEW_PS:
            points.pop()
        points.append((ps, level))
    rows = [(ps // 1000, 0, 0, level, 0) for ps, level in points]
    raw = offline(
        "sigrok-cli",
        "-i",
        "-",
        "-I",
        "vcd:downsample=20:skip=0:compress=0",
        "-P",
        "usb_signalling:dp=P0:dm=P1:signalling=low-speed,usb_packet",
        "-A",
        "usb_packet",
        payload=vcd(rows, [0, 1], 20),
    )
    lines = [line.removeprefix("usb_packet-1: ") for line in raw.decode().splitlines()]
    require(lines == expected_sigrok(reports), "fresh sigrok annotations differ")
    return lines
