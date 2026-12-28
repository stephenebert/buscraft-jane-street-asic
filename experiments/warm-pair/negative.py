"""Negative controls for the offline audit. Only temporary copies are changed."""

import csv
import json
import shutil
import tempfile
from pathlib import Path

import audit


def release(path, seq, pad):
    """Remove one pad's low pulse from both the pin trace and the slot sample."""
    pins = path / "pins.csv"
    with pins.open() as f:
        rows = []
        for row in csv.reader(f):
            if row[1] == str(seq):
                oe = int(row[6], 16) & ~pad
                row[6] = f"{oe:02x}"
                row[4] = "0" if oe else row[3]
                if rows[-1][1:] == row[1:]:  # No edge left at this time.
                    continue
            rows.append(row)
    with pins.open("w", newline="") as f:
        csv.writer(f, lineterminator="\n").writerows(rows)
    log = path / "sim.log"
    lines = log.read_text().splitlines()
    for i, line in enumerate(lines):
        if line.startswith(f"SLOT {seq} "):
            fields = line.split()
            oe = int(fields[6], 16) & ~pad
            fields[5:7] = ["0" if oe else "1", f"{oe:02x}"]
            lines[i] = " ".join(fields)
    log.write_text("\n".join(lines) + "\n")


def substitute_reading(path, work):
    """Give both Linux records the same valid reading from the other kernel."""
    slave = path / "linux/w1_slave.txt"
    sysfs = path / "linux/sysfs.log"
    old = slave.read_bytes()
    new = (work / "runs/new/linux/w1_slave.txt").read_bytes()
    slave.write_bytes(new)
    sysfs.write_bytes(
        sysfs.read_bytes()
        .replace(old, new)
        .replace(f"W1 bytes {len(old)} ".encode(), f"W1 bytes {len(new)} ".encode())
    )


def tests(work):
    cases = [
        ("pair", "slot 35 B read ", "B released the first data bit while A kept DQ low"),
        (
            "zero",
            "reset 107 unexpected alarm pair [1, 1]",
            "The zero control lost its alarm response",
        ),
        (
            "old",
            "w1_slave does not confirm the last bus read",
            "Linux reported t=21000 for a bus reading of zero",
        ),
    ]
    rejected = []
    original = audit.RUNS
    try:
        with tempfile.TemporaryDirectory() as tmp:
            audit.RUNS = Path(tmp)
            for tag, reason, description in cases:
                path = shutil.copytree(
                    work / "runs" / tag, audit.RUNS / tag, copy_function=shutil.copyfile
                )
                reports = {}
                audit.audit(tag, reports, {})  # Require the unmodified copy to pass.
                if tag == "pair":
                    release(path, 35, 0x10)
                elif tag == "zero":
                    release(path, 116, 0x01)
                else:
                    substitute_reading(path, work)

                record = path / "complete.json"
                stamp = json.loads(record.read_text())
                for name in stamp["files"]:
                    stamp["files"][name] = audit.digest(path / name)
                record.write_text(json.dumps(stamp))
                audit.verify_record(path, tag, "rtl", reports[tag]["slots"])
                try:
                    audit.audit(tag, {}, {})
                except ValueError as err:
                    if not str(err).startswith(reason):
                        raise
                    rejected.append(description)
                else:
                    raise AssertionError(f"Audit accepted a changed run ({description})")
    finally:
        audit.RUNS = original
    return rejected
