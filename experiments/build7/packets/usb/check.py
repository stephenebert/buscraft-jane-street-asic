# SPDX-License-Identifier: Apache-2.0
"""Decode saved low-speed USB pin traces and check both sigrok reports offline."""
from bisect import bisect_right
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
PERIOD_NS = 44_000
NETLIST = "40024a5bec0fa2cfe1d11029f039886842481fe253c1084cf4a7499563140f4a"


def read_pins(data, unit="ns"):
    header, *lines = data.decode("ascii").splitlines()
    assert header == unit + ",host,drive,pads,oe"
    rows = []
    for line in lines:
        t, *fields = line.split(",")
        host, drive, pads, enable = (int(x, 16) for x in fields)
        assert not drive & enable and not (host ^ pads) & ~enable
        assert enable in (3, 7) and drive in (8, 12)
        rows.append((int(t), host, drive, pads, enable))
    assert rows[0][0] == 0 and all(a[0] < b[0] for a, b in zip(rows, rows[1:]))
    return rows


def unpack(symbols):
    """Undo NRZI and bit stuffing. Check CRC using the opposite shift direction."""
    previous, ones = 2, 0
    bits, labels = [], ["SOP"]
    for symbol in symbols:
        assert symbol in (1, 2)
        bit = int(symbol == previous)
        previous = symbol
        if ones == 6:
            assert bit == 0
            labels.append("Stuff bit: 0")
        else:
            bits.append(bit)
            labels.append(str(bit))
        labels.append("K" if symbol == 1 else "J")
        ones = ones + 1 if bit else 0
    assert len(bits) == 40 and ones < 6
    packet = bytes(sum(bits[i + j] << j for j in range(8)) for i in range(0, 40, 8))
    assert packet[:2] == bytes([0x80, 0xC3])
    residue = 0xFFFF
    for bit in bits[16:]:
        feedback = (residue >> 15) ^ bit
        residue = ((residue << 1) & 0xFFFF) ^ (0x8005 if feedback else 0)
    assert residue == 0x800D
    return packet, labels + ["SE0", "SE0", "J", "EOP"]


def read_slot(rows, value):
    # Read the auxiliary byte on rising clock edges, before the chip drives pad 2.
    samples = [(b[3] >> 2) & 1 for a, b in zip(rows, rows[1:]) if not a[3] & 8 and b[3] & 8]
    assert len(samples) == 8 and int("".join(map(str, samples)), 2) == value
    times, levels = [], []
    previous = 2
    for t, _, _, pads, _ in rows:
        if pads & 3 != previous:
            previous = pads & 3
            times.append(t)
            levels.append(previous)
    assert levels[0] == 1 and levels[-2:] == [0, 2] and levels.count(0) == 1
    # At 1.5 Mbit/s a bit spans 2000/3 ns. Allow one 20 ns clock of rounding.
    offsets = [t - times[0] for t in times]
    cells = [round(3 * t / 2000) for t in offsets]
    assert len(set(cells)) == len(cells) and cells[-1] - cells[-2] == 2
    assert max(abs(3 * t - 2000 * n) for t, n in zip(offsets, cells)) <= 60
    return [levels[bisect_right(offsets, (i + 0.5) * 2000 / 3) - 1] for i in range(cells[-2])]


def inspect(rows, values, annotations, stacked):
    slots, labels = defaultdict(list), defaultdict(list)
    assert rows[-1][0] == PERIOD_NS * len(values)
    for row in rows[:-1]:
        slots[row[0] // PERIOD_NS].append(row)
    for entry in annotations:
        assert entry["decoder"] == "usb_signalling"
        labels[entry["start_ns"] // PERIOD_NS].append(entry["text"])
    assert set(slots) == set(labels) == set(range(len(values)))
    fields = [line.split("usb_packet-1: ")[1] for line in stacked.decode().splitlines()]
    assert len(fields) == 5 * len(values)
    stuffing = Counter()
    for i, value in enumerate(values):
        symbols = read_slot(slots[i], value)
        packet, expected = unpack(symbols)
        assert packet[2] == value and labels[i] == expected
        checksum = int.from_bytes(packet[3:], "little")
        assert fields[i * 5 : i * 5 + 5] == [
            "SYNC: 00000001",
            "PID: DATA0",
            f"Databyte: {value:02X}",
            f"CRC16: 0x{checksum:04X}",
            f"DATA0 [ {value:02X} ]",
        ]
        assert f"Databyte: {value ^ 1:02X}" != fields[i * 5 + 2]
        stuffing[len(symbols) - 40] += 1
        symbols[16] = 3 - symbols[16]
        try:
            unpack(symbols)
        except AssertionError:
            continue
        raise ValueError(f"Changed symbol accepted in packet {i}")
    return dict(stuffing)


def timed_samples(rows, reference, metrics):
    """Require identical per-wire transitions, then sample at fixed 20 ns intervals."""

    def edges(trace, field, mask):
        return [
            (b[0], b[field] & mask)
            for a, b in zip(trace, trace[1:])
            if (a[field] ^ b[field]) & mask
        ]

    delays, arrivals = [], defaultdict(list)
    for field in (3, 4):
        for mask in (1, 2, 4, 8):
            for (t, level), (ps, actual) in zip(
                edges(reference, field, mask), edges(rows, field, mask), strict=True
            ):
                assert level == actual
                delays.append(ps - 1000 * t - 1)  # fixture samples 1 ps after transitions
                arrivals[t].append(ps)
    assert len(delays) == metrics["edges"] == 720
    assert 0 <= min(delays) <= max(delays) < 20_000
    assert [min(delays), max(delays)] == metrics["delay_ps"]
    assert max(max(xs) - min(xs) for xs in arrivals.values()) == metrics["max_skew_ps"]
    end = rows[-1][0] // 20_000
    samples = {(t + 19_999) // 20_000: fields for t, *fields in rows if t <= end * 20_000}
    samples[end] = rows[-1][1:]
    return [(tick * 20, *state) for tick, state in samples.items()]


def verify(z, receipt):
    assert receipt["netlist"] == NETLIST and receipt["clock_hz"] == 50_000_000
    assert sha256(z.read("image.hex")).hexdigest() == receipt["image"]
    assert len(z.read("image.hex").splitlines()) == 392
    for model in ["rtl", "gates", "subset", *receipt["views"]]:
        assert z.read(model + "/loader.txt") == b"verified_words=392 arms=1 engine=0\n"
    for name in ("host.txt", "pins.csv"):
        assert z.read("rtl/" + name) == z.read("gates/" + name)
    rows = read_pins(z.read("rtl/pins.csv"))
    values = json.loads(z.read("full/bytes.json"))
    assert len(rows) == 15706 and len(values) == 257 and values[-1] == values[0]
    assert set(values[:-1]) == set(range(256))
    counts = inspect(
        rows, values, json.loads(z.read("full/sigrok.json")), z.read("full/stacked.txt")
    )
    assert counts == {0: 227, 1: 26, 2: 4}
    print(
        "PASS USB DATA0, 257 packets, all 256 bytes, 15,706 matching RTL/gate records, 257 corruptions rejected"
    )
    ref = read_pins(z.read("subset/pins.csv"))
    assert len(receipt["views"]) == 3
    for corner, digest in receipt["views"].items():

        def read(name):
            return z.read(corner + "/" + name)

        record = json.loads(read("timing.json"))
        assert record["sdf"] == digest and record["corner"] == corner and record["skipped"] == 3044
        assert read("host.txt") == z.read("subset/host.txt")
        assert read("bytes.json") == z.read("subset/bytes.json")
        timed = timed_samples(read_pins(read("pins.csv"), "ps"), ref, record["metrics"])
        assert timed == read_pins(read("sampled.csv"))
        counts = inspect(
            timed,
            json.loads(read("bytes.json")),
            json.loads(read("sigrok.json")),
            read("stacked.txt"),
        )
        assert counts == {0: 3, 1: 5, 2: 1}
    print(
        "PASS USB delay recordings, 9 packets at each of three corners, saved sigrok line and packet reports"
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable Python assertions")
    receipt = json.loads((ROOT / "receipt.json").read_bytes())
    archive = ROOT / "captures.zip"
    assert sha256(archive.read_bytes()).hexdigest() == receipt["archive"]
    with ZipFile(archive) as recordings:
        verify(recordings, receipt)
