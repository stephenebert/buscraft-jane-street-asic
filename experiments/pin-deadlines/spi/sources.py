# SPDX-License-Identifier: Apache-2.0
"""Pinned offline inputs. Run separately with a trusted checkout to audit provenance."""
import hashlib
from io import BytesIO
import json
from pathlib import Path
import runpy
import sys
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
VIEWS = ("fast_1p32V_m40C", "typ_1p20V_25C", "slow_1p08V_125C")
IMAGES = {
    "base": "d0ca3ac76f847acad846bda1d25fc7ce48c404fc381e92d2c8b519de0d4e1390",
    "pilot": "2d6c8feb6354cff00627ca0c13e3a8c48f7280aa066921476d0b34f345150938",
}
PINS_SHA = "cdaaeac8bff44e62a996a1492c04d125b4c0f334b985fef17f8cd4d3e49846e6"


def require(ok, why):
    if not ok:
        raise ValueError(why)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def checked(raw, sha, label):
    require(digest(raw) == sha, "changed input: " + label)
    return raw


def image(name):
    data = checked((HERE / (name + ".hex")).read_bytes(), IMAGES[name], name)
    return tuple(int(line, 16) for line in data.splitlines())


def pin_archive():
    raw = checked((HERE / "pins.zip").read_bytes(), PINS_SHA, "pins.zip")
    return ZipFile(BytesIO(raw))


def route_snapshot(raw):
    """Select the default route on engine 0 from the separate timing extraction."""
    d = json.loads(raw)
    require((d["period_ns"], d["input_delay_ns"], d["output_delay_ns"]) == (20, 10, 10),
            "STA constraints")
    routes = {}
    for view in VIEWS:
        c = d["corners"][view]
        record = {}
        for label, pin, kind in (("CS", 3, "inputs"), ("SCLK", 2, "inputs"),
                                 ("MOSI", 0, "inputs"), ("MISO", 1, "outputs"), ("OE", 1, "oe")):
            route = c[kind][0][pin][pin]
            fields = ("max", "min", "boundary_ns", "setup_ns", "hold_ns") if kind == "inputs" else (
                "max", "min", "delay_ns")
            record[label] = {e: {f: route[e][f] for f in fields} for e in ("rise", "fall")}
        routes[view] = record
    return (json.dumps(routes, indent=2, sort_keys=True) + "\n").encode()


def extract(repo):
    """Read-only. Returns original unmodified bytes, including complete .pins members."""
    pilot = repo / "experiments/spi-replies/pilot"
    build = repo / "results/build7"
    cert = build / "certificates"
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(repo))
    assemble = runpy.run_path(str(pilot / "firmware.py"))["assemble"]
    from examples.build6.serial.spi import crc8
    base = (cert / "spi-target.hex").read_bytes()
    require(assemble(False) == base == "".join(f"{w:04x}\n" for w in crc8().words).encode(),
            "original firmware differs")
    blobs = {"base": base, "pilot": assemble(True)}
    for name, data in blobs.items():
        checked(data, IMAGES[name], name)
    views = json.loads((build / "census/delay-inputs.json").read_bytes())["views"]
    receipts = json.loads((pilot / "delays.json").read_bytes())
    pins = {}
    with ZipFile(cert / "prior-captures.zip") as old, ZipFile(pilot / "delays.zip") as new:
        for view in VIEWS:
            key = "nom_" + view
            ref = json.loads(old.read(key + "/checked.json"))
            candidate = receipts["candidate-" + key]
            require(ref["sdf"] == candidate["sdf"] == views[key]["adapted"], "delay model")
            require(ref["image"] == IMAGES["base"] and candidate["image"] == IMAGES["pilot"],
                    "recorded firmware differs")
            pins["base-" + view] = checked(old.read(key + "/crc.pins"), ref["sha256"], key)
            pins["pilot-" + view] = checked(new.read("candidate-" + key + ".pins"),
                                           candidate["pins"], key)
    pins["rtl.json"] = (pilot / "rtl.json").read_bytes()
    pins["screen.json"] = (build / "hx711-bound.json").read_bytes()
    pins["sta.json"] = route_snapshot((HERE.parent / "routes/routes.json").read_bytes())
    return blobs, pins


if __name__ == "__main__":
    blobs, pins = extract(Path(sys.argv[1]).resolve())
    with pin_archive() as archive:
        require(set(archive.namelist()) == set(pins), "archive members")
        for name, raw in pins.items():
            require(archive.read(name) == raw, "different " + name)
    for name, raw in blobs.items():
        require((HERE / (name + ".hex")).read_bytes() == raw, "different " + name)
    print("Both firmware images, six pin files, RTL results, STA screen and routes match.")
