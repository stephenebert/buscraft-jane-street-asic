"""Verify the archived GPIO and HX711 evidence. Only the standard library is needed."""

import csv
from hashlib import sha256
from io import BytesIO, StringIO
import json
import re
from bisect import bisect_right
from pathlib import Path
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
COMMIT = "c912c0c963de8cfd561de2f7711a06eb3a623f6c"
ARCHIVE = "fb1bc43755038160d5bab6470be0ac1680d4021498b5ba68b55b31f24c6e97ad"

GPIO = [(driver, case) for driver in ("ds1621", "lm77")
        for case in ("disconnect", "positive", "zero", "patched")]
GPIO += [("ds1621", "delay-" + release) for release in ("7.3.8", "7.4.0")]
HX = [(run, profile) for run in (1, 2, 3) for profile in ("nominal", "stale")]


def check(condition, message):
    if not condition:
        raise ValueError(message)


def rows(files, name):
    delimiter = "\t" if name.endswith(".tsv") else ","
    table = csv.reader(files[name].decode("ascii").splitlines(), delimiter=delimiter)
    next(table)
    return list(table)


def numbers(files, name):
    return [tuple(map(int, row)) for row in rows(files, name)]


def decode(samples):
    """Return one segment per START, retaining the ninth bit of every byte."""
    start = None
    clock, data = 1, 1
    out = []
    for seq, scl, sda in samples:
        if clock and scl and sda != data:
            if start is not None:
                # A transition into STOP or repeated START can add one rising edge.
                check(len(bits) >= 9 and len(bits) % 9 <= 1, "incomplete byte")
                octets = [int(bits[i:i + 8], 2) for i in range(0, len(bits) - 8, 9)]
                out.append((start, seq, bytes(octets).hex(), bits[8::9], sda))
                start = None
            if not sda:
                start, bits = seq, ""
        elif not clock and scl and start is not None:
            bits += str(sda)
        clock, data = scl, sda
    check(start is None, "missing STOP")
    return out


def check_bus(files):
    calls = numbers(files, "transport.tsv")
    pins = numbers(files, "pins.csv")
    switch = numbers(files, "fixture.tsv")
    readings, transitions, samples = {}, [], {}
    last_ns, connected = 0, 1
    for ns, seq, sd, sc, dd, dc, da, cl, alarm, link, chip_da, chip_cl in pins:
        check(ns >= last_ns and not alarm, "pin time or watcher alarm")
        check((da, cl) == (sd * (1 - dd * link), sc * (1 - dc * link)), "host bus")
        check((chip_da, chip_cl) == ((1 - dd) * (sd if link else 1),
                                     (1 - dc) * (sc if link else 1)), "target bus")
        if connected != link:
            check(da == cl == chip_da == chip_cl == 1, "switch while busy")
            transitions.append((seq, ns + 640, link))
        if not link:
            check(chip_da == chip_cl == 1, "open switch")
        readings[seq, ns] = sc, sd, cl, da, alarm
        samples[ns] = seq, cl, da
        last_ns, connected = ns, link
    check(switch == transitions, "switch log")
    for index, (seq, ns, *state) in enumerate(calls, 1):
        steps = index + sum(i < index for i, _, _ in switch)
        check((seq, ns) == (index, steps * 640), "callback sequence or time")
        check(readings[seq, ns] == tuple(state), "GPIO reply vs pins")
    segments = decode(samples.values())
    check(segments == decode((r[0], r[4], r[5]) for r in calls), "I2C decode")
    return calls, switch, segments


def check_gpio(files, driver, case):
    ds = driver == "ds1621"
    opened = case not in ("positive", "zero")
    delay = int(case.startswith("delay"))
    release = case[6:] if delay else "7.4.0"
    variant = "patched" if case == "patched" else "stock"
    temp = 0 if case == "zero" else (28 if ds else 32)
    meta = json.loads(files["inputs.json"])
    calls, switches, segments = check_bus(files)
    expected = dict(linux=release, revision=COMMIT if release == "7.4.0" else "v7.3.8",
                    variant=variant, driver=driver, degrees=temp, model="rtl",
                    kernel_hz=100, clock_hz=50_000_000, retry_sleep_s=delay,
                    scenario="disconnect" if opened else "connected", pin_callbacks=len(calls))
    check(meta.items() >= expected.items(), "GPIO setup")
    readback = iter(rows(files, "readback.csv"))
    for engine, (name, count) in enumerate([("target", 164 if ds else 210), ("watch", 103)]):
        words = []
        for i in range(count):
            e, address, word = next(readback)
            check((int(e), int(address)) == (engine, i), "loader address")
            words.append(word + "\n")
        check(sha256("".join(words).encode()).hexdigest() == meta["sha256"][name], name)
    check(not list(readback), "extra readback")

    lines = iter(files["console.txt"].decode("ascii").splitlines())

    def expect(line):
        check(next(lines) == line, "expected " + line)

    expect(f"PIN_BOOT {release} {variant} {driver} 4")
    expect("i2c-gpio i2c-gpio.0: using lines 513 (SDA) and 512 (SCL)")
    expect(f"PIN_PATH {driver} /sys/bus/i2c/devices/0-0048/hwmon/hwmon0/temp1_input")
    marker = "DELAY" if delay else "IMMEDIATE"
    last = 240 if ds else 676  # Device discovery precedes the first read.
    counts, values, links = [], [], []
    previous_end = nacks = 0
    for i in range(1, 5):
        if i == 3:
            expect(f"PIN_{marker} {driver} 3")
        if opened and i in (2, 3):
            expect(f"PIN_LINK {i - 2} {last}")
            links.append((last, i - 2))
        expect(f"PIN_BEGIN {driver} {i}")
        clock, dev, read, begin, end = next(lines).split()
        check((clock, dev, int(read)) == ("PIN_CLOCK", driver, i), "read clock")
        gap = int(begin) - previous_end
        previous_end = int(end)
        check(previous_end > int(begin) and gap > 0, "guest time order")
        if i == 3:
            retry_gap = gap
            check(gap // 1_000_000_000 == delay, "retry time")
        elif i > 1:
            check(gap >= 9_000_000_000, "nine-second wait")
        label, read, lo, hi = next(lines).split()
        lo, hi = int(lo), int(hi)
        check((label, int(read), lo) == ("PIN_RANGE", i, last), "read boundary")
        counts.append(hi - lo)
        last = hi
        wire = [(word, acks, stop) for a, b, word, acks, stop in segments if lo < a <= b <= hi]
        if i == 2 and opened:
            nacks = len(wire)
            check(nacks == (4 if case == "patched" else 16 if ds else 24), "NACK count")
            check(wire == [("90", "1", 1)] * nacks and hi - lo == 43 * nacks, "open bus")
            value = "ENXIO" if case == "patched" else 0
        elif i == 3 and case not in ("patched", "delay-7.4.0"):
            check(lo == hi and not wire, "cached retry")
            value = values[-1]
        else:
            check(hi - lo == (743 if ds else 1170), "fresh callback count")
            # Register sequence includes a second LM77 temperature read.
            pairs = [("ac", "80"), ("aa", f"{temp:02x}00"), ("a2", "f600"), ("a1", "4b00")]
            if not ds:
                word = f"{temp * 16:04x}"
                pairs = [("00", word), ("03", "0500"), ("04", "ff60"),
                         ("05", "04b0"), ("02", "0020"), ("00", word)]
            fresh = []
            for register, data in pairs:
                fresh.extend([("90" + register, "00", 0),
                              ("91" + data, "0" * (len(data) // 2) + "1", 1)])
            check(wire == fresh, "fresh transfer")
            value = temp * 1000
        values.append(value)
        if value == "ENXIO":
            expect(f"PIN_READ_ERROR {driver} {i} 6")
        else:
            expect(f"PIN_READ {driver} {i} {value}")
    expect("PIN_GUEST_EXIT 0")
    check(not list(lines) and last == len(calls), "unaccounted GPIO data")
    check(links == [(seq, link) for seq, ns, link in switches], "switch boundaries")
    return dict(status="complete", values=values, units="mC", operations=len(calls),
                callbacks=counts, read2_nacks=nacks, retry_gap_ns=retry_gap)


def hx_signals(files):
    pins = [(int(t), int(s), int(d), int(oe, 16), int(p, 16))
            for t, s, d, oe, p in rows(files, "pins.csv")]
    times = [p[0] for p in pins]
    check(times == sorted(set(times)) and pins[0][1:3] == (0, 1), "HX711 start")
    edges, dout = [], []
    for i, (t, s, d, oe, p) in enumerate(pins):
        check(oe == 2 and p == d << 1, "DOUT drive")
        if i and s != pins[i - 1][1]:
            edges.append((t, s))
        if not i or d != pins[i - 1][2]:
            dout.append((t, d))

    ops = rows(files, "gpio.csv")
    clock_edges, polls = [], []
    prev, level = times[0], 0
    for n, (seq, op, cycles, t, s, d, reply) in enumerate(ops, 1):
        cycles, t = int(cycles), int(t)
        check(int(seq) == n and t == prev + cycles * 20000, "operation time")
        if op in ("H", "L"):
            check(cycles == 125, "half clock")
            if level != int(op == "H"):
                level = 1 - level
                clock_edges.append((prev + 1, level))
        elif cycles:
            check(op == "G" and cycles == 500000, "poll")
            polls.append((n, cycles, t))
        sample = pins[bisect_right(times, t) - 1]
        check(sample[1:3] == (int(s), int(d)) and int(s) == level, "GPIO vs pins")
        check(reply == (d if op == "G" else "K"), "GPIO reply")
        prev = t
    check(clock_edges == edges, "SCK transitions")
    pauses = rows(files, "pauses.csv")
    check(polls == [tuple(map(int, row[:3])) for row in pauses], "busy pauses")

    changes, monitor_dout = [], []
    alarm = 0
    previous_t = -1
    monitor = rows(files, "alarm.csv")
    for i, (t, a, oe, bits, event) in enumerate(monitor):
        t, a, bits = int(t), int(a), int(bits, 16)
        check(t > previous_t and int(oe, 16) == 0x12, "monitor timing or drive")
        d = (bits >> 1) & 1
        check(bits == (a << 4 | d << 1), "monitor pins")
        if not i or d != monitor_dout[-1][1]:
            monitor_dout.append((t, d))
        if a != alarm:
            changes.append(t)
        alarm, previous_t = a, t
        check(event == ("end" if i + 1 == len(monitor) else "sample"), "monitor end")
    check(not alarm and previous_t == prev and dout == monitor_dout, "monitor vs DOUT")
    return ops, changes


def check_hx(files, run, profile):
    meta = json.loads(files["inputs.json"])
    expected = dict(linux="7.4.0", revision=COMMIT, profile=profile, model="rtl",
                    clock_ns=20, half_cycles=125, poll_cycles=500000,
                    monitor_enabled=True, fast_conversion=False)
    check(meta.items() >= expected.items(), "HX711 setup")
    ops, changes = hx_signals(files)
    commands = "".join(op[1] for op in ops)
    lines = files["console.txt"].decode("ascii").splitlines()
    check(lines[0] == "HX711_BEGIN", "guest marker")
    reads = [line for line in lines if line.startswith("HX711_READ ")]
    status = dict(operations=len(ops), clocks=commands.count("H"))
    if (run, profile) == (2, "nominal"):
        check(lines[1:] == ["HX711_PROBE_TIMEOUT"], "probe timeout")
        check(commands == "L" and not changes, "activity during probe timeout")
        return dict(status="probe timeout", **status)
    check(lines[-2:] == ["TRANSPORT_ERRORS=0", "HX711_END"], "HX711 transport")
    if (run, profile) == (1, "stale"):
        check("IIO_NAME=" in lines and reads == [f"HX711_READ {c} 1" for c in "aabba"],
              "missing IIO files")
        check(commands == "Laabba" and not changes, "activity without IIO device")
        return dict(status="IIO absent", **status)

    check("IIO_NAME=hx711" in lines and "IIO_DRIVER=/sys/bus/platform/drivers/hx711-gpio"
          in lines, "IIO binding")
    if run > 1:
        check(lines[1] == "HX711_READY_POLLS=0", "guest readiness")
    # Each lower-case marker starts an application read. More than one
    # wire frame can belong to it when the driver switches channels.
    check(re.fullmatch(r"L(?:[ab]?GGGG(?:HLG)+){7}", commands), "frame format")
    selected = "a"
    words = {"a": 0x123456, "b": 0xe1c387}
    clocks, alarms, windows, requests, results = [], [], [], [], []
    for index, match in enumerate(re.finditer(r"([ab]?)GGGG((?:HLG)+)", commands), 1):
        if match[1]:
            requests.append(match[1])
            results.append(None)
        start = match.start(2)
        polls = ops[start - 4:start]
        check([int(p[2]) for p in polls] == [0, 500000, 500000, 0]
              and "".join(p[-1] for p in polls) == "1100", "readiness")
        frame = ops[start:match.end()]
        count = len(frame) // 3
        clocks.append(count)
        word = int("".join(p[-1] for p in frame[2:72:3]), 2)
        check(word == words["a" if profile == "stale" else selected], "DOUT word")
        if word != words[selected]:
            alarms.append(index)
            # Falling SCK starts one ps after the preceding H request completes.
            windows.append((int(frame[69][3]) + 1, int(frame[72][3]) + 1))
        selected = {25: "a", 26: "b"}[count]
        check(selected == requests[-1], "channel selection")
        results[-1] = word ^ 0x800000
    check(clocks == [25, 25, 26, 26, 26, 25, 25] and len(ops) == 568, "clocks")
    check("".join(requests) == "aabba", "read order")
    check(reads == [f"HX711_READ {c} 0 {v}" for c, v in zip(requests, results)], "IIO reads")
    check(len(changes) == 2 * len(windows), "alarm count")
    for (lo, hi), onset, end in zip(windows, changes[::2], changes[1::2]):
        check(lo < onset < hi and end - onset == 4860000, "alarm placement")
    for name in ("gpio.csv", "pins.csv", "alarm.csv"):
        check(sha256(files[name]).hexdigest() == meta["previous_gate_sha256"][name],
              "previous gate capture digest")
    return dict(status="complete", values=results, units="raw", frame_clocks=clocks,
                alarm_frames=alarms or "none", **status)


def process(data):
    check(sha256(data).hexdigest() == ARCHIVE, "captures.zip SHA-256")
    results = {}
    jobs = [(f"gpio/{d}-{c}", check_gpio, (d, c)) for d, c in GPIO]
    jobs += [(f"hx711/run{r}-{p}", check_hx, (r, p)) for r, p in HX]
    with ZipFile(BytesIO(data)) as z:
        names = z.namelist()
        check(len(names) == len(set(names)) == 6 * len(jobs), "archive contents")
        for case, verifier, args in jobs:
            files = {name.split("/", 2)[2]: z.read(name) for name in names
                     if name.startswith(case + "/")}
            try:
                check(len(files) == 6, "missing capture")
                results[case] = verifier(files, *args)
            except (ValueError, KeyError, IndexError, StopIteration) as error:
                raise ValueError(f"{case} failed ({error!r})") from error
    return results


def summary(results):
    out = StringIO()
    fields = ("case", "status", "values", "units", "operations", "callbacks",
              "read2_nacks", "retry_gap_ns", "clocks", "frame_clocks", "alarm_frames")
    writer = csv.DictWriter(out, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for case, row in results.items():
        writer.writerow(dict(case=case, **{
            k: " ".join(map(str, v)) if isinstance(v, list) else v for k, v in row.items()
        }))
    return out.getvalue()


def verify():
    results = process((HERE / "captures.zip").read_bytes())
    check(summary(results) == (HERE / "results.csv").read_text(encoding="ascii"),
          "results.csv disagrees with captures")
    gpio = [row for name, row in results.items() if name.startswith("gpio/")]
    complete = sum(row["status"] == "complete" for row in results.values())
    return dict(hwmon_reads=sum(len(row["values"]) for row in gpio),
                gpio_callbacks=sum(row["operations"] for row in gpio),
                hx711_complete=complete - len(gpio), hx711_setup_misses=len(results) - complete)


if __name__ == "__main__":
    print("PASS", verify())
