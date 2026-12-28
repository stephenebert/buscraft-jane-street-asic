#!/usr/bin/env python3
"""Read-only check of stored warm-pair runs. No firmware, simulator or adapter imports.

python3 audit.py [old new pair zero single_a single_b near fast_old ...]
With no arguments, require the entire plan. A delay tag adds its RTL reference.
Print JSON to stdout. Any missing or inconsistent evidence returns status 1.
"""
import csv
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import NamedTuple

RUNS = Path(__file__).resolve().parent / "runs"
LIVE = ("old", "new")
REPLAY = LIVE + ("pair", "zero")
VIEWS = ("fast", "typ", "slow")
CONTROLS = {"pair": 3, "zero": 1, "single_a": 1, "single_b": 2, "near": 3}
REFERENCE = {f"{delay}_{tag}": tag for tag in REPLAY for delay in VIEWS}
ALL = LIVE + tuple(CONTROLS) + tuple(REFERENCE)
A = bytes.fromhex("28 ee 94 f7 27 16 01 8d")
B = bytes.fromhex("28 ee 87 54 25 16 02 33")
SYSNAME = f"{A[0]:02x}-" + A[1:7][::-1].hex()
US = 1_000_000  # picoseconds


def check(ok, message):
    if not ok:
        raise ValueError(message)


def crc8(data):
    """Reflected Dallas/Maxim CRC-8, initial state 0, LSB first."""
    crc = 0
    for value in data:
        crc ^= value
        for _ in range(8):
            crc = (crc >> 1) ^ (0x8C if crc & 1 else 0)
    return crc


def scratch(raw):
    payload = raw.to_bytes(2, "little", signed=True) + bytes.fromhex("23 05 7f ff 0c 10")
    return payload + bytes([crc8(payload)])


def packed(bits):
    check(len(bits) % 8 == 0, "partial byte")
    return bytes(
        sum(b << i for i, b in enumerate(bits[j : j + 8])) for j in range(0, len(bits), 8)
    )


def oe_for(mask):
    return (mask & 1) | ((mask & 2) << 3)


class Slot(NamedTuple):
    seq: int
    mode: int
    mask: int
    alt: int
    dq: int
    oe: int
    start: int


def load_slots(path):
    requests = [
        tuple(map(int, line.split()))
        for line in (path / "requests.txt").read_text().splitlines()
    ]
    slots = []
    ready = done = False
    for line in (path / "sim.log").read_text().splitlines():
        check("FATAL" not in line and "ERROR" not in line, line)
        if line == "READY":
            check(not ready, "duplicate READY")
            ready = True
        elif line == "COMPLETE":
            check(ready and not done, "unexpected COMPLETE")
            done = True
        elif line.startswith("SLOT"):
            check(ready and not done, "SLOT outside READY to COMPLETE")
            marker, seq, mode, mask, alt, dq, oe, start = line.split()
            s = Slot(int(seq), int(mode), int(mask), int(alt), int(dq), int(oe, 16), int(start))
            check(marker == "SLOT" and s.seq == len(slots) + 1, f"bad sequence {line}")
            check(
                s.seq <= len(requests) and s[:4] == requests[s.seq - 1],
                f"requests.txt disagrees at {line}",
            )
            check(
                s.mode in (0, 1, 2) and s.mask in (1, 2, 3) and not s.alt,
                f"unsupported slot {line}",
            )
            slots.append(s)
    check(done and slots and len(requests) == len(slots), "missing completed slot stream")
    return slots


def verify_pins(path, slots):
    """Reconstruct sampled states from recorded pin transitions.

    The bench logs transitions after a 1 ps settle. Require both master edges,
    the scheduled mask changes, slot-end release and the open-drain truth table.
    A transition right at a sample is treated as ambiguous.
    """
    edges = {}
    events = {}
    count = 0
    with (path / "pins.csv").open() as f:
        reader = csv.reader(f)
        check(
            next(reader, []) == "ps seq connected master dq training oe out".split(),
            "unexpected pins.csv columns",
        )
        last = -1
        for row in reader:
            ps, seq, mask, master, dq, train = map(int, row[:6])
            oe, out = (int(v, 16) for v in row[6:])
            where = f"pins.csv row {reader.line_num} slot {seq} ps {ps}"
            check(ps >= last and 0 <= seq <= len(slots) and train == 0, where)
            check(
                mask in (0, 1, 2, 3)
                and master in (0, 1)
                and oe & ~0x11 == 0
                and 0 <= out <= 255
                and not (out & oe),
                f"{where} illegal drive",
            )
            check(dq == int(master and not (oe & oe_for(mask))), f"{where} wrong DQ")
            if count == 0:
                check(
                    seq == ps == 0 and (mask, master, dq, oe) == (1, 1, 1, 0),
                    "missing idle pin state",
                )
                initial = mask
            elif seq == 0:
                check(
                    prev_seq == 0 and (master, dq, oe) == (1, 1, 0) and mask == initial,
                    f"{where} unexpected activity",
                )
            else:
                check(
                    seq >= prev_seq and mask == slots[seq - 1].mask, f"{where} wrong mask/order"
                )
                events.setdefault(seq, []).append((ps, master, dq, oe))
                if master != prev_master:
                    edges.setdefault(seq, []).append((ps, master))
            last, prev_master, prev_seq = ps, master, seq
            count += 1
    check(count and prev_master == 1, "empty or incomplete pin trace")
    switches = []
    end = None
    prior = initial
    for s in slots:
        where = f"slot {s.seq}"
        change = s.mask != prior
        if end is not None:
            check(s.start == end + (2 * US if change else 0), f"{where} start time")
        low, sample, length = ((60, 14, 70), (6, 14, 70), (480, 550, 960))[s.mode]
        when = s.start + sample * US
        end = s.start + length * US
        expect = [(s.start + 1, 0), (s.start + low * US + 1, 1)]
        check(edges.get(s.seq) == expect, f"{where} master edge timing")
        changes = events[s.seq]
        if change:
            check(changes[0] == (s.start - 2 * US + 1, 1, 1, 0), f"{where} switch timing")
            switches.append(
                {"before_slot": s.seq, "from": prior, "to": s.mask, "ps": changes[0][0] - 1}
            )
        prior = s.mask
        sample_state = None
        for ps, master, dq, oe in changes[int(change) :]:
            check(
                s.start < ps < end and ps not in (when, when + 1),
                f"{where} edge outside slot or at sample",
            )
            check(not (oe & ~s.oe), f"{where} additional drive outside sample")
            if ps < when:
                sample_state = (master, dq, oe)
        check(
            sample_state == (int(s.mode != 0), s.dq, s.oe),
            f"{where} pins at sample {sample_state} disagree with {s}",
        )
        check(changes[-1][1:] == (1, 1, 0), f"{where} bus held at end")
    return {"pin_rows": count, "switches": switches}


def verify_search(bits):
    check(len(bits) == 192, "ROM search requires 64 triplets")
    found = []
    for id_bit, inverse, direction in zip(bits[0::3], bits[1::3], bits[2::3]):
        value = id_bit.dq
        check(
            id_bit.mode == inverse.mode == 1
            and inverse.dq == 1 - value
            and id_bit.oe == 1 - value
            and inverse.oe == value
            and direction.mode == direction.dq == value
            and not direction.oe,
            f"expected one A responder at search triplet {len(found)}, slot {id_bit.seq}",
        )
        found.append(value)
    rom = packed(found)
    check(rom == A and crc8(rom) == 0, f"unexpected ROM {rom.hex(' ')}")
    return rom.hex(" ")


def verify_read(tag, selected, bits):
    check(
        len(bits) == 72 and all(s.mode == 1 for s in bits),
        f"expected 72 read slots, got {len(bits)} slots",
    )
    wire = packed([s.dq for s in bits])
    raw = int.from_bytes(wire[:2], "little", signed=True)
    data = {
        "read_start": bits[0].seq,
        "dq": wire.hex(" "),
        "drive": {},
        "crc8": f"{crc8(wire[:-1]):02x}",
        "crc_ok": crc8(wire) == 0,
        "raw_sixteenths": raw,
    }
    expected = {
        "A": scratch(0 if tag == "zero" else 21 * 16),
        "B": scratch(34 * 16 + int(tag == "near")),
    }
    together = bytearray([255] * 9)
    for name, mask, oe in (("A", 1, 0x01), ("B", 2, 0x10)):
        stream = packed([int((s.oe & oe) == 0) for s in bits])
        if selected & mask:
            check(
                stream == expected[name] and crc8(stream) == 0,
                f"slot {bits[0].seq} {name} read {stream.hex(' ')} "
                f"expected {expected[name].hex(' ')}",
            )
            data["drive"][name] = stream.hex(" ")
        else:
            check(stream == b"\xff" * 9, f"{name} drove an unaddressed scratchpad")
            data["drive"][name] = "released"
        for i, byte in enumerate(stream):
            together[i] &= byte
    check(wire == together, "wire bytes differ from AND of individual samples")
    if tag == "near":
        check(
            wire == bytes.fromhex("00 00 23 05 7f ff 0c 10 0c") and not data["crc_ok"],
            f"expected one-bit CRC miss, got {wire.hex(' ')}",
        )
    else:
        check(data["crc_ok"], f"bad bus CRC for {wire.hex(' ')}")
        if selected == 3:
            check(wire == scratch(0), f"collision differs from genuine zero {wire.hex(' ')}")
    return data


def decode(tag, group):
    first, rest = group[0], group[1:]
    where = f"reset {first.seq}"
    check(
        first.mode == 2 and all(s.mask == first.mask for s in rest),
        f"{where} switch inside transaction",
    )
    check(first.dq == 0 and first.oe == oe_for(first.mask), f"{where} wrong presence")
    tx = {
        "reset": first.seq,
        "last": group[-1].seq,
        "mask": first.mask,
        "presence_oe": f"{first.oe:02x}",
    }

    def writes(count):
        nonlocal rest
        part, rest = rest[: count * 8], rest[count * 8 :]
        check(len(part) == count * 8, f"{where} missing command bits")
        check(all(s.dq == s.mode and not s.oe for s in part), f"{where} command contention")
        return packed([s.mode for s in part])

    if not rest:
        tx["command"] = "reset"
        return tx
    rom_cmd = writes(1)[0]
    tx["command"] = f"{rom_cmd:02x}"
    if rom_cmd == 0xF0:
        check(first.mask == 1, f"{where} second device already present")
        tx["rom"] = verify_search(rest)
        return tx
    if rom_cmd == 0xEC:
        check(
            tag in ("pair", "zero") and len(rest) == 2 and all(s.mode == 1 for s in rest),
            f"{where} expected only first Alarm Search bit and complement",
        )
        tx["pair"] = [s.dq for s in rest]
        check(
            tx["pair"] == ([1, 1] if tag == "pair" else [0, 1])
            and [s.oe for s in rest] == ([0, 0] if tag == "pair" else [1, 0]),
            f"{where} unexpected alarm pair {tx['pair']}",
        )
        return tx

    check(rom_cmd in (0x55, 0xCC), f"{where} unsupported ROM command {rom_cmd:02x}")
    tx["selector"] = tx.pop("command")
    selected = first.mask
    if rom_cmd == 0x55:
        rom = writes(8)
        check(rom == A and first.mask & 1, f"{where} expected a match to A")
        tx["rom"] = rom.hex(" ")
        selected = 1
    func = writes(1)[0]
    tx["command"] = f"{func:02x}"
    if func == 0xBE:
        tx.update(verify_read(tag, selected, rest))
    else:
        check(func in (0xB4, 0x44), f"{where} unsupported function {func:02x}")
        check(
            all(s.mode == s.dq == 1 and not s.oe for s in rest),
            f"{where} expected all ones for power or conversion status",
        )
        if func == 0xB4:
            check(len(rest) in (1, 8), f"{where} malformed power query")
        tx["status_bits"] = len(rest)
    return tx


def verify_transactions(tag, slots):
    starts = [i for i, s in enumerate(slots) if s.mode == 2]
    check(starts and starts[0] == 0, "must start with reset")
    groups = [slots[a:b] for a, b in zip(starts, starts[1:] + [len(slots)])]
    txs = [decode(tag, g) for g in groups]
    if tag in LIVE:
        check(
            txs[0]["command"] == "f0" and all(t["command"] != "f0" for t in txs[1:]),
            "expected exactly one search before insertion",
        )
        switch = next((i for i, t in enumerate(txs) if t["mask"] == 3), len(txs))
        check(
            0 < switch < len(txs)
            and all(t["mask"] == 1 for t in txs[:switch])
            and all(t["mask"] == 3 for t in txs[switch:]),
            "expected only A then A+B",
        )
        post = txs[switch:]
        check(any(t["command"] == "44" for t in post[:-1]), "missing post-switch conversion")
        check(
            post[-1]["command"] == "be"
            and post[-1]["selector"] == ("cc" if tag == "old" else "55"),
            f"{tag} final scratchpad selector",
        )
        check(
            post[-1]["raw_sixteenths"] == (0 if tag == "old" else 21 * 16),
            f"{tag} unexpected final temperature",
        )
    else:
        commands = ["44", "be"] + (["ec"] if tag in ("pair", "zero") else [])
        check(
            [t["command"] for t in txs] == commands
            and all(t["mask"] == CONTROLS[tag] for t in txs)
            and all(t["selector"] == "cc" for t in txs[:2])
            and txs[0]["status_bits"] == 0,
            f"{tag} unexpected control sequence",
        )
    return txs


def verify_linux(path, tag, slots, final):
    expected = {"old": "5.6.0", "new": "7.3.8"}[tag]
    boundary = next(s.seq for s in slots if s.mask == 3) - 1
    with (path / "adapter.csv").open() as f:
        rows = csv.reader(f)
        check(
            next(rows, []) == ["sequence", "connected", "request", "sensed"],
            "unexpected adapter.csv columns",
        )
        for s in slots:
            check(
                next(rows, []) == [str(s.seq), str(s.mask), "01R"[s.mode], str(s.dq)],
                f"Linux request/reply does not match slot {s.seq}",
            )
        check(next(rows, None) is None, "extra Linux requests")
    boot = (path / "linux-console.log").read_text()
    check(
        f"Linux version {expected} " in boot
        and "W1 guest exit 0\n" in boot
        and "will continue next search" not in boot,
        "kernel identity or boot status",
    )
    slave = (path / "w1_slave.txt").read_bytes().decode("ascii")
    sysfs = (path / "sysfs.log").read_bytes().decode("ascii")
    limit = re.search(r"^W1 max_slave_count ([0-9]+)$", sysfs, re.M)
    check(limit and int(limit[1]) > 1, "missing or limited discovery")
    inventory = (
        f"W1 search 0\nW1 attempts 1\nW1 max_slave_count {limit[1]}\n"
        f"W1 slave_count 1\nW1 slaves begin\n{SYSNAME}\nW1 slaves end\n"
    )
    check(
        sysfs
        == (
            f"Linux {expected}\nBefore w1_slave after slot {boundary}\n{inventory}"
            f"After w1_slave after slot {len(slots)}\n{inventory}"
            f"W1 read /sys/bus/w1/devices/{SYSNAME}/w1_slave\n"
            f"W1 bytes {len(slave)} errno 0\nW1 w1_slave begin\n"
            f"{slave}W1 w1_slave end\n"
        ),
        "inventory, switch, or sysfs record mismatch",
    )
    temperature = final["raw_sixteenths"] * 1000 // 16
    data = final["dq"]
    crc = final["crc8"]
    check(
        re.fullmatch(rf"{data} *: *crc={crc} YES\n{data} +t={temperature}\n", slave),
        f"w1_slave does not confirm the last bus read: {slave!r}",
    )
    return {
        "kernel": expected,
        "sysfs_name": SYSNAME,
        "insert_after": boundary,
        "crc": "YES",
        "t": temperature,
        "adapter_slots": len(slots),
    }


GUARD = {"rtl": None, "fast": "116 104", "typ": "156 134", "slow": "223 194"}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_record(path, tag, view, n):
    stamp = json.loads((path / "complete.json").read_text())
    inputs = json.loads((path / "inputs.json").read_text())
    check((inputs["case"], inputs["model"]) == (tag, view), "wrong recorded case or model")
    check(
        stamp["slots"] == n and stamp["wire_ps"] == GUARD[view],
        "slot count or interconnect guard mismatch",
    )
    warnings = [
        line
        for line in (path / "sim.log").read_text().splitlines()
        if line.startswith("SDF WARNING:")
    ]
    check(
        len(warnings) == stamp["warnings"] == (0 if view == "rtl" else 3044)
        and all(w.rstrip().endswith("TIMINGCHECK not supported.") for w in warnings),
        "unexpected SDF warnings",
    )
    for name in ("requests.txt", "sim.log", "pins.csv", "inputs.json", "left.hex", "right.hex"):
        check(stamp["files"][name] == digest(path / name), f"hash mismatch for {name}")
        if name.endswith(".hex"):
            check(stamp["files"][name] == inputs["files"][name], f"input mismatch for {name}")
    return {
        "wire_ps": stamp["wire_ps"],
        "unsupported_timingchecks": len(warnings),
        "requests_sha256": stamp["files"]["requests.txt"],
        "images": [stamp["files"][name] for name in ("left.hex", "right.hex")],
    }


def audit(name, reports, traces):
    path = RUNS / name
    tag = REFERENCE.get(name, name)
    view = name.split("_")[0] if name in REFERENCE else "rtl"
    slots = load_slots(path)
    report = {"slots": len(slots), **verify_pins(path, slots)}
    txs = verify_transactions(tag, slots)
    report["transactions"] = txs
    report.update(verify_record(path, tag, view, len(slots)))
    if name in LIVE:
        report["linux"] = verify_linux(path / "linux", tag, slots, txs[-1])
    else:
        check(not (path / "linux").exists(), f"unexpected Linux output for {name}")
    if name in REFERENCE:
        check(tag in reports, f"missing valid RTL reference {tag}")
        ref = reports[tag]
        replayed = json.loads((path / "replayed.json").read_text())
        check(
            replayed == {"source": tag, "requests": ref["requests_sha256"]},
            "incorrect replay source",
        )
        check(
            report["images"] == ref["images"]
            and report["requests_sha256"] == ref["requests_sha256"],
            "requests or program images differ from RTL",
        )
        check(len(slots) == len(traces[tag]), "slot count differs from RTL")
        for s, rtl in zip(slots, traces[tag]):
            check(s == rtl, f"slot {s.seq} differs from RTL: {s} vs {rtl}")
        check(
            txs == ref["transactions"] and report["switches"] == ref["switches"],
            "switch schedule or decoded response differs from RTL",
        )
        report["matched_rtl"] = tag
    traces[name] = slots
    reports[name] = report


def cross_checks(reports):
    """Check common program identities across runs, including each changed control."""
    images = {}
    for name, report in reports.items():
        tag = REFERENCE.get(name, name)
        labels = ("zero" if tag == "zero" else "left", "near" if tag == "near" else "right")
        for label, image in zip(labels, report["images"]):
            check(images.setdefault(label, image) == image, f"{name}: {label} image differs")
    check(len(set(images.values())) == len(images), "distinct controls reuse an image")


def main(names):
    targets = []
    for name in names or ALL:
        if name not in ALL:
            print(f"Unknown run {name!r}. Expected one of {', '.join(ALL)}", file=sys.stderr)
            return 2
        if name in REFERENCE and REFERENCE[name] not in targets:
            targets.append(REFERENCE[name])
        if name not in targets:
            targets.append(name)
    reports, traces, errors = {}, {}, {}
    check(crc8(b"123456789") == 0xA1 and crc8(A) == crc8(B) == 0, "CRC or ROM constants")
    for name in targets:
        try:
            audit(name, reports, traces)
        except (ValueError, OSError, KeyError, TypeError, IndexError, csv.Error) as err:
            errors[name] = str(err)
    try:
        cross_checks(reports)
    except ValueError as err:
        errors["cross_checks"] = str(err)
    result = {
        "ok": not errors,
        "verified": len(reports),
        "requested": len(targets),
        "errors": errors,
        "runs": reports,
    }
    print(json.dumps(result, indent=2))
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
