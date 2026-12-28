#!/usr/bin/env python3
"""Check the 12 additional Linux/RTL records and enumerate the integer grid.

Run python3 -B check_extra.py. Writes only supplemental/results.json.
No simulator, firmware generator, kernel, adapter, or controller is invoked.
"""
import csv
import json
import re
import sys
from itertools import combinations
from pathlib import Path

sys.dont_write_bytecode = True
from audit import check, digest, load_slots, oe_for, packed, verify_pins, verify_record

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "supplemental"
KERNEL = {"old": "5.6.0", "new": "7.3.8"}
MASKS = {
    "a": (1, 1),
    "b": (2, 2),
    "both": (3, 3),
    "reverse": (2, 3),
    "near": (1, 3),
    "zero": (1, 1),
}
ROM = {1: bytes.fromhex("28 ee 94 f7 27 16 01 8d"), 2: bytes.fromhex("28 ee 87 54 25 16 02 33")}
ID = {mask: "28-" + rom[1:7][::-1].hex() for mask, rom in ROM.items()}
LABEL = {1: "A", 2: "B", 3: "AB"}


def bits(data):
    return [(x >> i) & 1 for x in data for i in range(8)]


def crc(data):
    """Divide the transmitted bitstream, with eight trailing zeros, by x^8+x^5+x^4+1."""
    remainder = 0
    for bit in bits(data) + [0] * 8:
        remainder = (remainder << 1) | bit
        if remainder & 256:
            remainder ^= 0x131
    return int(f"{remainder:08b}"[::-1], 2)


def frame(sixteenths):
    data = sixteenths.to_bytes(2, "little", signed=True) + bytes.fromhex("23 05 7f ff 0c 10")
    return data + bytes([crc(data)])


class Trace:
    """Consume the complete recording in order, checking both pad enables on every slot."""

    def __init__(self, slots, version, case):
        self.slots = slots
        self.at = 0
        self.version = version
        self.mask, self.after = MASKS[case]
        self.frames = {
            1: frame(0 if case == "zero" else 21 * 16),
            2: frame(34 * 16 + int(case == "near")),
        }

    def take(self, mode, drivers):
        check(self.at < len(self.slots), f"unexpected end after slot {self.at}")
        s = self.slots[self.at]
        check(
            (s.mode, s.mask, s.oe, s.dq)
            == (mode, self.mask, oe_for(drivers), int(mode != 0 and not drivers)),
            f"slot {s.seq}: expected mode {mode}, mask {self.mask}, driving {drivers}, got {s}",
        )
        self.at += 1
        return s

    def start(self, commands):
        self.take(2, self.mask)  # every connected device must assert presence
        for bit in bits(commands):
            self.take(bit, 0)

    def search(self):
        self.start([0xF0])
        active = {k: bits(rom) for k, rom in ROM.items() if self.mask & k}
        selected = []
        for i in range(64):
            for phase in (0, 1):
                self.take(1, sum(k for k, word in active.items() if word[i] == phase))
            direction = self.slots[self.at].mode
            self.take(direction, 0)
            active = {k: word for k, word in active.items() if word[i] == direction}
            check(active, f"search chose empty branch at bit {i}")
            selected.append(direction)
        (device,) = active
        check(packed(selected) == ROM[device] and crc(packed(selected)) == 0, "bad ROM")
        return device

    def power(self, selector):
        self.start(selector + b"\xb4")
        for _ in range(8 if self.version == "old" else 1):
            self.take(1, 0)

    def read(self, selector, selected):
        self.start(selector + b"\xbe")
        words = {k: bits(v) for k, v in self.frames.items() if k & selected}
        slots = [
            self.take(1, sum(k for k, word in words.items() if not word[i])) for i in range(72)
        ]
        for k in words:
            actual = packed([int((s.oe & oe_for(k)) == 0) for s in slots])
            check(actual == self.frames[k] and crc(actual) == 0, f"bad {LABEL[k]} frame")
        return packed([s.dq for s in slots])


def slave_read(stream, version, case, device):
    broadcast = version == "old" and case != "both"
    selector = b"\xcc" if broadcast else b"\x55" + ROM[device]
    selected = stream.mask if broadcast else device
    reject = version == "old" and case == "near"
    attempts = 10 if reject else 1
    for _ in range(attempts):
        if version == "old":
            stream.power(selector)
        stream.start(selector + b"\x44")
        actual = stream.read(selector, selected)
        computed = crc(actual[:-1])
        valid = computed == actual[-1]
        check(valid != reject, f"unexpected CRC at slot {stream.at}")
        if reject:
            check(actual.hex() == "000023057fff0c100c" and computed == 0x0D, "wrong near miss")
        elif case == "zero" or (case == "reverse" and version == "old"):
            check(actual == frame(0), "expected identical valid 0 C scratchpad")
        else:
            check(actual == frame(16 * {1: 21, 2: 34}[device]), "wrong selected thermometer")
    return {
        "selector": selector[:1].hex(),
        "responders": LABEL[selected],
        "attempts": attempts,
        "wire": actual.hex(" "),
        "computed_crc": f"{computed:02x}",
        "status": "YES" if valid else "NO",
    }


def verify_sysfs(path, version, case, slots, boundary, reads):
    linux = path / "linux"
    release = KERNEL[version]
    boot = (linux / "linux-console.log").read_text()
    check(
        f"Linux version {release} " in boot
        and "W1 guest exit 0\n" in boot
        and "will continue next search" not in boot,
        "wrong kernel or guest/search exit",
    )
    with (linux / "adapter.csv").open() as f:
        rows = csv.reader(f)
        check(next(rows, []) == "sequence connected request sensed".split(), "adapter header")
        for s in slots:
            check(
                next(rows, []) == [str(s.seq), str(s.mask), "01R"[s.mode], str(s.dq)],
                f"adapter mismatch at slot {s.seq}",
            )
        check(next(rows, None) is None, "extra adapter traffic")

    before, after = MASKS[case]
    log = (linux / "sysfs.log").read_bytes().decode("ascii")
    names = [ID[k] for k in reads]
    inventory = (
        "W1 search 0\nW1 attempts 1\nW1 max_slave_count 64\n"
        f"W1 slave_count {len(names)}\nW1 slaves begin\n"
        + "".join(name + "\n" for name in names)
        + "W1 slaves end\n"
    )
    expected = (
        f"Linux {release}\nMasks {before} -> {after}\n"
        f"Before w1_slave after slot {boundary}\n" + inventory
    )
    copies = {}
    for device, (end, reading) in reads.items():
        name = ID[device]
        raw = (linux / (name + "-w1_slave.txt")).read_bytes().decode("ascii")
        copies[name] = raw
        expected += (
            f"Read complete after slot {end}\n{inventory}"
            f"W1 read /sys/bus/w1/devices/{name}/w1_slave\n"
            f"W1 bytes {len(raw)} errno 0\nW1 w1_slave begin\n{raw}W1 w1_slave end\n"
        )
        data = reading["wire"]
        status = reading["status"]
        # A NO reading is followed by nine zero bytes in this fresh guest.
        # Keep the printed t=0 separate from valid temperature measurements.
        second = data if status == "YES" else bytes(9).hex(" ")
        match = re.fullmatch(
            rf"{data} : crc={reading['computed_crc']} {status}\n" rf"{second} t=(-?[0-9]+)\n",
            raw,
        )
        check(match, f"w1_slave bytes or CRC differ for {name}: {raw!r}")
        printed = int(match[1])
        check(
            printed
            == int.from_bytes(bytes.fromhex(second)[:2], "little", signed=True) * 1000 // 16,
            f"wrong sysfs temperature for {name}",
        )
        reading["printed_t"] = printed
        reading["accepted_mC"] = printed if status == "YES" else None
    expected += f"Final inventory after slot {len(slots)}\n{inventory}"
    check(expected == log, "sysfs inventory, paths, metadata or slot boundaries mismatch")
    check(copies == json.loads((path / "sysfs.json").read_text()), "sysfs.json differs")
    check(
        digest(path / "sysfs.json")
        == json.loads((path / "complete.json").read_text())["files"]["sysfs.json"],
        "sysfs.json digest mismatch",
    )


def verify(version, case):
    path = OUT / (version + "_" + case)
    slots = load_slots(path)
    verify_pins(path, slots)
    record = verify_record(path, case, "rtl", len(slots))
    files = ("zero" if case == "zero" else "left", "near" if case == "near" else "right")
    check(
        record["images"] == [digest(ROOT / "images" / (n + ".hex")) for n in files],
        "unexpected program images",
    )
    stream = Trace(slots, version, case)
    devices = [k for k in ROM if k & stream.mask]
    found = []
    for _ in devices:
        device = stream.search()
        found.append(device)
        if version == "new":
            match = b"\x55" + ROM[device]
            stream.power(match)
            check(stream.read(match, device) == stream.frames[device], "probe read")
    check(sorted(found) == devices, "missing or repeated discovery")
    boundary = stream.at
    stream.mask = stream.after
    reads = {}
    for device in devices:
        result = slave_read(stream, version, case, device)
        reads[device] = (stream.at, result)
    check(stream.at == len(slots), f"unexplained slots after {stream.at}")
    verify_sysfs(path, version, case, slots, boundary, reads)
    return {
        "slots": len(slots),
        "inventory_after_slot": boundary,
        "reads": {LABEL[k]: value for k, (_, value) in reads.items()},
    }


def grid():
    """Every unordered pair of distinct whole-degree inputs in [6,34]. Arithmetic only."""
    words = {i: frame(i * 16) for i in range(6, 35)}
    passed, zeros, new, total = [], 0, 0, 0
    for a, b in combinations(words, 2):
        total += 1
        joint = bytes(x & y for x, y in zip(words[a], words[b]))
        raw = int.from_bytes(joint[:2], "little", signed=True)
        t = raw // 16
        check(raw == (a & b) * 16, "unexpected non-integer collision")
        zeros += t == 0
        new += t not in (a, b)
        if crc(joint[:-1]) == joint[-1]:
            check(joint == words.get(t, frame(t * 16)), "unmatched CRC-valid frame")
            passed.append([a, b, t])
    return {
        "inputs_C": "6..34, unordered distinct integers",
        "pairs": total,
        "crc_pass": len(passed),
        "crc_fail": total - len(passed),
        "zero_temperature_bytes": zeros,
        "different_from_both_inputs": new,
        "pass_equal_cooler": sum(t == a for a, b, t in passed),
        "pass_equal_warmer": sum(t == b for a, b, t in passed),
        "pass_different_from_both": sum(t not in (a, b) for a, b, t in passed),
        "pass_exact_zero": sum(t == 0 for a, b, t in passed),
        "pass_a_b_result_C": passed,
    }


def main():
    check(
        crc(b"123456789") == 0xA1 and all(crc(rom) == 0 for rom in ROM.values()),
        "CRC constants",
    )
    check(
        digest(OUT / "EXPECTATIONS.md")
        == "a326ab031232c002a883cf5b38408c6195b8d0c05fbf683ac8750760bf99d5fe",
        "supplemental expectations changed",
    )
    runs, errors = {}, {}
    for version in KERNEL:
        for case in MASKS:
            tag = version + "_" + case
            try:
                runs[tag] = verify(version, case)
            except (ValueError, OSError, IndexError, TypeError, KeyError, csv.Error) as exc:
                errors[tag] = str(exc)
    counts = grid()
    if (counts["pairs"], counts["crc_pass"], counts["pass_exact_zero"]) != (406, 13, 2):
        errors["grid"] = "grid differs from pre-run arithmetic"
    reads = [r for run in runs.values() for r in run["reads"].values()]
    totals = {
        "verified": len(runs),
        "slots": sum(run["slots"] for run in runs.values()),
        "w1_slave_reads": len(reads),
        "sysfs_yes": sum(r["status"] == "YES" for r in reads),
        "sysfs_no": sum(r["status"] == "NO" for r in reads),
        "read_attempts_excluding_probes": sum(r["attempts"] for r in reads),
    }
    result = {
        "ok": not errors,
        "errors": errors,
        "totals": totals,
        "grid": counts,
        "runs": runs,
    }
    (OUT / "results.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "runs"}))
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
