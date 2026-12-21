# SPDX-License-Identifier: Apache-2.0
"""Check the draw, first hand-ins and boot records against the original manifests."""
from datetime import datetime
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import sys
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "which-sensor"))
from corpus import ARCHIVE, STOCK, require
from design import target, watch
from freeze.draw import draw

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PACK = "f452039f11c63295406e0b2d74aed72484426de153686f27fe0638093e2dd97f"
ORIGINAL = "fe1e04734c0c4b12452d0833ff2cc19c52971a0d71a63c74c34d3db5324b5807"
MODELS = ("rtl", "gates")
ARMS = ("clean", "challenge")
RETRIES = ("adm1029", "emc2103", "max6697")
ISA = "infrastructure/isa-probe/"
# Zero-based offsets: address+W, address+R, pointer, B0, A0, width, B1, A1.
IMMEDIATES = [21, 23, 54, 78, 87, 90, 109, 118]


def digest(data):
    return sha256(data).hexdigest()


def manifest(data):
    return {name: h for h, name in (line.split(None, 1) for line in data.decode().splitlines())}


def inputs(z):
    archived = z.read("evidence.sha256")
    require(digest(archived) == ORIGINAL, "original evidence manifest")
    hashes = manifest(archived)
    for name in z.namelist():
        if name != "evidence.sha256":
            require(digest(z.read(name)) == hashes[name], name)
    for name in ["preregister.sha256", "draw.sha256", "hardware.sha256", "startup.sha256",
                 "samples.csv", "boots.log", "locks.log"]:
        require(digest((HERE / name).read_bytes()) == hashes[name], name)
    for name in ("preregister.sha256", "draw.sha256"):
        for file, expected in manifest((HERE / name).read_bytes()).items():
            require(digest((HERE / file).read_bytes()) == expected == hashes[file], file)

    # Paths in the original manifest refer to the directory used for the run.
    models = json.loads((HERE.parent / "build7/blind/freeze.json").read_bytes())["files"]
    artifacts = manifest((HERE / "linux/artifacts.sha256").read_bytes())
    require(digest((HERE / "linux/artifacts.sha256").read_bytes()) == hashes["kernels/work/SHA256SUMS"],
            "guest build manifest")
    for name in ("hardware.sha256", "startup.sha256"):
        for file, expected in manifest((HERE / name).read_bytes()).items():
            if file.startswith("sim/models/"):
                actual = models[Path(file).name]
            elif file.startswith("sim/"):
                continue  # Compiled simulator executables are omitted.
            elif file.startswith("kernels/work/"):
                actual = artifacts[file.removeprefix("kernels/work/")]
            elif file in z.namelist():
                actual = hashes[file]
            else:
                if file.startswith(("experiments/", "tools/")):
                    path = ROOT / file
                elif file.startswith("kernels/"):
                    path = HERE / "linux" / Path(file).name
                elif file == "infra/bench.sv":
                    path = HERE / "bench.sv"
                else:
                    path = HERE / file
                actual = digest(path.read_bytes())
            require(actual == expected, file)
    return hashes


def panel():
    saved = json.loads((HERE / "draw.json").read_bytes())
    reserved = int((HERE / "freeze/reservation.txt").read_text())
    require(saved["round"] == (reserved - 1692803367) // 3 + 31, "round reservation")
    for mirror in ("beacon.json", "mirror.json"):
        require(json.loads(json.dumps(draw(HERE / mirror))) == saved, mirror)
    excluded = (HERE / "freeze/excluded.txt").read_text().splitlines()
    with ZipFile(ARCHIVE) as prior:
        old = [p.split("/")[-2][:-4] for p in prior.namelist()
               if p.startswith(STOCK) and p.endswith("-121/pins.csv")]
    require(sorted(old) == sorted(excluded) and len(old) == 27, "earlier Linux sample")
    names = saved["selected"]
    require(set(names) == {p.name for p in (HERE / "first").iterdir() if p.is_dir()}, "first entries")
    print(f"Round {saved['round']}, 24 candidates, 27 prior drivers excluded. Both mirrors give the same draw.")
    return names


def assemble(entry):
    name = entry["name"]
    a, b = bytes.fromhex(entry["a"]), bytes.fromhex(entry["b"])
    address, reg = entry["addr"], entry["reg"]
    args = address, reg, a, b
    aux = {int(k, 16): bytes.fromhex(v) for k, v in entry["aux"].items()}
    require(a != b and entry["ma"] != entry["mb"], name + " distinct values")
    checker = watch.program(*args)
    expected = [2 * address, 2 * address + 1, reg, b[0], a[0], len(a), b.ljust(2, b"\0")[1], a.ljust(2, b"\0")[1]]
    require(len(checker) == 124 and [checker[i] & 255 for i in IMMEDIATES]
            == expected, name + " checker operands")
    clean, challenge = [target.program(*args, aux, flag) for flag in (True, False)]
    changes = [(x, y) for x, y in zip(clean, challenge, strict=True) if x != y]
    require(len(clean) <= 512 and len(changes) == 3 and all(x >> 12 == y >> 12 == 3 for x, y in changes),
            name + " target branches")
    for label, words in (("watch", checker), ("challenge", challenge), ("clean", clean)):
        code = "".join(f"{w:04x}\n" for w in words).encode()
        require((HERE / "first" / name / (label + ".hex")).read_bytes() == code, name + " " + label)
    return checker


def hand_ins(names, hashes):
    arrivals = {}
    for line in (HERE / "locks.log").read_text().splitlines():
        stamp, name, first, hand_in, h = line.split()
        require((first, hand_in) == ("first", "hand-in") and name not in arrivals, line)
        require(h == hashes[f"first/{name}/entry.json"] == hashes[f"entries/{name}.json"], name)
        arrivals[name] = datetime.fromisoformat(stamp)
    require(set(arrivals) == set(names), "profile count")
    entries, locks, images = {}, {}, []
    for name in names:
        folder = HERE / "first" / name
        seal = (folder / "sha256").read_bytes()
        require(digest(seal) == hashes[f"first/{name}/sha256"], name + " seal")
        for file, expected in manifest(seal).items():
            require(digest((HERE / file).read_bytes()) == expected == hashes[file], file)
        locks[name] = datetime.fromisoformat((folder / "locked.utc").read_text().strip())
        require(arrivals[name] <= locks[name], name + " hand-in order")
        entries[name] = json.loads((folder / "entry.json").read_bytes())
        require(entries[name]["name"] == name, name + " device type")
        images.append(assemble(entries[name]))
    columns = list(zip(*images, strict=True))
    require([i for i, col in enumerate(columns) if len(set(col)) > 1] == IMMEDIATES
            and all(len({w >> 8 for w in col}) == 1 for col in columns), "checker variation")
    print(f"36 images rebuilt. The 124-word checker varies only in the low bytes at {IMMEDIATES}.")
    return entries, locks


def boots(z, entries, locks, hashes):
    """Compare launch and exit times, firmware digests and console arguments for both batches."""
    for prefix, names in ((ISA, RETRIES), ("", entries)):
        log = z.read(ISA + "boots.log") if prefix else (HERE / "boots.log").read_bytes()
        times = {}
        for line in log.decode().splitlines():
            stamp, name, model, arm, status = line.split()
            times[name, model, arm, status] = datetime.fromisoformat(stamp)
        require(len(times) == len(log.splitlines()) == len(names) * 8, prefix + "boot log")
        for name, model, arm in product(names, MODELS, ARMS):
            case = f"cases/{name}/{model}-{arm}/"
            path = prefix + case
            run = json.loads(z.read(path + "run.json"))
            start = times[name, model, arm, "starting"]
            end = times[name, model, arm, run["outcome"]]
            require(locks[name] < start <= datetime.fromisoformat(run["begin"])
                    <= datetime.fromisoformat(run["end"]) <= end, path + "boot order")
            for dest, source in (("target", arm), ("watch", "watch")):
                require(hashes[path + dest + ".hex"] == hashes[f"first/{name}/{source}.hex"], path + dest)
            size = len((HERE / "first" / name / (arm + ".hex")).read_bytes().splitlines())
            require(z.read(path + "sim.log") == f"READY {size} 124\n".encode(), path + "loader")
            console = z.read(path + "linux-console.log").decode()
            driver = entries[name]["driver"]
            args = f"{driver} {entries[name]['addr']} 7 121" + (f" {name}" if driver != name else "")
            skip = "" if prefix else " initcall_blacklist=dme1737_init,sm_lm78_init,sensors_w83781d_init"
            require("Linux version 7.3.8 " in console and
                    f"Kernel command line: console=ttyAMA0 rdinit=/init panic=1{skip} -- {args}"
                    in console.splitlines(), path + "guest arguments")
            if prefix:
                retry = json.loads(z.read(case + "run.json"))
                require(run["outcome"] == "exception" and end < datetime.fromisoformat(retry["begin"])
                        and "dme1737_isa_detect" in console and "Kernel panic" in console
                        and not z.read(path + "exchanges.jsonl")
                        and z.read(path + "pins.csv").splitlines() == [b"ns,host,drive,pads,oe", b"0,03,06,03,20"],
                        path + "ISA failure")
    print("Every entry locked before its boots. 12 earlier ISA probe failures saw no transfers.")
