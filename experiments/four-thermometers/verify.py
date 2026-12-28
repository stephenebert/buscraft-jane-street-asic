# SPDX-License-Identifier: Apache-2.0
"""Check saved records in memory. No boot, simulator, or unpacking required."""

from collections import Counter
import csv
from hashlib import sha256
from io import StringIO
from itertools import product
import json
from pathlib import Path
import re
import sys
import zipfile

if sys.version_info < (3, 9) or not __debug__:
    sys.exit("Use Python 3.9 or later without -O.")

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PACK = "1ffad0b8eae53fc682791fba4832b0cd35c8c61729548b986adb365d82f02a0b"
ORIGINAL = "3d4d365f94a4d24b755f0bf18212c8d21eecae5765fb4961570418714b65b1dc"
CORNERS = {"nom_fast_1p32V_m40C": "116 104", "nom_typ_1p20V_25C": "156 134",
           "nom_slow_1p08V_125C": "223 194"}

import check


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def manifest(path):
    return {name: h for h, name in (line.split(None, 1) for line in path.read_text().splitlines())}


def inputs(pack):
    """The original manifest also lists the large build inputs omitted here."""
    assert digest(pack / "EVIDENCE.sha256") == ORIGINAL, "original manifest"
    original = manifest(pack / "EVIDENCE.sha256")
    for entry in pack.root.infolist():
        name = entry.filename
        # Only these logs lost machine-specific path prefixes. Their packaged
        # bytes are covered by PACK. Check their content again in replay().
        if re.fullmatch(r"delay1/[^/]+/sim\.log", name):
            assert read((pack / name).parent / "verified.json")["log"] == original[name]
        elif name != "EVIDENCE.sha256":
            assert digest(pack / name) == original[name], name

    frozen = read(HERE / "freeze.json")["files"]
    for name, expected in frozen.items():
        assert original[name] == expected, name
    for name in ("guest.aarch64", "guest.cpio.gz", "kernel/fixture.ko", "kernel/.config"):
        assert frozen["stock/" + name] == frozen["fixed/" + name], name
    assert frozen["stock/kernel/Image"] != frozen["fixed/kernel/Image"]

    files = {name for name in frozen if "/" not in name}
    files.update(("sim/guarded.sv", "stock-kernel.sh", "freeze.json", "draw.json", "key.json",
                  "primary.csv", "aligned.csv", "draw1/sealed.json", "draw1/results.json",
                  "aligned1/aligned.json", "delay1/replay.json", "audit.json"))
    for record in ("PREDICTIONS.sha256", "ALIGNMENT.sha256", "TIMED.sha256"):
        files.add(record)
        for name, expected in manifest(HERE / record).items():
            assert original[name] == expected, name
            files.add(name)
    for name in files:
        assert digest(HERE / name) == original[name], name

    draw = read(HERE / "draw.json")
    assert draw == dict(freeze=digest(HERE / "freeze.json"), key=digest(HERE / "key.json"))
    key = read(HERE / "key.json")
    assert len(key["jobs"]) == len({j["id"] for j in key["jobs"]}) == 8
    cases = {(j["group"], j["model"], j["build"]) for j in key["jobs"]}
    assert cases == set(product((0, 1), ("gates", "rtl"), ("stock", "fixed")))
    a, b = key["groups"]
    for group in (a, b):
        first = [limits[0] for limits in group["limits"]]
        assert set(zip(group["drivers"], first)) == set(product(("lm77", "lm92"), (-10, 10)))
        assert group["limits"] == [[x, -x, -x, x] for x in first]
    assert all(x != y for x, y in zip(a["drivers"], b["drivers"]))
    assert all(x[0] == -y[0] for x, y in zip(a["limits"], b["limits"]))

    # Import from this checkout before loading the original firmware generator.
    sys.path.insert(0, str(ROOT))
    from tools import protocol_program
    assert Path(protocol_program.__file__).resolve() == (ROOT / "tools/protocol_program.py").resolve()
    import target
    words = target.program()
    assert len(words) == 328 and not any(0x4C00 <= w <= 0x4FFF for w in words)
    assert "".join(f"{w:04x}\n" for w in words) == (HERE / "target.hex").read_text()
    print("PASS  Input hashes, draw, two placements and 328 reassembled words")
    return key, dict(enumerate(words))


def bridge(case, transfers):
    """Match controller requests and simulator answers to the bytes on the pins."""
    requests = (case / "requests.txt").read_text().splitlines()
    assert requests.pop() == "0 0 0 0 0"
    log = [f"ARM {i} 328" for i in range(4)] + ["READY"]
    records = [json.loads(s) for s in (case / "exchange.jsonl").read_text().splitlines()]
    events = iter(records)
    used = [0] * 4
    for number, request in enumerate(requests, 1):
        seq, *wires = request.split()
        assert int(seq) == number and len(wires) == 4
        answers = ["0000"] * 4
        for lane, wire in enumerate(wires):
            if wire == "0":
                continue
            tx, rx = transfers[lane][used[lane]]
            used[lane] += 1
            assert wire == f"48{len(tx)}{len(rx)}{tx.hex():0<6}"
            answers[lane] = rx.hex().zfill(4)
            event = next(events)
            assert (event["lane"], event["seq"], event["wire"], event["n"], event["tx"], event["rx"]) == (
                lane, used[lane], wire, len(rx), tx.hex(), rx.hex())
        log.append(f"RESULT {seq} " + " ".join(answers))
    assert used == list(map(len, transfers)) and sum(used) == len(records) == 104
    assert (case / "sim.log").read_text().splitlines() == log + ["COMPLETE"]


def aligned_clocks(rows, calls, intervals):
    """Compare every SCL rise on the temperature reads after each limit write."""
    clocks = []
    for i, (tx, _) in enumerate(calls):
        if len(tx) == 3:
            assert calls[i+1][0] == b"\0"
            start, end = intervals[i+1]
            rises = [t for (_, old, _), (t, h, _) in zip(rows, rows[1:])
                     if start < t < end and h & 2 and not old & 2]
            assert len(rises) == 47
            clocks.append(dict(start=start, end=end, rises=rises))
    assert len(clocks) == 4
    return clocks


def live(pack, key, aligned=False):
    name, table = ("aligned1", "aligned.csv") if aligned else ("draw1", "primary.csv")
    sealed = read(HERE / "draw1/sealed.json")
    assert sealed["draw"] == digest(HERE / "draw.json")
    primary = read(HERE / "draw1/results.json")
    extra = read(HERE / "aligned1/aligned.json")
    assert extra["stock"]["pins"] == extra["fixed"]["pins"]
    text = StringIO()
    out = csv.writer(text, lineterminator="\n")
    out.writerow("set case mapping chip kernel lane driver sample limit_C intended_mC "
                 "pin_reply guest_mC alarm_bit errno guest_ms".split())
    errors = Counter()
    for job in key["jobs"]:
        ident, group, build = job["id"], job["group"], job["build"]
        if aligned and (group != 0 or job["model"] != "gates"):
            continue
        case = pack / name / ident
        seal = read(pack / name / (ident + ".sealed"))
        for path, expected in seal.items():
            assert digest(case / path) == expected, (ident, path)
        assert seal["target.hex"] == digest(HERE / "target.hex")
        if aligned:
            assert seal["pins.csv"] == extra[build]["pins"]
            score = extra[build]["score"]
            original = check._rows(pack / "draw1" / ident / "pins.csv")
        else:
            assert seal == sealed["results"][ident]
            assert [seal[f] for f in ("requests.txt", "pins.csv", "exchange.jsonl")] == primary["match"][str(group)]
            score = primary["cases"][ident]
        assignment = key["groups"][group]
        transfers, changes, lanes = [], [], []
        for i, rows in enumerate(check._rows(case / "pins.csv")):
            driver, limits = assignment["drivers"][i], assignment["limits"][i]
            calls, intervals = check._decode(rows)
            plan, lane = check._plan(driver, limits, build == "fixed")
            assert calls == plan, (ident, i, "wire bytes")
            transfers.append(calls)
            lanes.append(lane)
            for start, end in intervals:
                changes.extend(((start, 1), (end, -1)))
            if aligned:
                assert calls == check._decode(original[i])[0]
                assert aligned_clocks(rows, calls, intervals) == extra[build]["clocks_ps"]

            console = case / f"lane{i}/linux-console.log"
            log = console.read_text()
            assert "Linux version 7.3.8 " in log and "MATRIX_GUEST_COMPLETE" in log
            assert not any(s in log for s in ("Kernel panic", "Oops:", "BUG:"))
            values = check._console(console, driver, limits)
            assert values == lane["values_mc"], (ident, i, "Linux readings")
            times = [int(t) for t in re.findall(r"MATRIX_SAMPLE [1-6] .*? ms=(\d+)", log)]
            assert len(times) == 6 and all(b-a >= 8100 for a, b in zip(times, times[1:]))
            words = [rx.hex() for tx, rx in calls if tx == b"\0"]
            if driver == "lm77":
                assert words[::2] == words[1::2]
                words = words[::2]
            assert words == lane["words"]
            for k, value in enumerate(values):
                intended = lane["temperatures_mc"][k]
                errors[build] += int(intended != value)
                out.writerow([name, ident, "AB"[group], job["model"], build, i, driver, k+1,
                              ([10, 10]+limits)[k], intended, words[k].upper(), value,
                              int(words[k], 16) & 1, 0, times[k]])

        bridge(case, transfers)
        overlap = active = previous = 0
        for t, delta in sorted(changes):
            if active == 4:
                overlap += t - previous
            active += delta
            previous = t
        assert overlap > 0
        summary = dict(lanes=lanes, patched=build == "fixed", transfers=104, overlap_ps=overlap)
        assert score == (summary if aligned else {**job, **summary}), ident

    assert text.getvalue() == (HERE / table).read_text(), table
    assert errors == {"stock": 4 if aligned else 16, "fixed": 0}
    if aligned:
        print("PASS  Separate aligned control, 8 boots, 48 readings, four synchronized reads per lane")
    else:
        print("PASS  Primary, 32 boots, 832 transfers, incorrect readings 16/96 stock, 0/96 with the change")


def changes(rows, field):
    return [(row[0], row[field]) for i, row in enumerate(rows)
            if i == 0 or row[field] != rows[i-1][field]]


def replay(pack, jobs):
    records = read(HERE / "delay1/replay.json")
    assert len(records) == 6
    assert {(r["source"], r["view"]) for r in records} == set(product(jobs, CORNERS))
    count = 0
    for record in records:
        ident, view = record["source"], record["view"]
        reference = pack / "draw1" / ident
        case = pack / "delay1" / (ident + "_" + view)
        assert record == read(case / "verified.json")
        assert record["group"] == jobs[ident] and record["wire_ps"] == CORNERS[view]
        assert record["requests"] == digest(reference / "requests.txt")
        assert record["pins"] == digest(case / "pins.csv")
        assert digest(case / "target.hex") == digest(HERE / "target.hex")
        log = (case / "sim.log").read_text().splitlines()
        warnings = [line for line in log if line.startswith("SDF WARNING:")]
        assert len(warnings) == record["warning_count"] == 3044
        assert all(re.fullmatch(rf"SDF WARNING: {view}\.sdf:\d+: TIMINGCHECK not supported\.", line)
                   for line in warnings)
        assert log[len(warnings):-1] == (reference / "sim.log").read_text().splitlines()
        assert log[-1].startswith("guarded.sv:148: $finish called")
        old, new = check._rows(reference / "pins.csv"), check._rows(case / "pins.csv")
        edges = 0
        for rtl, timed in zip(old, new):
            assert changes(rtl, 1) == changes(timed, 1), "controller timing"
            # Propagation shifts the output edges. Require each drive change
            # to stay between the same two controller edges on its lane.
            assert [(h, en) for _, h, en in rtl] == [(h, en) for _, h, en in timed]
            edges += len(changes(timed, 2)) - 1
            calls, _ = check._decode(timed)
            assert calls == check._decode(rtl)[0]
            count += len(calls)
        assert edges == 1088
    assert count == 624
    print("PASS  Six saved delay replays, 624 transfers, 3,044 unsupported TIMINGCHECK sections per run")


def interpret(pack, jobs, image):
    """Reconstruct the private word register from controller edges and program words."""
    sys.path.insert(0, str(ROOT / "test/build7_reference"))
    import model
    audit = read(HERE / "audit.json")
    assert digest(Path(model.__file__)) == audit["inputs"]["model.py"]
    for ident in jobs:
        lanes = check._rows(pack / "draw1" / ident / "pins.csv")
        controls = [changes(lane, 1) for lane in lanes]
        first = next(min(t for t, _ in edges) for edges in zip(*controls) if len(set(edges)) > 1)
        assert first == audit[ident]["first_controller_difference_ps"]
        end = max(lane[-1][0] for lane in lanes) + 200000
        for i, lane in enumerate(lanes):
            driver = audit[ident]["lanes"][i]
            host = controls[i]
            engine = model.Engine(image)
            counts = Counter()
            enabled, words = [(0, 0)], []
            pointer = 0
            meta = sync = 15
            for t in range(10000, end, 20000):  # 50 MHz, two input stages
                while pointer + 1 < len(host) and host[pointer+1][0] < t:
                    pointer += 1
                pads = host[pointer][1] & ~engine.oe
                before = engine.word
                engine.step(sync, False, [], counts)
                assert engine.running and engine.oe < 2 and not engine.pins & engine.oe
                if enabled[-1][1] != engine.oe:
                    enabled.append((t+1, engine.oe))  # bench samples 1 ps after the change
                if before != engine.word:
                    words.append([t, f"{engine.word:04X}"])
                meta, sync = pads | (pads << 2), meta
            assert counts["memory_wait_edges"] == 0
            assert enabled == changes(lane, 2) and len(enabled)-1 == driver["enable_changes"]
            assert words == driver["private_W"] and words[2][0] == driver["identified_ps"]
            calls, intervals = check._decode(lane)
            family = {b"\x03": "lm77", b"\x00": "lm92"}[calls[2][0]]
            assert family == driver["driver"] == {"0170": "lm77", "0190": "lm92"}[words[2][1]]
            threshold = next(intervals[j][0] for j, (tx, _) in enumerate(calls) if len(tx) == 3)
            assert words[2][0] < threshold == driver["threshold_write_start_ps"]
            assert intervals[2][0] < first < words[2][0] < intervals[2][1]
    print("PASS  Interpreter, both stock RTL schedules, all drive changes and private word updates")


def main():
    path = HERE / "recordings.zip"
    assert digest(path) == PACK, "recordings.zip SHA-256"
    with zipfile.ZipFile(path) as archive:
        pack = zipfile.Path(archive)
        key, image = inputs(pack)
        jobs = {j["id"]: j["group"] for j in key["jobs"]
                if j["model"] == "rtl" and j["build"] == "stock"}
        live(pack, key)
        live(pack, key, aligned=True)
        replay(pack, jobs)
        interpret(pack, jobs, image)


if __name__ == "__main__":
    main()
