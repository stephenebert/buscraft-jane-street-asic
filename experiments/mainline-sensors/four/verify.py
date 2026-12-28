# SPDX-License-Identifier: Apache-2.0
"""Audit the captured runs without Docker, Icarus, Linux sources or writable files."""
import csv
from hashlib import sha256
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import sys
import zipfile

if not __debug__ or sys.version_info < (3, 9):
    sys.exit("Use Python 3.9 or later with assertions enabled.")

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("BUSCRAFT_ROOT", HERE.parents[2])).resolve()
EXP = ROOT / "experiments/four-thermometers"
sys.path[:0] = [str(EXP), str(ROOT)]
import check
import target

spec = importlib.util.spec_from_file_location("prior", EXP / "verify.py")
prior = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prior)
TRACE = ("requests.txt", "pins.csv", "exchange.jsonl", "sim.log")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def inputs(pack):
    meta = prior.read(HERE / "inputs.json")
    assert meta["commit"] == "a79543c10b2022bbe6bc557a4c2f945f3b959e9e"
    assert meta["archive"] == "a3b39a75eef7a714b1d5570108da5db2d685115b43bf4b17380ab4fe7a6ba17b"
    for base, files in ((ROOT, meta["repository"]), (HERE, meta["local"])):
        for name, sha in files.items():
            assert digest(base / name) == sha, name
    words = target.program()
    assert len(words) == 328
    assert "".join(f"{word:04x}\n" for word in words) == (EXP / "target.hex").read_text()
    assert digest(EXP / "key.json") == prior.read(EXP / "draw.json")["key"]
    assert digest(EXP / "recordings.zip") == prior.PACK
    stock, fixed = meta["stock"], meta["fixed"]
    assert stock["kernel/Image"] != fixed["kernel/Image"]
    log = (pack / "build.log").read_text().splitlines()
    assert log[0] == "linux.tar: OK"
    for build in (stock, fixed):
        assert all(f"{sha}  {name}" in log for name, sha in build.items())
    assert meta["image"] == prior.read(EXP / "freeze.json")["image"]
    for name in ("kernel/.config", "kernel/fixture.ko", "kernel/release", "guest.aarch64", "guest.cpio.gz"):
        assert stock[name] == fixed[name], name
    assert digest(pack / "kernel.config") == stock["kernel/.config"]
    config = (pack / "kernel.config").read_text().splitlines()
    for sensor in ("LM77", "LM92"):
        assert f"CONFIG_SENSORS_{sensor}=y" in config
    return prior.read(EXP / "key.json")["groups"]


def score(case, group, control, fixed, out):
    for file, sha in prior.read(case / "hashes.json").items():
        assert digest(case / file) == sha, (case.name, file)
    assert digest(case / "target.hex") == digest(EXP / "target.hex")
    assert not (case / "sim.err").read_bytes()
    calls, clocks = [], []
    errors = 0
    for lane, rows in enumerate(check._rows(case / "pins.csv")):
        driver, limits = group["drivers"][lane], group["limits"][lane]
        transfers, times = check._decode(rows)
        expected, plan = check._plan(driver, limits, fixed)
        assert transfers == expected, (case.name, lane)
        calls.append(transfers)
        if control:
            clocks.append(prior.aligned_clocks(rows, transfers, times))
        console = case / f"lane{lane}/linux-console.log"
        log = console.read_text()
        assert "Linux version 7.4.0 " in log and "MATRIX_GUEST_COMPLETE" in log
        assert "MATRIX_ATTRIBUTE temp1_input" in log
        assert not any(s in log for s in ("Kernel panic", "Oops:", "BUG:"))
        values = check._console(console, driver, limits)
        assert values == plan["values_mc"], (case.name, lane, values)
        stamps = list(map(int, re.findall(r"MATRIX_SAMPLE [1-6] .*? ms=(\d+)", log)))
        assert len(stamps) == 6 and all(b - a >= 8100 for a, b in zip(stamps, stamps[1:]))
        words = [rx.hex() for tx, rx in transfers if tx == b"\0"]
        if driver == "lm77":
            assert words[::2] == words[1::2]
            words = words[::2]
        assert words == plan["words"]
        for index, value in enumerate(values):
            intended = plan["temperatures_mc"][index]
            low = int(words[index], 16) & 1
            assert (value != intended) == (not fixed and intended == -500 and low == 1)
            errors += value != intended
            out.writerow([case.name, lane, driver, index + 1, ([10, 10] + limits)[index],
                          intended, words[index].upper(), low, value])
    if control:
        assert len(clocks) == 4 and all(row == clocks[0] for row in clocks)
    prior.bridge(case, calls)
    return errors


def audit(pack, old, groups):
    text = io.StringIO()
    out = csv.writer(text, lineterminator="\n")
    out.writerow("case lane driver sample limit_C intended_mC pin_hex low reported_mC".split())
    for label, group, reference in (("A", 0, "draw1/f42de0db3da6"),
                                    ("B", 1, "draw1/f9197fe7fd84"),
                                    ("aligned", 0, "aligned1/0fd159c83fbe")):
        for build in ("stock", "fixed"):
            case = pack / f"{label}-{build}"
            # Same pins as the original 7.3.8 recording and therefore the same
            # four-way overlap. Only the aligned historical reference used gates.
            for name in TRACE:
                assert (case / name).read_bytes() == (old / reference / name).read_bytes(), (case.name, name)
            errors = score(case, groups[group], label == "aligned", build == "fixed", out)
            assert errors == (4 if build == "stock" else 0)
    return text.getvalue()


if __name__ == "__main__":
    with zipfile.ZipFile(HERE / "recordings.zip") as new, zipfile.ZipFile(EXP / "recordings.zip") as old:
        pack = zipfile.Path(new)
        samples = audit(pack, zipfile.Path(old), inputs(pack))
        assert samples == (HERE / "samples.csv").read_text()
    print("PASS  Linux 7.4.0 RTL primary, 16 boots, 416 transfers, errors 8/48 stock and 0/48 fixed")
    print("PASS  Aligned RTL control, 8 boots, 208 transfers, errors 4/24 stock and 0/24 fixed")
    print("PASS  All six pin traces, requests and exchanges match the original schedules byte for byte")
