# SPDX-License-Identifier: Apache-2.0
"""Decode captured transitions in picoseconds without the simulator or assembler."""
import argparse
from bisect import bisect_right
import csv
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
US = 1_000_000
STARTS = (2 * US, 20 * US, 77_500_000, 100 * US)
REQUESTS = (0xC7, 0x35, 0xC7, 0x35)
END = 157_500_000


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def crc8(byte):
    dividend = byte << 8
    for shift in range(7, -1, -1):
        if dividend & (0x100 << shift):
            dividend ^= 0x107 << shift
    return dividend


def edges(rows, field, bit):
    last = rows[0][field] >> bit & 1
    times = []
    for row in rows[1:]:
        value = row[field] >> bit & 1
        if value != last:
            times.append(row[0])
            last = value
    return times


def check(rows):
    times = [r[0] for r in rows]
    require(times == sorted(times) and times[0] == 0 and times[-1] == END, "duration")
    require(
        all(oe in (0x80, 0x88) and host & 0x9B == 0x80 for _, host, _, oe in rows), "pad ownership"
    )
    require(rows[0][1] == rows[-1][1] == 0xC0, "host idle")
    require(rows[0][3] == rows[-1][3] == 0x80, "MISO still driven")
    cs = edges(rows, 1, 6)
    clocks = edges(rows, 1, 5)
    drive = edges(rows, 3, 3)
    require(cs == [t + d for t in STARTS for d in (0, 17_500_000)], "select windows")
    require(len(drive) == len(cs), "MISO window count")
    require(
        clocks
        == [
            t + j * US + (j >= 8) * US + d for t in STARTS for j in range(16) for d in (US // 2, US)
        ],
        "clock sequence",
    )

    def sample(field, pin, t):
        return rows[bisect_right(times, t) - 1][field] >> pin & 1

    def byte(field, pin, rises):
        return sum(sample(field, pin, t) << (7 - i) for i, t in enumerate(rises))

    expected = []
    releases = []
    for i, request in enumerate(REQUESTS):
        on, off = drive[2 * i : 2 * i + 2]
        start, end = cs[2 * i : 2 * i + 2]
        rises = clocks[32 * i : 32 * i + 32 : 2]
        require(start <= on < rises[0] and end <= off < end + US // 2, "late MISO")
        releases.append(off - end)
        require(byte(1, 2, rises[:8]) == request and byte(1, 2, rises[8:]) == 0, "MOSI")
        checksum = crc8(request)
        require(byte(2, 3, rises[8:]) == checksum, "SPI reply")
        require(
            all(abs(t - r) > 20_000 for r in rises[8:] for t in edges(rows, 2, 3)),
            "MISO transition within a clock of sampling",
        )
        expected.extend((request, checksum))

    # Each UART byte starts at a falling edge. Check every transition in the
    # full 8N1 waveform so an extra start bit or a short glitch cannot pass.
    uart = edges(rows, 2, 7)
    require(rows[0][2] & rows[-1][2] & 128, "UART idle")
    starts = []
    payload = bytearray()
    last = 0
    for i, value in enumerate(expected):
        require(uart and uart[0] >= last - 10_000, "UART stop or length")
        start = uart[0]
        starts.append(start)
        require(STARTS[i // 2] + 8 * US <= start < STARTS[i // 2] + 30 * US, "UART start")
        payload.append(sum(sample(2, 7, start + (k + 1) * US + US // 2) << k for k in range(8)))
        require(payload[-1] == value, "UART data")
        bits = [0] + [(value >> k) & 1 for k in range(8)] + [1]
        for j, b in enumerate(bits):
            if bits[j - 1] != b:
                require(uart and abs(uart.pop(0) - start - j * US) < 10_000, "UART transition")
        last = start + 10 * US
    require(not uart and last <= END, "UART tail")
    return {"release_ps": releases, "uart_hex": payload.hex(" "), "uart_start_ps": starts}


def controls(rows, starts):
    # Flip every SPI reply and separately leave MISO driven at the end.
    yield "SPI reply", [(t, h, out ^ 8, oe) for t, h, out, oe in rows]
    t, h, out, oe = rows[-1]
    yield "MISO still driven", [*rows[:-1], (t, h, out, oe | 8)]

    # Recreate the old 5 µs failure on UART only. 40 C7 has a valid CRC.
    # Preserve every event on the other wires and the two actual start times.
    bad = list(rows)
    times = [r[0] for r in rows]
    for start, value in zip(starts[-2:], (0x40, crc8(0x40))):
        bits = [0] + [(value >> j) & 1 for j in range(8)] + [1]
        for j in range(10):
            t = start + j * US
            bad.append((t, *rows[bisect_right(times, t) - 1][1:]))
        for j, (t, host, out, oe) in enumerate(bad):
            if start <= t < start + 10 * US:
                bad[j] = (t, host, out & 0x7F | bits[(t - start) // US] << 7, oe)
    yield "UART data", sorted(bad, key=lambda row: row[0])


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def verify(folder=None):
    manifest = json.loads((ROOT / "results/build7/census/delay-inputs.json").read_text())
    net = "tt_um_stephen_ebert_flex6.nl.v"
    results = {"netlist_sha256": manifest["inputs"][net], "corners": {}}
    if folder:
        require(digest(folder / net) == results["netlist_sha256"], "netlist")
    for name, meta in manifest["views"].items():
        work = folder / name if folder else HERE / "pins"
        path = work / ("pins.csv" if folder else name + ".csv")
        if folder:
            require(digest(folder / "views" / (name + ".sdf")) == meta["adapted"], "SDF")
            log = (work / "log").read_text()
            require(
                "PASS engines active" in log
                and log.count("TIMINGCHECK not supported.") == meta["skipped_sections"],
                "simulation incomplete",
            )
        for image, size in [("spi", 54), ("uart", 31)]:
            source = work / (image + ".hex")
            require(len(source.read_text().splitlines()) == size, image + " size")
            image_hash = digest(source)
            require(
                results.setdefault(image + "_sha256", image_hash) == image_hash,
                "different firmware between corners",
            )
        with path.open() as f:
            rows = [
                (int(t), int(host, 16), int(po, 16), int(oe, 16))
                for t, host, po, oe in csv.reader(f)
            ]
        record = check(rows)
        for reason, bad in controls(rows, record["uart_start_ps"]):
            try:
                check(bad)
            except ValueError as exc:
                require(str(exc) == reason, f"unexpected failure {exc}")
            else:
                raise ValueError(f"undetected {reason}")
        results["corners"][name] = dict(
            record,
            records=len(rows),
            pins_sha256=digest(path),
            sdf_sha256=meta["adapted"],
            rejected_controls=3,
        )
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, nargs="?", help="fresh output of timed_fix.run")
    args = parser.parse_args()
    result = verify(args.run)
    if args.run:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        require(result == json.loads((HERE / "results.json").read_text()), "record mismatch")
        print("Passed saved pin checks for three corners and rejected nine altered traces.")
        print("No simulation or delay annotation was rerun.")
