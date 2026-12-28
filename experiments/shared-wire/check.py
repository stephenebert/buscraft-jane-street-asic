"""Check the low pulses from the host and each responder, including overlapping lows."""

import hashlib, json, csv, re
from collections import defaultdict
from pathlib import Path
import prepare

BASE = Path(__file__).resolve().parent
US = 1000000
if not __debug__:
    raise SystemExit("Run without Python optimization so all checks are active.")


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def read(p):
    return json.loads(p.read_text())


def name(r):
    return "%02x-%012x" % (r & 255, (r >> 8) & ((1 << 48) - 1))


def enable(indices):
    return sum(1 << (4 * i) for i in indices)


def load_pins(work):
    groups = defaultdict(list)
    with (work / "pins.csv").open() as f:
        rows = csv.reader(f)
        assert next(rows) == [
            "ps",
            "seq",
            "connected",
            "master",
            "dq",
            "training",
            "oe",
            "out",
        ]
        last = -1
        seq = 0
        for row in rows:
            t, n, m, b, dq, h = map(int, row[:6])
            assert t > last and n in [seq, seq + 1] and m in range(4)
            last = t
            seq = n
            groups[n].append((t, m, b, dq, h, int(row[6], 16), int(row[7], 16)))
    return groups


def slots(work):
    req = [
        tuple(map(int, line.split()))
        for line in (work / "requests.txt").read_text().splitlines()
    ]
    lines = (work / "sim.log").read_text().splitlines()
    assert lines[-2] == "COMPLETE" and "$finish called" in lines[-1]
    assert len([s for s in lines if s == "READY"]) == 1
    assert len([s for s in lines if s.startswith("HEARD 404 ")]) == 1
    assert not [
        s
        for s in lines[:-1]
        if not s.startswith(("SDF WARNING:", "HEARD ", "READY", "SLOT ", "COMPLETE"))
    ]
    a = [line.split() for line in lines if line.startswith("SLOT ")]
    assert len(req) == len(a)
    out = []
    for i, (r, line) in enumerate(zip(req, a), 1):
        assert tuple(map(int, line[1:5])) == r and r[0] == i
        out.append((*r, int(line[5]), int(line[6], 16), int(line[7])))
    return out


def training(rows, trace):
    # Original DQ sampled every us. Recheck every low/high transition, interval and output.
    changes = [(t, b) for t, m, b, dq, h, oe, po in rows if h]
    assert all(oe == 0 and dq == b and m == 3 for t, m, b, dq, h, oe, po in rows)
    want = [(0, 1)]
    t = 3150001
    for low, high in trace:
        want.extend([(t, 0), (t + low * US, 1)])
        t += (low + high) * US
    assert want == changes


def check_pad(row, events, expected, widths):
    seq, op, m, alt, res, en, start = row
    assert op in (0, 1, 2) and alt in (0, 1)
    low = [64 if alt else 60, 4 if alt else 6, 480][op] * US
    end = [81 if alt else 70, 81 if alt else 70, 960][op] * US
    sample = 550 * US if op == 2 else (13 if alt else 14) * US
    assert all(not h and mask == m for t, mask, b, dq, h, oe, po in events)
    assert all(t < start + end for t, *_ in events)
    events = [
        (t - start - 1, b, dq, oe, po)
        for t, mask, b, dq, h, oe, po in events
        if t >= start
    ]
    driven = enable([i for i in range(2) if m >> i & 1])
    master = 1
    changes = []
    s = None
    previous = 0
    pulses = [[], []]
    for t, b, dq, oe, po in events:
        if b != master:
            changes.append((t, b))
            master = b
        assert oe & ~expected == 0 and oe & po == 0, (
            "rogue drive",
            seq,
            oe,
            po,
            expected,
        )
        assert dq == int(bool(b) and not (driven & oe)), ("bus mismatch", seq)
        assert b in (0, 1)
        for i, bit in enumerate((1, 16)):
            if (oe ^ previous) & bit:
                pulses[i].append(t)
        previous = oe
        if t < sample:
            s = (dq, oe)
    assert changes == [(0, 0), (low, 1)] and not previous, (seq, changes)
    assert s == (res, en) and en == expected, (
        "wrong sample or ownership",
        seq,
        s,
        res,
        en,
        expected,
    )
    assert res == int(op != 0 and expected == 0)
    for i, bit in enumerate((1, 16)):
        if expected & bit:
            assert len(pulses[i]) == 2
            on, off = pulses[i]
            if op == 2:
                assert 495 * US <= on <= 540 * US and 60 * US <= off - on <= 240 * US
                widths["presence_us"].append((off - on) / US)
            else:
                assert 0 <= on <= 4 * US and 15 * US <= off <= 60 * US
                widths["assert_ns"].append(on / 1000)
                widths["release_us"].append(off / US)
    return end


def check_scan(rs, groups, rom, expected_mask, alt, w):
    # Use only the identities derived separately from the training recording.
    connected = [i for i in range(2) if expected_mask >> i & 1]
    found = []
    index = 0
    branches = []

    def slot(expect, oe):
        nonlocal index
        r = rs[index]
        index += 1
        assert (r[1] == expect or (expect == None and r[1] in (0, 1))) and r[2:4] == (
            expected_mask,
            alt,
        )
        duration = check_pad(r, groups[r[0]], oe, w)
        if index < len(rs):
            assert rs[index][6] == r[6] + duration
        return r[4]

    while index < len(rs):
        presence = slot(2, enable(connected))
        if not connected:
            assert presence == 1 and index == 1 and len(rs) == 1
            break
        assert presence == 0
        for b in range(8):
            slot((0xF0 >> b) & 1, 0)
        alive = connected[:]
        v = 0
        for j in range(64):
            bit = lambda i: (rom[i] >> j) & 1
            a = slot(1, enable([i for i in alive if bit(i) == 0]))
            b = slot(1, enable([i for i in alive if bit(i) == 1]))
            assert (a, b) != (1, 1)
            c = slot(None, 0)
            if a == b:
                branches.append((j, c))
            alive = [i for i in alive if bit(i) == c]
            assert alive
            v |= c << j
        assert (
            len(alive) == 1
            and v == rom[alive[0]]
            and prepare.crc(v.to_bytes(8, "little")) == 0
        )
        found.append(v)
    assert len(rs) == max(1, 201 * len(connected))
    assert sorted(found) == sorted(rom[i] for i in connected)
    return found, branches


def guest(d, rows, found):
    assert not (d / "qemu.log").read_text().strip()
    k = (d / "linux-console.log").read_text()
    assert "Linux version 7.3.8" in k and "W1 guest exit 0" in k
    assert "wire.search_count=1" in k
    for r in found:
        assert f'{name(r).replace("-",".")} crc {r>>56:02x}' in k
    txt = (d / "sysfs.log").read_text()
    assert (
        "W1 search 0\nW1 attempts 1\nW1 max_slave_count 64\nW1 slave_count %d\n"
        % len(found)
        in txt
    )
    names = re.findall(r"^[0-9a-f]{2}-[0-9a-f]{12}$", txt, re.M)
    assert names == list(map(name, found))
    with (d / "adapter.csv").open() as f:
        a = list(csv.reader(f))
    assert a[1:] == [[str(i), "01R"[r[1]], str(r[4])] for i, r in enumerate(rows, 1)]
    assert read(d.parent / ("found" + d.name[-1] + ".json")) == names


def audit(D, tag):
    work = D / "runs" / tag
    meta = read(work / "inputs.json")
    m = meta["model"]
    saved = read(work / "complete.json")
    for n, h in saved["files"].items():
        assert sha(work / n) == h, n
    for n, h in meta["files"].items():
        p = (
            BASE / n
            if n in ("firmware.py", "trial.py", "bench.sv")
            else D / "sim" / n if n == "build.json" else work / n
        )
        assert sha(p) == h, n
    for n in ("left.hex", "right.hex", "learn.hex"):
        assert sha(work / n) == sha(D / "images" / n)
    assert meta["training"] == ("control" if tag == "control2" else "train")
    assert m == ("rtl" if tag in ("real2", "control2") else tag[:-1])
    warnings = [
        line
        for line in (work / "sim.log").read_text().splitlines()
        if line.startswith("SDF WARNING:")
    ]
    assert len(warnings) == saved["warnings"]
    assert all(
        line.startswith("SDF WARNING: nom_" + m + "_")
        and line.endswith("TIMINGCHECK not supported.")
        for line in warnings
    )
    original = meta["training"] == "train"
    trace = prepare.raw() if original else prepare.test_pair()
    assert (work / "train.txt").read_text() == prepare.as_text(trace)
    rom, triples = prepare.split(trace)
    if original:
        assert rom == [0x8D011627F794EE28, 0x330216255487EE28]
    groups = load_pins(work)
    training(groups[0], trace)
    rows = slots(work)
    assert len(rows) == saved["slots"] == len(groups) - 1
    if m == "rtl":
        assert saved["wire_ps"] == None and saved["warnings"] == 0
        subsets = [3, 2, 1, 0]
    else:
        replay = read(work / "replayed.json")
        assert replay["mask"] == tag[-1]
        subsets = [int(replay["mask"])]
        src = D / "runs" / replay["source"]
        assert (
            replay["source"] == "real2"
            and original
            and sha(src / "requests.txt") == replay["requests"]
        )
        assert (
            saved["warnings"] == 3044
            and saved["wire_ps"]
            == {"slow": "223 194", "typ": "156 134", "fast": "116 104"}[m]
        )
    widths = defaultdict(list)
    record = {}
    for mask in subsets:
        rs = [r for r in rows if r[2] == mask and not r[3]]
        found, bs = check_scan(rs, groups, rom, mask, 0, widths)
        if m == "rtl":
            guest(work / ("linux%d" % mask), rs, found)
        record[str(mask)] = dict(names=list(map(name, found)), branches=bs)
    alt = [r for r in rows if r[3]]
    if m == "rtl":
        found, bs = check_scan(alt, groups, rom, 3, 1, widths)
        assert found == rom[::-1] and [f"{v:016x}" for v in found] == read(
            work / "reverse.json"
        )
        assert [r[2] for r in rows] == [3] * 402 + [2] * 201 + [1] * 201 + [0] + [
            3
        ] * 402
        record["reverse"] = dict(names=list(map(name, found)), branches=bs)
    else:
        assert not alt and len(rows) == 201 * bin(subsets[0]).count("1")
        assert [r[1:6] for r in rows] == [
            r[1:6] for r in slots(src) if r[2] == subsets[0] and not r[3]
        ]
    return dict(
        tag=tag,
        model=m,
        training=meta["training"],
        slots=len(rows),
        triplets=len(rows) // 201 * 64,
        inventory=record,
        timing={k: [min(v), max(v)] for k, v in widths.items()},
        wire_ps=saved["wire_ps"],
        seconds=saved["seconds"],
    )
