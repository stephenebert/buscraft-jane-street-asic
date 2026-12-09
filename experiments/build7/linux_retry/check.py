"""Verify both Linux 7.3.8 runs against their wires and the Linux 6.12 study."""
from hashlib import sha256
from itertools import product
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from experiments.build7.driver_matrix import pincheck, repair, verify
from experiments.build7.driver_matrix import firmware as fw
from experiments.build7.driver_matrix import standalone as original
from experiments.build7.blind.run import check_inputs, FREEZE, require
from experiments.build7.census.bench import image
from controls import standalone

VERSION = "7.3.8"
SOURCE = "92e118f37ec9971bb20f91144cc5907fac4af7899f60109681ce2462e0e22eec"
SAMPLES = {
    "ds1621": [24000, 24000, 28000, 31000, 28000, 0, 28000, None, 28000, -114000, 28000],
    "lm77": [16000, 16000, 32000, 48000, 32000, 0, 32000, None, 32000, -2032000, 32000],
}


def digest(path):
    with path.open('rb') as f:
        return sha256_stream(f)


def sha256_stream(f):
    h = sha256()
    for chunk in iter(lambda: f.read(1 << 20), b""):
        h.update(chunk)
    return h.hexdigest()


def check_driver_files():
    require(digest(Path("linux-7.3.8.tar.xz")) == SOURCE, "source archive")
    with TemporaryDirectory(dir=".") as tmp:
        src = Path(tmp) / "linux-7.3.8"
        paths = [f"drivers/hwmon/{d}.c" for d in SAMPLES]
        subprocess.run(["tar", "xf", "linux-7.3.8.tar.xz", "-C", tmp,
                        *(f"linux-7.3.8/{p}" for p in paths)], check=True)
        for p in paths:
            require((src / p).read_bytes() == (Path("stock/kernel") / Path(p).name).read_bytes(), p)
        patches = [verify.HERE / "patches" / f"{d}.patch" for d in SAMPLES]
        subprocess.run(["git", "apply", *patches], cwd=src, check=True)
        for p in paths:
            require((src / p).read_bytes() == (Path("patched/kernel") / Path(p).name).read_bytes(), p)
    for file in ("guest.py", "standalone.py"):
        source = (original.HERE / file).read_bytes()
        require((Path("controls") / file).read_bytes() ==
                source.replace(b"Linux version 6.12.0 ", b"Linux version 7.3.8 "), file)
    receipt = standalone.check(Path("standalone/captures.zip"))
    require(receipt == json.loads(Path("standalone/report.json").read_text()), "standalone receipt")
    require(receipt["samples"] == json.loads((verify.OUT / "standalone/report.json").read_text())["samples"],
            "standalone values differ from 6.12")
    require(receipt["guests"]["image"] == os.environ.get("MATRIX_IMAGE", original.guest.IMAGE), "QEMU container")
    for kernel in ("stock", "patched"):
        root = Path(kernel)
        for file, expected in receipt["guests"][kernel].items():
            require(digest(root / file) == expected, (kernel, file))
        require((root / "kernel/release").read_text().strip() == VERSION, "kernelrelease")
    for file in ("kernel/.config", "guest.cpio.gz", "kernel/Image"):
        match = (Path("stock") / file).read_bytes() == (Path("patched") / file).read_bytes()
        require(match == (file != "kernel/Image"), file)
    return receipt


def samples(log, driver, code):
    lines = log.splitlines()
    cmd = f"Kernel command line: console=ttyAMA0 rdinit=/init panic=1 -- {driver} 72 11 {code}"
    require(log.count(f"Linux version {VERSION} ") == 1 and lines.count(cmd) == 1, "wrong boot")
    require(not any(x in log for x in ["WARNING:", "Oops:", "BUG:", "Kernel panic"]), "kernel fault")
    events = [s for s in lines if s.startswith('MATRIX_')]
    require(events[0] == f"MATRIX_DRIVER {driver}" and len(events) == 14 and
            events[-2:] == ["MATRIX_GUEST_COMPLETE", "MATRIX_GUEST_EXIT 0"], "guest status")
    values = []
    previous = 0
    for i, line in enumerate(events[1:-2], 1):
        m = re.fullmatch(rf"MATRIX_SAMPLE {i} errno=(\d+)(?: value=(-?\d+))? ms=(\d+)", line)
        require(m, line)
        err, temp, stamp = m.groups()
        require(int(stamp) - previous >= 8100, "cache interval")
        previous = int(stamp)
        require((int(err) == 0) == (temp is not None), line)
        values.append(int(temp) if temp is not None else f"E{err}")
    return values


def check_pins(folder, ref, kernel, model, driver, code):
    name = f"{driver}-{code}"
    observed = samples((folder / "linux-console.log").read_text(), driver, code)
    expected = SAMPLES[driver].copy()
    stock_value = 0 if code == 6 else (-438 if driver == "ds1621" else -7500)
    expected[7] = stock_value if kernel == "stock" else f"E{code}"
    require(observed == expected, (folder, observed))
    for f in verify.FILES:
        before = ref.read(f"{kernel}/{model}/{name}/{f}")
        after = (folder / f).read_bytes()
        if f == "linux-console.log":
            def clean(data):
                return [s.partition(" ms=")[0] for s in data.decode().splitlines()
                        if s.startswith("MATRIX_SAMPLE ")]
            require(clean(before) == clean(after), f"new sysfs data in {folder}")
        else:
            require(before == after, f"changed from 6.12: {folder}/{f}")
    require((folder / "target.hex").read_text() == image(fw.target(driver)), "target mismatch")
    require((folder / "watch.hex").read_text() == image(fw.watcher(driver)), "watcher mismatch")
    wire = pincheck.verify(folder)
    require(wire["marked_reads"] == 11 and wire["alarms"] == wire["recoveries"] == 5, folder)
    require(wire["measurements"][7]["rx"] is None and wire["address_nacks"] == 1, folder)
    return {"samples": observed, "pins_sha256": digest(folder / "pins.csv"),
            "alarms": wire["alarms"], "recoveries": wire["recoveries"], "exchanges": wire["exchanges"]}


def check():
    check_inputs()
    controls = check_driver_files()
    archive = verify.OUT / "repair/traces.zip"
    baseline = json.loads((verify.OUT / "repair/report.json").read_text())
    require(digest(archive) == baseline["traces_sha256"], "6.12 baseline")
    require(FREEZE["netlist"] == baseline["netlist_sha256"], "hosted model mismatch")
    for variant in ("stock", "patched"):
        require(digest(Path(variant, "gates/tt_um_stephen_ebert_flex6.nl.v")) == FREEZE["netlist"],
                "netlist")
    results = {}
    with ZipFile(archive) as ref:
        for driver, code in product(SAMPLES, [6, 121]):
            name = f"{driver}-{code}"
            cases = {}
            for kernel in ("stock", "patched"):
                folders = [Path(kernel, "evidence", m, name) for m in ("rtl", "gates")]
                report = [check_pins(f, ref, kernel, f.parent.name, driver, code) for f in folders]
                require(report[0] == report[1], f"model mismatch {name}")
                for file in verify.FILES:
                    if file != "linux-console.log":
                        require((folders[0] / file).read_bytes() == (folders[1] / file).read_bytes(), file)
                cases[kernel] = report[0]
            cases["early_return"] = repair.compare_bus(Path("stock/evidence/rtl", name),
                                                       Path("patched/evidence/rtl", name), driver)
            results[name] = cases
        for driver, kernel in product(SAMPLES, ("stock", "patched")):
            require(results[f"{driver}-6"][kernel]["pins_sha256"] ==
                    results[f"{driver}-121"][kernel]["pins_sha256"], "errno changed pins")
    sources = {str(p): digest(p) for kernel in ("stock", "patched") for p in Path(kernel, "kernel").glob("*.c")}
    harness = {p: digest(verify.HERE / p) for p in ("guest.py", "guest.c", "fixture.c", "wire.h", "run.py",
               "pincheck.py", "kernel.requested", "patches/ds1621.patch", "patches/lm77.patch")}
    return {"linux": VERSION, "source_sha256": SOURCE, "driver_hashes": sources, "inputs": harness,
            "hosted_netlist_sha256": FREEZE["netlist"], "6.12_baseline_sha256": digest(archive),
            "controls": controls, "pin_tests": results}


if __name__ == "__main__":
    result = check()
    output = Path("verified.json")
    if output.exists():
        require(json.loads(output.read_text()) == result, "different test report")
    else:
        output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print("PASS. 8 standalone boots and 16 pin-backed boots. 224 sysfs reads match Linux 6.12.")
