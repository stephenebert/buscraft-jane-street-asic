# SPDX-License-Identifier: Apache-2.0
"""Reconstruct the SPI CRC replies from the original 50 MHz pin recordings."""
from collections import defaultdict
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from examples.build6.serial.spi import crc8  # noqa: E402

DATA = ROOT / "results/build7/certificates"
HALVES = range(165_000, 200_000, 5_000)  # picoseconds
GRID = list(product(HALVES, (0, 6250, 12500, 18750), (0, 127, 255, 165)))


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def decode(events, half, phase, request):
    """Time each reply sample from the prior MISO change to the following one."""
    start = events[0][0]
    require((start - 10_001 - phase) % 20_000 == 0, "wrong launch phase")
    require(events[0][1] in ("100z00", "101z00") and events[-1][1] == "100z00", "idle or release")
    edges, samples, changes = [], [], []
    previous, last = events[0]
    for t, pins in events[1:]:
        # The five fields are CS, SCLK, MOSI, remote MISO and local output enables.
        require(t >= previous and pins[4:] in ("00", "02"), "time or pin ownership")
        if pins[3] != last[3]:
            changes.append(t)
        if pins[1] != last[1]:
            require(pins[0] == "0", "clock outside selection")
            edges.append(t)
            if pins[1] == "1":
                require(pins[4:] == "02" and pins[3] in "01", "undriven sample")
                samples.append((t, pins[2], pins[3]))
        previous, last = t, pins
    require(edges == [start + 1_600_000 + i * half for i in range(32)], "SPI clock")
    byte = int("".join(x for _, x, _ in samples[:8]), 2)
    require(byte == request, "wrong request")
    # Normal polynomial division, independent of the firmware's reflected shifts.
    crc = byte
    for _ in range(8):
        crc = ((crc << 1) & 255) ^ (7 if crc & 128 else 0)
    bits = "".join(y for _, _, y in samples[8:])
    require(int(bits, 2) == crc, "wrong CRC")
    setup, hold = [], []
    for t, _, _ in samples[8:]:
        setup.append(t - max(u for u in changes if u <= t))
        hold.append(min(u for u in changes if u >= t) - t)
    return bits, setup, hold


def frames(raw, grid, status):
    blocks = raw.decode().split("B ")[1:]
    require(len(blocks) == len(grid), "missing trial")
    for i, (block, params) in enumerate(zip(blocks, grid)):
        head, *lines, end = block.splitlines()
        require(tuple(map(int, head.split())) == (i, *params), "unexpected trial")
        events = []
        for line in lines:
            tag, trial, t, *pins = line.split()
            require(tag == "E" and int(trial) == i and len(pins) == 5, "event")
            events.append((int(t), "".join(pins)))
        tag, trial, t, oe, state = end.split()
        require((tag, int(trial), oe, state) == ("Z", i, "00", status), "final status")
        require(int(t) - events[0][0] == 2_400_000 + 32 * params[0], "frame duration")
        yield i, params, events


def controls(events, params):
    # Work on the pin events, after checking the archive hashes.
    inverted = [(t, pins[:3] + pins[3].translate(str.maketrans("01", "10")) + pins[4:])
                for t, pins in events]
    try:
        decode(inverted, *params)
    except ValueError as exc:
        require(str(exc) == "wrong CRC", "wrong failure for inverted MISO")
    else:
        raise ValueError("inverted reply accepted")

    # Delay the first 0-to-1 MISO change by one core clock. The byte stays correct.
    delayed = events.copy()
    i = next(i for i, (_, pins) in enumerate(events) if pins[3] == "1")
    t, pins = delayed[i]
    delayed[i] = (t + 20_000, pins)
    bits, setup, hold = decode(delayed, *params)
    require(bits == "11110011" and 5000 <= min(setup + hold) < 50_000,
            "missed late first bit")


def check():
    inputs = json.loads((DATA / "inputs.json").read_bytes())
    image = DATA / "spi-target.hex"
    packet = DATA / "prior-captures.zip"
    for path in (image, packet):
        require(sha256(path.read_bytes()).hexdigest() == inputs[str(path.relative_to(ROOT))],
                f"changed input {path.name}")
    require(image.read_bytes() == "".join(f"{w:04x}\n" for w in crc8().words).encode(),
            "assembled firmware differs from the recorded image")
    views = json.loads((DATA.parent / "census/delay-inputs.json").read_bytes())["views"]
    rows = defaultdict(list)
    with ZipFile(packet) as archive:
        for view, model in views.items():
            raw = archive.read(view + "/crc.pins")
            receipt = json.loads(archive.read(view + "/checked.json"))
            require(receipt["image"] == sha256(image.read_bytes()).hexdigest()
                    and receipt["sha256"] == sha256(raw).hexdigest()
                    and receipt["sdf"] == model["adapted"], "wrong image, capture or delay view")
            require(len(receipt["rows"]) == len(GRID), "missing grade")
            misses = set()
            for i, params, events in frames(raw, GRID, "21"):
                old = receipt["rows"][i]
                bits, setup, hold = decode(events, *params)
                half, phase, byte = params
                errors = [k for k, times in (("setup", setup), ("hold", hold)) if min(times) < 50_000]
                require(old == dict(id=i, half_ps=half, phase_ps=phase, request=byte,
                                    expected=int(bits, 2), bits=bits, min_setup_ps=min(setup),
                                    min_hold_ps=min(hold), errors=errors), "recorded grade changed")
                if params == (195_000, 0, 255):
                    controls(events, params)
                if half == 190_000 and errors:
                    require(setup[0] >= 50_000 and min(hold) >= 50_000, "unexpected failure")
                    misses.add((phase, byte))
                rows[half].append((setup[0], min(setup[1:]), min(hold)))
            require(misses == {(0, 0xFF), (0, 0xA5)}, "changed misses at 190 ns")
    print("Half (ns)   MHz     50 ns   5 ns    First setup   Later setup   Hold (ns)")
    for half in HALVES:
        group = rows[half]
        require(len(group) == 48, "incomplete grid")
        original, alternate = (sum(min(r) >= limit for r in group) for limit in (50_000, 5000))
        first, later, hold = (min(column) / 1000 for column in zip(*group))
        print(f"{half // 1000:5d}     {500_000 / half:.3f}    {original:2}/48   {alternate:2}/48"
              f"      {first:6.3f}        {later:6.3f}       {hold:7.3f}")
    print("PASS  336 replies. Original grades match. Inversion and timing controls detected.")


if __name__ == "__main__":
    check()
