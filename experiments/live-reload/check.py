# SPDX-License-Identifier: Apache-2.0
"""Decode saved pins and cross-check loader timestamps. Independent of the simulator and firmware tools."""
from pathlib import Path
import argparse
import re
from zipfile import ZipFile

# One offset in each 25-clock interval of a 1,600-clock SPI period.
# Stagger the offsets to visit all 50 residues of a UART bit.
PHASES = [25 * i + (i // 2) % 25 for i in range(64)]
HERE = Path(__file__).resolve().parent
PEERS = bytes(i & 0xFC for i in range(256))
PORT = bytes(i & 3 for i in range(256))
TX = bytes((i >> 1) & 1 for i in range(256))


def label(phase):
    return "control" if phase < 0 else f"start-{phase:04d}"


def req(ok, message):
    if not ok:
        raise ValueError(message)


def decode_i2c(p, oe):
    events, bits = [], None
    for i in range(1, len(p)):
        a, b = p[i - 1] & 3, p[i] & 3
        if (a, b) in [(3, 2), (2, 3)]:
            if bits is not None:
                req(len(bits) % 9 == 1, "I2C boundary")
                values = []
                for k in range(0, len(bits) - 1, 9):
                    v = sum(bits[k + j][0] << (7 - j) for j in range(8))
                    slave = values == [0xD1]
                    for data, drive in bits[k : k + 8]:
                        req(drive == int(slave and data == 0), "I2C ownership")
                    req(bits[k + 8] == (int(slave), int(not slave)), "I2C ACK")
                    values.append(v)
                events.append(bytes(values))
            bits = [] if a == 3 else None
        elif bits is not None and a & 2 == 0 and b & 2:
            bits.append((b & 1, oe[i] & 1))
    req(bits is None, "missing STOP")
    return events


def uart(p, pin, rate):
    bit = p.translate(bytes((x >> pin) & 1 for x in range(256)))
    out = []
    i = 0
    while True:
        i = bit.find(b"\0", i)
        if i < 0:
            return out
        cells = bit[i : i + 10 * rate : rate]
        req(len(cells) == 10 and cells[0] == 0 and cells[9] == 1, "UART framing")
        req(bit[i : i + 10 * rate] == b"".join(bytes([v]) * rate for v in cells), "UART cell width")
        out.append((i, sum(v << k for k, v in enumerate(cells[1:9]))))
        i += 10 * rate


def crc16(frame):
    c = 65535
    for b in frame:
        c ^= b
        for i in range(8):
            c = (c >> 1) ^ (0xA001 if c & 1 else 0)
    return c


def crc8(b):
    for i in range(8):
        b = ((b << 1) ^ (7 if b & 128 else 0)) & 255
    return b


def bridge(p, oe):
    starts = [i for i in range(1, len(p)) if p[i - 1] & 64 and not p[i] & 64]
    req(starts == list(range(100, 224100, 1600)), "SPI selects")
    serial = []
    for k, start in enumerate(starts):
        req(
            all(not (b & 64) for b in p[start : start + 875]) and p[start + 875] & 64, "CS duration"
        )
        rise = [i for i in range(start, start + 875) if p[i] & 32 and not p[i - 1] & 32]
        req(rise == [start + 25 + 50 * i + 50 * (i >= 8) for i in range(16)], "SCK")
        req(all(oe[i] & 8 for i in rise), "MISO drive")
        x = sum(((p[t] >> 2) & 1) << (7 - i) for i, t in enumerate(rise[:8]))
        y = sum(((p[t] >> 3) & 1) << (7 - i) for i, t in enumerate(rise[8:]))
        req(x == (197 * k + 71) % 256 and y == crc8(x), "SPI payload / CRC")
        serial.extend((x, y))
    frames = uart(p, 7, 50)
    req([v for i, v in frames] == serial, "UART forwarding")
    req(sum((a ^ b) & 16 != 0 for a, b in zip(p, p[1:])) == 4438, "marker")
    req(all(v & 0xF4 == 0x90 for v in oe), "peer output enables")
    return starts, [t for t, v in frames]


def decode(raw, first, second, *, check_bridge=True):
    p, oe = raw[::2], raw[1::2]
    req(len(p) == len(oe) == 224100, "capture length")
    if check_bridge:
        bridge(p, oe)
    enables = oe.translate(TX)
    start, stop = enables.find(b"\x01"), enables.rfind(b"\x01") + 1
    req(start >= 0 and oe[start:stop].translate(PORT) == b"\x02" * (stop - start), "UART interval")
    a = first.to_bytes(2, "big")
    b = second.to_bytes(2, "big")
    before = decode_i2c(p[:start], oe[:start])
    after = decode_i2c(p[stop:], oe[stop:])
    req(before == [bytes([0xD0, 8, a[0]]), bytes([0xD0, 9, a[1]])], "I2C write")
    req(
        after == [bytes([0xD0, 8]), bytes([0xD1, b[0]]), bytes([0xD0, 9]), bytes([0xD1, b[1]])],
        "I2C readback",
    )
    rx = uart(p[start:stop], 0, 100)
    tx = uart(p[start:stop], 1, 100)
    req(len(rx) == 32, "Modbus request length")
    for num in range(4):
        low = rx[8 * num + 7][0] + 1000
        high = rx[8 * num + 8][0] if num < 3 else stop - start
        question = bytes(v for _, v in rx[8 * num : 8 * num + 8])
        answer = bytes(v for t, v in tx if low <= t < high)
        f = 6 if num % 2 else 3
        payload = [bytes([0, 1]), bytes(v ^ 255 for v in b), bytes([0, 1]), b][num]
        req(question[:6] == bytes([0x11, f, 0, 0]) + payload, "Modbus question")
        req((crc16(question) != 0) == (num == 1), "request CRC")
        if num == 1:
            req(not answer, "bad CRC received a reply")
        elif num == 3:
            req(answer == question, "Modbus write echo")
        else:
            req(
                len(answer) == 7 and answer[:5] == bytes([0x11, 3, 2]) + a and crc16(answer) == 0,
                "Modbus read",
            )
    req(len(tx) == 22, "unexpected reply bytes")
    return start, stop


def same_peers(control, swap):
    if swap.translate(PEERS) != control.translate(PEERS):
        k = next(k for k, (x, y) in enumerate(zip(swap, control)) if (x ^ y) & 0xFC)
        raise ValueError(f"peer {'enable' if k%2 else 'pad'} mismatch at cycle {k//2}")


def phase_check(swap, phase):
    # The Modbus program enables TX 30 clocks before the loader task returns.
    # This also detects copying the same capture under different phase labels.
    start = swap[1::2].translate(TX).find(b"\x01")
    req(start == 29560 + phase + 25252 - 30, "wrong first reload phase")


def mutations(control, swap):
    # Delay one marker edge by a clock without changing the number of edges.
    k = next(i for i in range(30000, 31000) if (swap[2 * i] ^ swap[2 * i - 2]) & 16)
    late = bytearray(swap)
    late[2 * k] ^= 16
    oe = bytearray(swap)
    oe[2 * k + 1] ^= 8
    for test, why in [
        (lambda: same_peers(control, late), "marker shift"),
        (lambda: same_peers(control, oe), "enable only"),
        (lambda: phase_check(swap, 25), "duplicate start"),
        (lambda: decode(swap, 0x52D3, 0xBA16, check_bridge=False), "wrong final word"),
    ]:
        try:
            test()
        except ValueError:
            continue
        raise ValueError("failed to reject " + why)


def check_control(control):
    req(len(control) == 448200, "control length")
    p, oe = control[::2], control[1::2]
    req(decode_i2c(p, oe) == [bytes.fromhex("d00852"), bytes.fromhex("d009d3")], "control writes")
    req(
        set(p[29560:].translate(PORT)) == {3} and set(oe[29560:].translate(PORT)) == {0},
        "control did not stay idle",
    )
    return bridge(p, oe)


def check_run(control, swap, log, phase):
    req(len(swap) == len(control), "swap length")
    same_peers(control, swap)
    req(swap[: 29560 * 2] == control[: 29560 * 2], "different prelude")
    phase_check(swap, phase)
    # All peer samples, including the bridge, are identical to the decoded control.
    _, stop = decode(swap, 0x52D3, 0xBA17, check_bridge=False)
    starts = re.findall(r"reload (\w+)\.hex at cycle (\d+)", log)
    first = 29560 + phase
    # On STOP the program releases TX after 15 samples of the return reload.
    second = stop - 15
    req(starts == [("modbus", str(first)), ("rtc", str(second))], "reload boundaries")
    times = [int(v) for v in re.findall(r"(\d+) ns elapsed", log)]
    req(times == [207540, 505040, 207540], "loader durations")
    return first, second


def check_shared(z, model):
    """One-instruction counterexample, with the same change on both sides."""
    traces = []
    for role in ["control", "start-0000"]:
        raw = z.read(f"{model}/shared/{role}.bin")
        baseline = z.read(f"{model}/{role}.bin")
        req(raw == z.read(f"rtl/shared/{role}.bin"), "shared-word gate mismatch")
        mask = bytes(i & 127 for i in range(256))
        req(
            raw[::2].translate(mask) == baseline[::2].translate(mask)
            and raw[1::2] == baseline[1::2],
            "shared-word test changed more than UART",
        )
        frames = uart(raw[::2], 7, 50)
        original = uart(baseline[::2], 7, 50)
        req([i for i, v in frames] == [i for i, v in original], "UART frame timing changed")
        # The low byte is sent first. The other byte is the producer's
        # accumulator, no longer the bridge checksum.
        lows = [v for i, v in frames[::2]]
        split = 140 if role == "control" else 89
        req(
            lows == [0] * 8 + [0x52] * (split - 8) + [0xBA] * (140 - split),
            "shared-word UART payload",
        )
        traces.append(raw[::2])
    a, b = traces
    first = next((i for i, (x, y) in enumerate(zip(a, b)) if (x ^ y) & 128), None)
    req(first == 143129, "unexpected first UART mismatch")
    print("  Shared word 8: first UART difference on transfer 90, sample 143,129.")


def inspect(packet, phases, models):
    with ZipFile(packet) as z:
        names = [
            f"{m}/{label(p)}.{ext}" for m in models for p in [-1, *phases] for ext in ("bin", "txt")
        ]
        names += [
            f"{m}/shared/{label(p)}.{ext}"
            for m in models
            for p in [-1, 0]
            for ext in ("bin", "txt")
        ]
        req(sorted(z.namelist()) == sorted(names), "unexpected, repeated or missing recordings")
        for model in models:
            ctrl = z.read(f"{model}/control.bin")
            spi, serial = check_control(ctrl)
            req(ctrl == z.read("rtl/control.bin"), "control differs from RTL")
            counts = []
            boundaries = []
            for phase in phases:
                filename = label(phase)
                raw = z.read(f"{model}/{filename}.bin")
                log = z.read(f"{model}/{filename}.txt").decode("ascii")
                first, second = check_run(ctrl, raw, log, phase)
                boundaries.append((first, second))
                if model != "rtl":
                    req(raw == z.read("rtl/" + filename + ".bin"), f"gate mismatch {phase}")
                if phase == 0:
                    mutations(ctrl, raw)
                for start, length in [(first, 25252), (second, 10377)]:
                    counts.append(
                        (
                            sum(start <= t and t + 875 <= start + length for t in spi),
                            sum(start <= t and t + 500 <= start + length for t in serial),
                        )
                    )
            print(
                f"PASS {model}: {len(phases)} reload schedule(s) and one control. 224,100 clocks each."
            )
            if phases == PHASES:
                coverage = [
                    tuple(len({x % n for x in times}) for n in (1600, 50, 4))
                    for times in zip(*boundaries)
                ]
                req(coverage == [(64, 50, 4), (63, 25, 1)], "unexpected phase coverage")
            check_shared(z, model)
            for index, name in enumerate(["I2C to Modbus", "Modbus to I2C"]):
                a, b = zip(*counts[index::2])
                sa = str(a[0]) if len(a) == 1 else f"{min(a)}–{max(a)}"
                sb = str(b[0]) if len(b) == 1 else f"{min(b)}–{max(b)}"
                print(f"  {name}: {sa} whole SPI transfers and {sb} UART bytes during reload.")
        if "gates" in models:
            print("PASS All functional gate captures match RTL, including pins 0 and 1.")
    print("PASS 52D3 to BA17. Peer pads and enables matched. Four negative controls rejected.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("packet", nargs="?", type=Path, default=HERE / "captures.zip")
    p.add_argument("--one", action="store_true", help="Expect just offset zero plus a control")
    p.add_argument("--rtl-only", action="store_true", help="Expect no gate recordings")
    args = p.parse_args()
    inspect(
        args.packet, [0] if args.one else PHASES, ["rtl"] if args.rtl_only else ["rtl", "gates"]
    )
