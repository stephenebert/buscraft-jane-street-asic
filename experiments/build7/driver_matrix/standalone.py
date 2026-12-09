# SPDX-License-Identifier: Apache-2.0
"""Reproduce two Linux hwmon read failures in QEMU without a chip model."""

import argparse
from hashlib import sha256
from itertools import product
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from . import guest

HERE = Path(__file__).resolve().parent
RESULTS = HERE.parents[2] / "results/build7/driver_matrix"
KERNELS = ("stock", "patched")
CASES = tuple(product(KERNELS, ("ds1621", "lm77"), (6, 121)))
# Temperature bytes, MSB first. Only phase 5 fails, returning no data.
WORDS = {
    "ds1621": ("1800", "0000", "f880", "1c00", None, "1c00"),
    "lm77": ("0100", "0000", "ff88", "0200", None, "0200"),
}


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def boot(work, folder, driver, code):
    """The adapter supplies registers without knowing which kernel is running."""
    register = b"\xaa" if driver == "ds1621" else b"\x00"
    seen = set()
    traffic = []

    def exchange(seq, phase, tx, length):
        rx = "00" * length
        if tx == register and length == 2 and phase not in seen:
            require(1 <= phase <= 6, "temperature read outside the test")
            seen.add(phase)
            rx = WORDS[driver][phase - 1]
        traffic.append([seq, phase, tx.hex(), length, rx])
        return None if rx is None else bytes.fromhex(rx)

    folder.mkdir()
    guest.interactive(work, folder, driver, 0x48, 6, code, exchange)
    require(not (folder / "qemu.log").read_bytes(), f"QEMU stderr in {folder}")
    (folder / "adapter.jsonl").write_text("".join(json.dumps(row) + "\n" for row in traffic))


def transactions(driver, kernel):
    """Check every command, including probe, limits and LM77's second read."""
    ds = driver == "ds1621"
    rows = [(0, "ac", 1, "00"), (0, "ee", 0, "")] if ds else [(0, "01", 1, "00")]
    for phase, word in enumerate(WORDS[driver], 1):
        if ds:
            rows.append((phase, "ac", 1, "00"))
        rows.append((phase, "aa" if ds else "00", 2, word))
        if word is None and kernel == "patched":
            continue
        extra = ("a2", "a1") if ds else ("03", "04", "05", "02", "00")
        rows.extend((phase, reg, 2, "0000") for reg in extra)
    return [[seq, *row] for seq, row in enumerate(rows, 1)]


def readings(log, driver, code):
    lines = log.splitlines()
    cmd = f"Kernel command line: console=ttyAMA0 rdinit=/init panic=1 -- {driver} 72 6 {code}"
    require("Linux version 6.12.0 " in log and lines.count(cmd) == 1, "wrong boot")
    require(
        not any(e in log for e in ("WARNING:", "Oops:", "BUG:", "Kernel panic")), "kernel fault"
    )
    events = [line for line in lines if line.startswith("MATRIX_")]
    require(
        len(events) == 9
        and events[0] == f"MATRIX_DRIVER {driver}"
        and events[-2:] == ["MATRIX_GUEST_COMPLETE", "MATRIX_GUEST_EXIT 0"],
        "guest status",
    )
    values = []
    previous = 0
    for i, line in enumerate(events[1:-2], 1):
        match = re.fullmatch(rf"MATRIX_SAMPLE {i} errno=(\d+)(?: value=(-?\d+))? ms=(\d+)", line)
        require(match, line)
        err, temp, stamp = match.groups()
        require(int(stamp) >= previous + 8100, "cache interval")
        previous = int(stamp)
        require((int(err) == 0) == (temp is not None), "invalid sysfs result")
        values.append(int(temp) if temp is not None else f"E{err}")
    return values


def check(archive):
    cases = {}
    with ZipFile(archive) as z:
        builds = json.loads(z.read("guests.json"))
        for kernel, driver, code in CASES:
            name = f"{kernel}-{driver}-{code}"
            rows = [json.loads(line) for line in z.read(f"{name}/adapter.jsonl").splitlines()]
            require(rows == transactions(driver, kernel), f"{name} adapter history")
            values = readings(z.read(f"{name}/linux-console.log").decode(), driver, code)
            ds = driver == "ds1621"
            initial, normal = (24000, 28000) if ds else (16000, 32000)
            fault = 0 if code == 6 else (-438 if ds else -7500)
            if kernel == "patched":
                fault = f"E{code}"
            require(values == [initial, 0, -7500, normal, fault, normal], f"{name}: {values}")
            cases[name] = values
            print(f"{name:20}", *values)
    return dict(
        guests=builds,
        captures_sha256=digest(archive),
        source_sha256={f: digest(HERE / f) for f in ("guest.py", "standalone.py")},
        columns=["initial", "zero", "negative", "before", "failure", "recovery"],
        units="millidegrees Celsius or E followed by errno",
        samples=cases,
    )


def run(stock, patched, output):
    work = dict(stock=stock, patched=patched)
    builds = {
        k: {f: digest(w / f) for f in ("kernel/.config", "kernel/Image", "guest.cpio.gz")}
        for k, w in work.items()
    }
    for file in builds["stock"]:
        same = builds["stock"][file] == builds["patched"][file]
        require(same == (file != "kernel/Image"), f"unexpected kernel comparison: {file}")
    builds["image"] = os.environ.get("MATRIX_IMAGE", guest.IMAGE)
    output.mkdir(parents=True)
    archive = output / "captures.zip"
    with TemporaryDirectory(dir=output) as tmp, ZipFile(archive, "x", ZIP_DEFLATED) as z:
        z.writestr("guests.json", json.dumps(builds, sort_keys=True))
        for kernel, driver, code in CASES:
            folder = Path(tmp) / f"{kernel}-{driver}-{code}"
            boot(work[kernel], folder, driver, code)
            for f in ("linux-console.log", "adapter.jsonl"):
                z.write(folder / f, f"{folder.name}/{f}")
    report = check(archive)
    (output / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", nargs=3, type=Path, metavar=("STOCK", "PATCHED", "NEW_OUTPUT"))
    args = parser.parse_args()
    if args.run:
        run(*args.run)
    else:
        folder = RESULTS / "standalone"
        report = check(folder / "captures.zip")
        require(report == json.loads((folder / "report.json").read_text()), "standalone receipt")
        original = json.loads((RESULTS / "repair/report.json").read_text())
        require(report["guests"] == dict(original["guests"], image=guest.IMAGE), "guest identity")
    print("8 boots, 48 sysfs reads. Genuine 0 and -7500 m°C passed on both kernels.")


if __name__ == "__main__":
    main()
