# SPDX-License-Identifier: Apache-2.0
"""Reconstruct the reader's samples from public pin transitions. Standard library only."""
from bisect import bisect_right
from hashlib import sha256
import json
from pathlib import Path
import random
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
MANIFEST = ROOT / "results/build7/census/delay-inputs.json"
BRIDGE = ROOT / "examples/build7/bridge/current-gates.json"
LOADER = HERE.parent / "hx711_timing/loader_tasks.vh"
US = 1_000_000  # picoseconds
ORIGIN = 154_475_596
END = 1230 * US
COUNTS = (25, 25, 26, 26, 26, 25, 25)
WORDS = (0x923456,) * 4 + (0x61C387,) * 2 + (0x923456,)
REQUESTS = [(14 * US + j * 21_500_000, (197 * j + 71) % 256) for j in range(55)]


def require(ok, why):
    if not ok:
        raise ValueError(why)


def schedule():
    edges, wires = random.Random(0xA71), random.Random(0xB72)
    for frame, count in enumerate(COUNTS, 1):
        for bit in range(count):
            for half in (0, 1):
                t = (
                    20_000_001
                    + (frame - 1) * 170 * US
                    + 5_000_800 * bit
                    + 2_500_000 * half
                )
                delay = wires.randint(6000, 10000) + (25000 if frame == 6 else 0)
                yield t + edges.randint(-2000, 2000), 1 - half, delay


def stimulus():
    return "".join(f"{t} {v} {d}\n" for t, v, d in schedule()).encode()


def clock_edges():
    # Count from power-up, including the loader. Capture begins at a falling edge.
    t = cycle = 0
    jitter = (200, -100, 50, -200, 100, -50, -150, 150)
    while t < ORIGIN + END:
        t += 20002 + jitter[cycle % 8]
        cycle += 1
        if ORIGIN <= t - 10000 < ORIGIN + END:
            yield t - 10000 - ORIGIN


def append(line, t, value):
    if not line or value != line[-1][1]:
        require(not line or t > line[-1][0], "multiple transitions at one timestamp")
        line.append((t, value))


def level(line, t):
    return line[bisect_right(line, (t, 1)) - 1][1]


def parse(data, loaded):
    clocks, source, returned, drive = [], [], [], []
    pins = [[] for _ in range(8)]
    last = -1
    for row in data.splitlines():
        when, name, *values = row.split()
        t = int(when)
        require(last <= t <= END and last < END, "trace order")
        last = t
        if name == b"C":
            require(values == [b"1"], "clock")
            clocks.append(t)
        elif name in (b"R", b"D"):
            (v,) = values
            require(v in (b"0", b"1"), "unknown level")
            (source if name == b"R" else returned).append((t, int(v)))
        elif name == b"P":
            host, out, oe = (int(val, 16) for val in values)
            require(host & 0x9A == 0x82, "host defaults")
            require(oe in ((0x92, 0x9A) if loaded else (0x02,)), "pin ownership")
            append(drive, t, (oe >> 3) & 1)
            pads = (out & oe) | (host & ~oe)
            for i in range(8):
                append(pins[i], t, (pads >> i) & 1)
        else:
            require(name == b"E" and t == END and values == [b"0"], "end of run")
    require(name == b"E" and drive[0] == (0, 0), "incomplete recording")
    require(clocks == list(clock_edges()), "core phase or period changed")
    require(source == [(0, 0)] + [(t, v) for t, v, _ in schedule()], "clock at reader")
    require(
        pins[0] == [(0, 0)] + [(t + d, v) for t, v, d in schedule()], "clock at chip"
    )
    return pins, drive, source, returned


def reader(source, arrived, chip, returned, busy=()):
    require(chip[0] == (0, 1), "initial DOUT")
    require(returned == [(0, 1)] + [(t + 10000, v) for t, v in chip[1:]], "return wire")
    changes, tails, late, concurrent = [], [], [], []
    paths = {}
    # Account for the entire DOUT history. Each conversion starts with
    # one ready transition. Repeated bits must cause no transition.
    k = j = 1
    last_fall = 0
    for frame, (count, word) in enumerate(zip(COUNTS, WORDS), 1):
        ready, value = returned[j]
        require(last_fall < ready <= source[k][0] - 100000 and value == 0, "ready")
        j += 1
        for pulse in range(1, count + 1):
            rise, fall = source[k][0], source[k + 1][0]
            expected = (word >> (24 - pulse)) & 1 if pulse <= 24 else 1
            if value != expected:
                t, value = returned[j]
                require(arrived[k][0] < chip[j][0] < t < fall, "early or late return")
                require(value == expected, "wrong transition")
                entry = (t - rise, frame, pulse)
                paths[entry] = dict(
                    launch_ps=rise,
                    incoming_ps=arrived[k][0] - rise,
                    chip_ps=chip[j][0] - arrived[k][0],
                    return_ps=t - chip[j][0],
                    returned_ps=t,
                    expected=expected,
                    sampled_at_100ns=level(returned, rise + 100000),
                )
                (changes if pulse <= 24 else tails).append(entry)
                if (
                    frame != 6
                    and pulse <= 24
                    and any(lo <= rise < t < hi for lo, hi in busy)
                ):
                    concurrent.append(entry)
                j += 1
            require(
                level(returned, fall - 1) == expected, "wrong bit before falling edge"
            )
            if level(returned, rise + 100000) != expected:
                require(frame == 6 and pulse <= 24, "wrong bit at 100 ns")
                late.append(pulse)
            k += 2
            last_fall = fall
    require(
        j + 1 == len(returned)
        and last_fall < returned[j][0] < END
        and returned[j][1] == 0,
        "unexplained transitions or missing final ready",
    )
    regular = [e for e in changes if e[1] != 6]
    stress = [e for e in changes if e[1] == 6]
    require(
        late and late == [p for delay, _, p in stress if delay > 100000], "late control"
    )
    return dict(
        data_samples=24 * (len(COUNTS) - 1),
        concurrent_changes=len(concurrent),
        concurrent_latest_ps_frame_pulse=list(max(concurrent)) if concurrent else None,
        changed_bits=len(regular),
        latest_ps_frame_pulse=list(max(regular)),
        latest_path=paths[max(regular)],
        tail_changes=len(tails),
        latest_tail_ps=max(tails)[0],
        stress_samples=24,
        stress_changes=len(stress),
        late_pulses=late,
        stress_latest_ps_frame_pulse=list(max(stress)),
        stress_latest_path=paths[max(stress)],
    )


def crc(value):
    remainder = value << 8
    for i in reversed(range(8)):
        if remainder & (256 << i):
            remainder ^= 0x107 << i
    return remainder


def serial(pins, drive, loaded):
    clock, _, mosi, miso, alarm, sck, cs, tx = pins
    selects, clocks, payload = [(0, 1)], [(0, 0)], [(0, 0)]
    for start, request in REQUESTS:
        selects.extend([(start, 0), (start + 17_500_000, 1)])
        for b in range(16):
            t = start + (b + (b >= 8)) * US
            append(payload, t, (request >> (7 - b)) & 1 if b < 8 else 0)
            clocks.extend([(t + US // 2, 1), (t + US, 0)])
    require((cs, sck, mosi) == (selects, clocks, payload), "SPI stimulus")
    if not loaded:
        require(
            alarm == miso == drive == [(0, 0)] and tx == [(0, 1)], "unexpected activity"
        )
        return None, []
    require(len(alarm) == 3 and alarm[0] == (0, 0), "alarm count")
    on, off = alarm[1][0], alarm[2][0]
    i = 2 * sum(COUNTS[:3])
    require(
        clock[i + 48][0] < on < clock[i + 49][0]
        and clock[i + 50][0] < off < clock[i + 51][0],
        "stale word alarm",
    )
    require(
        len(drive) == 2 * len(REQUESTS) + 1 and tx[0] == (0, 1),
        "SPI drive count or UART idle",
    )
    # Check every UART transition against 8N1 framing, allowing 10 ns
    # for accumulated period error, jitter and unequal rising/falling delays.
    overlap = 0
    spi_intervals, uart_intervals = [], []
    pos = 1
    for index, (start, value) in enumerate(REQUESTS):
        enable, release = drive[2 * index + 1][0], drive[2 * index + 2][0]
        require(
            start <= enable < start + US // 2
            and start + 17_500_000 <= release < start + 18 * US,
            "MISO window",
        )
        spi_intervals.append((enable, start + 17_500_000))
        reply = [start + 9_500_000 + k * US for k in range(8)]
        for k, t in enumerate(reply):
            require(level(miso, t) == ((crc(value) >> (7 - k)) & 1), "SPI CRC")
            a = bisect_right(miso, (t - 20000, -1))
            require(a == len(miso) or miso[a][0] > t + 20000, "MISO moved at sample")
        for n, byte in enumerate((value, crc(value))):
            t0 = tx[pos][0]
            require(
                start + (8 + 10 * n) * US <= t0 < start + (10 + 10 * n) * US,
                "UART start",
            )
            bits = [0] + [(byte >> k) & 1 for k in range(8)] + [1]
            for k, val in enumerate(bits):
                if k == 0 or bits[k - 1] != val:
                    t, bit = tx[pos]
                    require(abs(t - t0 - k * US) <= 10000 and bit == val, "UART byte")
                    pos += 1
            require(pos == len(tx) or tx[pos][0] >= t0 + 10 * US - 10000, "UART stop")
            # Leave the same 10 ns tolerance at the end of the stop bit.
            end = t0 + 10 * US - 10000
            uart_intervals.append((t0, end))
            overlap += sum(on <= t < off and t0 <= t < end for t in reply)
    # Transmission of one CRC can overlap the next SPI request.
    busy = [
        (max(a, c), min(b, d))
        for a, b in spi_intervals
        for c, d in uart_intervals
        if a < d and c < b
    ]
    require(pos == len(tx) and overlap, "UART drain or no alarm overlap")
    return (
        dict(
            requests=len(REQUESTS),
            uart_bytes=2 * len(REQUESTS),
            overlap_samples=overlap,
            alarm_ps=[on, off],
        ),
        busy,
    )


def match(one, four):
    require(one == four, "DOUT histories differ")


def controls(source, arrived, chip, returned):
    """Move the same transition at both ends, keeping the 10 ns wire exact."""
    rise = source[1][0]
    for shift in (100000, 100001):
        altered = chip.copy()
        seen = returned.copy()
        altered[2] = (rise + shift - 10000, 1)
        seen[2] = (rise + shift, 1)
        try:
            reader(source, arrived, altered, seen)
        except ValueError as err:
            require(shift == 100001 and str(err) == "wrong bit at 100 ns", str(err))
        else:
            require(shift == 100000, "missed a late bit")
    altered = chip.copy()
    seen = returned.copy()
    altered[2] = (chip[2][0] + 1, 1)
    seen[2] = (returned[2][0] + 1, 1)
    reader(source, arrived, altered, seen)
    try:
        match(returned, seen)
    except ValueError:
        return
    raise ValueError("missed a 1 ps shift")


def inspect(packet):
    meta = json.loads(MANIFEST.read_bytes())
    ref = json.loads(BRIDGE.read_bytes())["captured_sha256"]
    freeze = ROOT / "experiments/build7/blind/freeze.json"
    kit = json.loads(freeze.read_bytes())["physical_zip"]
    sources = [
        HERE / "reader.sv",
        HERE / "replay.py",
        Path(__file__).resolve(),
        LOADER,
        MANIFEST,
        BRIDGE,
    ]
    files = {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in sources
    }
    reports = {}
    with ZipFile(packet) as z:
        require(
            len(z.namelist()) == len(set(z.namelist())) == 17, "recording inventory"
        )
        hashes = {name: sha256(z.read(name)).hexdigest() for name in z.namelist()}
        for i in range(4):
            name = f"e{i}.hex"
            require(hashes[name] == ref["stale/" + name], name)
        require(z.read("schedule.txt") == stimulus(), "schedule")
        for corner, view in meta["views"].items():
            for arm, count in (("one", 1), ("four", 4)):
                prefix = f"{corner}/{arm}/"
                log = z.read(prefix + "run.log").decode("ascii").splitlines()
                require(
                    log.pop() == f"PASS running={count} origin={ORIGIN}",
                    "engine status",
                )
                require(
                    len(log) == len(set(log)) == view["skipped_sections"] == 3044
                    and all(
                        line.startswith(f"SDF WARNING: {corner}.sdf:")
                        and line.endswith(" TIMINGCHECK not supported.")
                        for line in log
                    ),
                    "unexpected annotation diagnostics",
                )
                pins, drive, src, dout = parse(
                    z.read(prefix + "events.txt"), count == 4
                )
                bridge, busy = serial(pins, drive, count == 4)
                timing = reader(src, pins[0], pins[1], dout, busy)
                if count == 1:
                    baseline = (pins[1], dout)
                else:
                    require(
                        timing["concurrent_changes"] > 0,
                        "no data changes during SPI and UART",
                    )
                    bridge["concurrent_changes"] = timing.pop("concurrent_changes")
                    bridge["concurrent_latest_ps_frame_pulse"] = timing.pop(
                        "concurrent_latest_ps_frame_pulse"
                    )
                    match(baseline, (pins[1], dout))
                    controls(src, pins[0], pins[1], dout)
                    reports[corner] = dict(
                        sdf_sha256=view["adapted"],
                        bridge=bridge,
                        both_arms=timing,
                        matched_dout_edges=len(dout) - 1,
                    )
    return dict(
        physical_sha256=kit, inputs_sha256=files, traces_sha256=hashes, corners=reports
    )


def main():
    result = inspect(HERE / "captures.zip")
    expected = json.loads((HERE / "results.json").read_bytes())
    del expected["simulator"]
    require(result == expected, "recording digest or result differs")
    for name, report in result["corners"].items():
        r = report["both_arms"]
        b = report["bridge"]
        latest = r["latest_ps_frame_pulse"][0] / 1000
        print(
            f"{name}: one and four match, {r['data_samples']} bits on time,"
            f" {r['changed_bits']} changing, latest {latest:.3f} ns,"
            f" {len(r['late_pulses'])} late in frame 6,"
            f" {b['requests']} SPI requests, {b['uart_bytes']} UART bytes"
        )
    print(
        "PASS. In every pair the 100.001 ns deadline control and a 1 ps shift were detected."
    )


if __name__ == "__main__":
    main()
