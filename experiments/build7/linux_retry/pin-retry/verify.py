"""Check a cache retry at two boundaries: guest calls and captured I2C traffic."""
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import re

from experiments.build7.blind.run import FREEZE, NET, check_inputs, require
from experiments.build7.census.bench import image
from experiments.build7.driver_matrix import firmware, pincheck, verify

KERNELS = ("stock", "patched")
DRIVERS = ("ds1621", "lm77")
CODES = (6, 121)
MODELS = ("rtl", "gates")
BASE = Path("..")
RECEIPT = BASE / "verified.json"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read_rows(folder):
    return [json.loads(row) for row in (folder / "exchanges.jsonl").read_text().splitlines()]


def read_pins(folder):
    rows = (folder / "pins.csv").read_text().splitlines()
    require(rows[0] == "ns,host,drive,pads,oe", "pin header")
    return [(int(ns), state) for ns, state in (row.split(",", 1) for row in rows[1:])]


def check_inputs_and_guests():
    check_inputs()
    prior = json.loads(RECEIPT.read_text())
    require(prior["linux"] == "7.3.8" and prior["hosted_netlist_sha256"] == FREEZE["netlist"],
            "baseline identity")
    for name in ("guest.py", "wire.h", "firmware.py", "pins_tb.sv"):
        require(Path(name).read_bytes() == (verify.HERE / name).read_bytes(), name)
    source = (verify.HERE / "run.py").read_text()
    require(source.replace("len(phases(driver))", "12") == Path("trial.py").read_text(), "runner")
    guest = (verify.HERE / "guest.c").read_text()
    new_wait = r'''        if (i == 9)
            printf("MATRIX_RETRY_START ms=%lld\n", monotonic_ms());
        else
            sleep_for_cache_expiry();'''
    require(guest.replace("        sleep_for_cache_expiry();", new_wait) == Path("guest.c").read_text(),
            "guest changes")
    builds = prior["controls"]["guests"]
    for kernel in KERNELS:
        require(digest(Path(kernel, "kernel/Image")) == builds[kernel]["kernel/Image"], "kernel")
        require(digest(Path(kernel, "gates", NET)) == FREEZE["netlist"], "netlist")
        require(digest(Path(kernel, "guest.cpio.gz")) == digest(Path("guest.cpio.gz")), "initramfs")
    return prior


def read_guest(log, kernel, driver, code):
    cmd = f"Kernel command line: console=ttyAMA0 rdinit=/init panic=1 -- {driver} 72 12 {code}"
    require(log.count("Linux version 7.3.8 ") == 1 and log.splitlines().count(cmd) == 1, "wrong boot")
    require(not any(s in log for s in ("WARNING:", "Oops:", "BUG:", "Kernel panic")), "kernel fault")
    lines = [line for line in log.splitlines() if line.startswith("MATRIX_")]
    require(len(lines) == 16 and lines[0] == f"MATRIX_DRIVER {driver}"
            and lines[-2:] == ["MATRIX_GUEST_COMPLETE", "MATRIX_GUEST_EXIT 0"], "guest status")
    retry = re.fullmatch(r"MATRIX_RETRY_START ms=(\d+)", lines.pop(9))
    require(retry, "missing guest retry marker")
    started = int(retry.group(1))
    values = []
    last = 0
    for i, line in enumerate(lines[1:-2], 1):
        m = re.fullmatch(rf"MATRIX_SAMPLE {i} errno=(\d+)(?: value=(-?\d+))? ms=(\d+)", line)
        require(m, line)
        err, temp, stamp = m.groups()
        require((int(err) == 0) == (temp is not None), "invalid sysfs sample")
        if i == 9:
            delta = started - last
            require(0 <= delta < 100 and started <= int(stamp), "retry outside cache window")
        else:
            require(int(stamp) - last >= 8100, "missing guest wait")
        last = int(stamp)
        values.append(int(temp) if temp is not None else f"E{err}")
    initial, normal, wrong, late = ((24000, 28000, 31000, -114000) if driver == "ds1621"
                                     else (16000, 32000, 48000, -2032000))
    false = 0 if code == 6 else (-438 if driver == "ds1621" else -7500)
    expected = [initial, initial, normal, wrong, normal, 0, normal]
    if kernel == "stock":
        expected.extend([false, false, normal, late, normal])
    else:
        expected.extend([f"E{code}", normal, late, normal, normal])
    require(values == expected, "unexpected sysfs results")
    return values, delta


def expected_history(old, kernel):
    """Model only the schedule change. Every line state and timing comes from prior captures."""
    rows = read_rows(old)
    pins = read_pins(old)
    if kernel == "stock":
        # The cache hit inserts a guest call without advancing either engine.
        return [dict(r, phase=r["phase"] + 1) if r["phase"] >= 9 else r for r in rows], pins
    # A successful immediate retry consumed marked read 9, so the final guest
    # query repeats one full normal refresh after the prior 11-read history.
    group = [r for r in rows if r["phase"] == 11]
    start = rows[-len(group) - 1]["ns"]
    period = rows[-1]["ns"] - start
    extra = [dict(r, seq=r["seq"] + len(group), phase=12, ns=r["ns"] + period) for r in group]
    return rows + extra, pins + [(t + period, state) for t, state in pins if t > start]


def check_bus(folder, old, kernel, driver, reference):
    require(digest(old / "pins.csv") == reference["pins_sha256"], "baseline pins")
    original = pincheck.verify(old)
    require(original["alarm_phases"] == [2, 4, 6, 8, 10], "baseline alarm phases")
    expected_rows, expected_pins = expected_history(old, kernel)
    actual = read_rows(folder)
    require(actual == expected_rows, "guest calls or transfers disagree")
    require(read_pins(folder) == expected_pins, "wire transition history")
    frames, strobes, alarms, setup = pincheck.decode(folder / "pins.csv")
    require(len(frames) == len(actual) and setup >= 100, "frame count or setup")
    marked = [row for row in actual if row["mark"]]
    require(len(marked) == (11 if kernel == "stock" else 12), "measurement count")
    require(len(strobes) == 2 * len(marked) and len(alarms) == 10, "edge count")
    require([r["phase"] for r in marked if r["rx"] is None] == [8], "NACK location")
    alarm_calls = []
    for i, (lo, hi) in enumerate(zip(strobes[::2], strobes[1::2])):
        window = [t for t in alarms if lo < t < hi]
        if window:
            require(len(window) == 2 and window[1] - window[0] == 180, "alarm duration")
            alarm_calls.append(marked[i]["phase"])
    require(alarm_calls == [2, 4, 6, 8, 11 if kernel == "stock" else 10], "observer scope")
    retry = [r for r in actual if r["phase"] == 9]
    require(len(retry) == (0 if kernel == "stock" else (4 if driver == "ds1621" else 6)),
            "retry transfer count")
    data = [r["rx"] for r in retry if r["mark"]]
    require(data == ([] if kernel == "stock" else ["1c00" if driver == "ds1621" else "0200"]),
            "retry measurement bytes")
    return dict(transfers=len(actual), marked_reads=len(marked), retry_transfers=len(retry),
                retry_measurements=data, alarm_guest_calls=alarm_calls,
                pins_sha256=digest(folder / "pins.csv"), transfers_sha256=digest(folder / "exchanges.jsonl"))


def check_case(folder, kernel, driver, code, prior):
    name = f"{driver}-{code}"
    old = BASE / folder
    tx, watch = firmware.target(driver), firmware.watcher(driver)
    require((folder / "target.hex").read_text() == image(tx), "emulator image")
    require((folder / "watch.hex").read_text() == image(watch), "observer image")
    require((folder / "sim.log").read_text() == f"READY {len(tx)} {len(watch)}\n", "readback")
    require(not (folder / "qemu.log").read_bytes(), "QEMU stderr")
    samples, delta = read_guest((folder / "linux-console.log").read_text(), kernel, driver, code)
    bus = check_bus(folder, old, kernel, driver, prior["pin_tests"][name][kernel])
    return dict(samples_mC_or_errno=samples, **bus), delta


def study():
    prior = check_inputs_and_guests()
    cases = {}
    for kernel, driver, code in product(KERNELS, DRIVERS, CODES):
        name = f"{driver}-{code}"
        folders = [Path(kernel, "evidence", model, name) for model in MODELS]
        a, b = [check_case(f, kernel, driver, code, prior) for f in folders]
        require(a[0] == b[0], "RTL and gates diverged")
        for file in verify.FILES:
            if file != "linux-console.log":
                require((folders[0] / file).read_bytes() == (folders[1] / file).read_bytes(), file)
        cases[f"{kernel}-{name}"] = dict(**a[0], retry_start_ms_after_error={"rtl": a[1], "gates": b[1]},
            console_sha256={f.parent.name: digest(f / "linux-console.log") for f in folders})
        print(kernel, name, "error and retry", a[0]["samples_mC_or_errno"][7:9],
              "retry transfers", a[0]["retry_transfers"], "alarm calls", a[0]["alarm_guest_calls"])
    for kernel, driver in product(KERNELS, DRIVERS):
        changed = [cases[f"{kernel}-{driver}-{c}"] for c in CODES]
        for key in ("pins_sha256", "transfers_sha256"):
            require(changed[0][key] == changed[1][key], "mapping changed traffic")
    return dict(boots=16, sysfs_reads=192, linux=prior["linux"], netlist_sha256=FREEZE["netlist"],
                baseline_sha256=digest(RECEIPT), cases=cases,
                inputs={name: digest(Path(name)) for name in ("guest.c", "guest.cpio.gz", "trial.py",
                        "guest.py", "firmware.py", "pins_tb.sv", "run.py", "wire.h")})


if __name__ == "__main__":
    report = study()
    receipt = Path("report.json")
    if receipt.exists():
        require(json.loads(receipt.read_text()) == report, "receipt mismatch")
    else:
        receipt.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print("Verified 16 boots, 192 sysfs calls, pin and alarm histories on both models.")
