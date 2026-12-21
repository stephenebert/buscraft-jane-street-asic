# SPDX-License-Identifier: Apache-2.0
"""Reconstruct the twelve Linux driver results from the pin and console recordings."""
from bisect import bisect_left
from collections import Counter, defaultdict
import csv
from io import StringIO
import json
import re
import sys
from zipfile import ZipFile

if sys.version_info < (3, 10) or not __debug__:
    sys.exit("Use Python 3.10 or later without -O so the original draw checks run.")

import records
from records import ARMS, HERE, MODELS, digest
from corpus import decode, require

H = 1320  # ns per bus half-period
FAULTS = {2: "stale", 4: "flip", 6: "nack"}
SCHEDULE = "abbaabb"
SAMPLE = re.compile(r"MATRIX_SAMPLE (\d+) errno=(\d+)(?: value=(-?\d+))? ms=(\d+)")


def trace(raw):
    """Separate the sample pulse on UIO2 and latched alarm on UIO5 from SDA/SCL."""
    reader = csv.reader(raw.decode().splitlines())
    require(next(reader) == ["ns", "host", "drive", "pads", "oe"], "pin header")
    rows, stops, pulses, clears = [], [], [], []
    alarms = {}
    host = pads = 3
    for stamp, *pins in reader:
        t = int(stamp)
        h, drive, p, oe = (int(x, 16) for x in pins)
        require(h in range(8) and drive == 7 ^ (h & 1) and oe in (32, 33), "pin ownership")
        require(not drive & oe and p & ~32 == h & ~oe, "contention or SDA driven high")
        if (h | host) & 4:
            require(h & 3 == p & 3 == 3, "sample pulse during transfer")
        if (h ^ host) & 4:
            if h & 4:
                require(t == (stops[-1][0] + 2 * H if stops else 3) + H, "sample onset")
                pulses.append(t)
            else:
                require(t == pulses[-1] + 3 * H, "sample width")
        phase = len(pulses)
        if (p ^ pads) & 32:
            if p & 32:
                require(phase and phase not in alarms and not h & 4, "extra or early alarm")
                alarms[phase] = t
            else:
                require(h & 4 and phase - 1 in alarms, "alarm cleared before next sample")
                clears.append(phase - 1)
        if (host, h) == (2, 3):  # STOP
            stops.append((t, phase, p >> 5))
        rows.append((t, h & 3, oe & 1))
        host, pads = h, p
    require(clears == list(alarms) and host == pads == 3, "uncleared alarm or busy bus")
    wire = decode(rows)
    require(wire.host[1] == (3 + 3 * H, 2), "first START")
    return wire, stops, pulses, alarms


def measurements(pins, transactions, item, faults):
    wire, stops, pulses, alarms = trace(pins)
    clocks = [t for t, _ in wire.rises]
    words = {key: bytes.fromhex(item[key]) for key in ("a", "b")}
    aux = {int(k, 16): bytes.fromhex(v).ljust(2, b"\0") for k, v in item["aux"].items()}
    flip = bytes([words["a"][0] ^ 0x20]) + words["a"][1:]
    changed = {"stale": words["a"], "flip": flip, "nack": None}
    reads = defaultdict(list)
    probe = []
    for seq, (call, stop, tx) in enumerate(zip(wire.calls, stops, transactions, strict=True), 1):
        t, phase, alarm = stop
        cmd, rx = call.command, call.reply
        at = f"transfer {seq}, sample {phase}"
        require(call.address == item["addr"] and cmd.hex() == tx["tx"], at + " request")
        require((rx.hex() if rx is not None else None) == tx["rx"], at + " reply")
        require((seq, phase, t + 2 * H, alarm) == (tx["seq"], tx["phase"], tx["ns"], tx["alarm"]),
                at + " sequence, strobe, time or latched output")
        require(phase <= len(SCHEDULE) and (rx is None or tx["n"] == len(rx)), at + " length")
        if not phase:
            probe.append(tx)
        pointer = cmd[0]
        if rx == b"":
            if pointer in aux:
                aux[pointer] = cmd[1:] + aux[pointer][len(cmd)-1:]
        elif pointer != item["reg"]:
            require(rx == aux.get(pointer, b"\0\0")[:tx["n"]], at + " auxiliary reply")
        else:
            nominal = words[SCHEDULE[phase-1]] if phase else words["a"]
            want = changed[faults[phase]] if phase in faults else nominal
            require(len(cmd) == 1 and tx["n"] == len(nominal) and rx == want, at + " measurement")
            if phase in faults and not reads[phase]:
                # Locate the ACK clock for the first changed byte, or the address NACK.
                # The final rise before STOP sets up STOP. LTC2990 first differs in byte two.
                if rx is None:
                    edge = clocks[bisect_left(clocks, t) - 2]
                else:
                    byte = next(i for i, value in enumerate(rx) if value != nominal[i])
                    edge = clocks[call.data_start + 9 * byte + 8]
                require(phase in alarms and edge <= alarms[phase] < edge + H, at + " alarm timing")
            reads[phase].append("NACK" if rx is None else rx.hex())
        require(alarm == int(phase in faults and bool(reads[phase])), at + " alarm state")
    require(len(pulses) in (0, 7) and set(reads) == set(range(1, len(pulses) + 1)), "read coverage")
    require(set(alarms) == (set(faults) if pulses else set()), "alarms by sample")
    return reads, alarms, probe


def linux(console, driver):
    lines = [line for line in console.decode().splitlines() if line.startswith("MATRIX_")]
    require(lines[0] == "MATRIX_DRIVER " + driver, "bound driver")
    if lines[1:] == ["MATRIX_FIXTURE_ERROR expected one sensor input", "MATRIX_GUEST_EXIT 1"]:
        return []
    require(lines[1] == "MATRIX_ATTRIBUTE temp1_input" and len(lines) == 11 and
            lines[-2:] == ["MATRIX_GUEST_COMPLETE", "MATRIX_GUEST_EXIT 0"], "guest completion")
    samples = []
    for i, line in enumerate(lines[2:-2], 1):
        match = SAMPLE.fullmatch(line)
        require(match and int(match[1]) == i, line)
        errno, value, when = int(match[2]), match[3], int(match[4])
        require((errno == 0) == (value is not None), line)
        samples.append((errno, int(value) if value is not None else None, when))
    return samples


def boot(z, item, model, arm):
    name = item["name"]
    folder = f"cases/{name}/{model}-{arm}/"
    run = json.loads(z.read(folder + "run.json"))
    console = z.read(folder + "linux-console.log")
    samples = linux(console, item["driver"])
    pins = z.read(folder + "pins.csv")
    raw = z.read(folder + "exchanges.jsonl")
    tx = [json.loads(s) for s in raw.splitlines()]
    faults = FAULTS if arm == "challenge" else {}
    reads, alarms, probe = measurements(pins, tx, item, faults)
    require(len(samples) == len(reads), "sample count")
    if not samples:
        require(run["outcome"] == "exception" and folder + "vote.txt" not in z.namelist(), "fixture exit")
        require([x["tx"] for x in probe] == ["0700", "0600", "0810", "01f8"]
                and all(x["n"] == 0 for x in probe), "setup writes")
    else:
        require(run["outcome"] == "complete" and z.read(folder + "vote.txt") == b"VOTE 0\n", "final vote")
        for i, (errno, value, _) in enumerate(samples, 1):
            if i not in faults:
                require((errno, value) == (0, item["m" + SCHEDULE[i-1]]), f"clean sample {i}")
        if name == "emc2103" and faults:
            require(b"reg 0x00, err -121" in console, "EMC2103 warning")
    return dict(samples=samples, probe=probe, count=len(tx), reads=reads, alarms=alarms,
                pins=pins, transactions=raw)


def check_driver(z, item, out, delays):
    name = item["name"]
    cases = {}
    for model in MODELS:
        for arm in ARMS:
            try:
                cases[model, arm] = boot(z, item, model, arm)
            except (KeyError, IndexError, ValueError) as exc:
                raise ValueError(f"{name} {model}-{arm}: {exc}") from exc
        require(cases[model, "clean"]["probe"] == cases[model, "challenge"]["probe"], name + " probe")
    for arm in ARMS:
        rtl, gates = [cases[m, arm] for m in MODELS]
        for field in ("pins", "transactions"):
            require(rtl[field] == gates[field], name + " " + arm + " " + field)
        require([s[:2] for s in rtl["samples"]] == [s[:2] for s in gates["samples"]], name + " sysfs")

    passed = all(case["samples"] for case in cases.values())
    status = "pass" if passed else "fail"
    for (model, arm), case in cases.items():
        start = [name, status, model, arm]
        samples = case["samples"]
        if not samples:
            out.writerow(start + ["unavailable", "", "no temp1_input", 0] + [""] * 7)
        for phase, (errno, value, when) in enumerate(samples, 1):
            if phase > 1:
                delays[model].append(when - samples[phase-2][2])
            replies = case["reads"][phase]
            event = FAULTS.get(phase, "clean") if arm == "challenge" else "clean"
            out.writerow(start + [phase, item["m" + SCHEDULE[phase-1]], event, len(replies),
                                  f"0x{item['reg']:02x}", " ".join(replies), int(phase in case["alarms"]),
                                  case["alarms"].get(phase), errno, value, when])
    return [cases["rtl", arm] for arm in ARMS]


def score(z, entries):
    csv_text = StringIO(newline="")
    out = csv.writer(csv_text)
    out.writerow("driver row_verdict model arm sample nominal_mC event primary_reads requested_pointer "
                 "raw_replies_wire_hex alarm alarm_ns errno sysfs_mC qemu_completion_ms".split())
    totals, nack, delays = Counter(), {}, defaultdict(list)
    failed = []
    print("\nDriver      Row    Transfers   Clean A/B (m°C)    Stale      Flip   Missing ACK   Recovery")
    for name, item in entries.items():
        clean, test = check_driver(z, item, out, delays)
        count = clean["count"] + test["count"]
        totals["transfers"] += count
        if not (clean["samples"] and test["samples"]):
            failed.append(name)
            print(f"{name:11} fail   {count:>9}   bound, no temp1_input")
            continue
        for case in (clean, test):
            totals["flagged"] += len(case["alarms"])
            totals["clean"] += len(case["samples"]) - len(case["alarms"])
            totals["bad_reads"] += sum(len(case["reads"][i]) for i in case["alarms"])
        a, b = [s[1] for s in clean["samples"][:2]]
        nack[name] = test["samples"][5][:2]
        results = [f"errno {e}" if e else str(v) for e, v, _ in test["samples"]]
        print(f"{name:11} pass   {count:>9}   {a:>6}/{b:<6}   {results[1]:>8}  {results[3]:>8}"
              f"  {results[5]:>12}   {results[6]:>8}")

    require(csv_text.getvalue().encode() == (HERE / "samples.csv").read_bytes(), "sample table")
    require(failed == ["ltc2991"] and len(nack) == 11, "row results")
    require(totals == Counter(transfers=742, flagged=33, clean=121, bad_reads=35), "panel totals")
    numbers = {driver: value for driver, (e, value) in nack.items() if not e}
    errors = sum(e == 121 for e, _ in nack.values())
    require(numbers == {"adm1029": -121000, "emc2103": 20500} and errors == 9, "missing ACK outcomes")
    print(f"\n{len(nack)}/{len(entries)} passed (threshold 10). All 24 RTL/gate pairs matched.")
    print(f"Per model: {totals['transfers']} transfers. {totals['flagged']} alarms for {totals['bad_reads']} "
          f"affected reads. No alarms in {totals['clean']} clean samples.")
    print(f"Missing ACK: {errors} reads returned errno 121. Successful reads (m°C): {numbers}.")
    for model, gaps in delays.items():
        print(f"{model} guest time between completions: {min(gaps)/1000:.2f} to {max(gaps)/1000:.2f} s.")


def main():
    path = HERE / "recordings.zip"
    require(digest(path.read_bytes()) == records.PACK, "recordings.zip")
    with ZipFile(path) as z:
        hashes = records.inputs(z)
        entries, locks = records.hand_ins(records.panel(), hashes)
        records.boots(z, entries, locks, hashes)
        score(z, entries)


if __name__ == "__main__":
    main()
