# SPDX-License-Identifier: Apache-2.0
"""Decode two live runs and the separate stock-driver replay, offline."""
import argparse
from collections import Counter
import csv
from hashlib import sha256
import json
from pathlib import Path
import sys
import tarfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(HERE.parent / "which-sensor")]
from corpus import ARCHIVE, STOCK, decode, require
import judge
import revised
import sysfs
import target

PACK = "3164a686d064053ef64c567dbf9ac0c14006b72159f3735265b9de8775c30f68"
TEMP = {"ds1621": "aa", "lm77": "00", "ad7414": "00", "adm1025": "26", "lm63": "00", "lm95241": "10"}
SKIP = {"ds1621": ["a2", "a1"], "lm77": ["03", "04", "05", "02", "00"]}
VOTES = ["no fault", "stock", "patched", "undecided"]


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def read(p):
    return json.loads(p.read_bytes())


def unpack(root):
    pack = HERE / "recordings.tar.xz"
    require(digest(pack) == PACK, "archive digest")
    with tarfile.open(pack, "r:xz") as tar:
        for m in tar:
            name = Path(m.name)
            require(m.isfile() and not name.is_absolute() and ".." not in name.parts, m.name)
            out = root / name
            out.parent.mkdir(parents=True, exist_ok=True)
            with out.open("xb") as f:
                f.write(tar.extractfile(m).read())


def inputs(root):
    # Compare the portable source to the copies used by the launchers.
    for file, original in [
        ("target.py", "trial/target.py"),
        ("bench.sv", "trial/bench.sv"),
        ("judge.py", "trial/judge.py"),
        ("revised.py", "history/judge.py"),
        ("sysfs.py", "trial/sysfs.py"),
    ]:
        require(digest(HERE / file) == digest(root / original), file)
    fault, clean = target.program(), target.program(clean=True)
    require([i for i, (a, b) in enumerate(zip(fault, clean, strict=True)) if a != b] == [68], "control")
    for name, words in [
        ("trial/fault", fault),
        ("trial/clean", clean),
        ("trial/watch", judge.program()),
        ("history/watch", revised.program()),
    ]:
        require((root / (name + ".hex")).read_text() == "".join(f"{w:04x}\n" for w in words), name)

    # Compare binary references to the previous matrix manifests. The actual
    # kernels, the local simulator executables and the gate kit are not needed.
    require(
        digest(ARCHIVE) == "43b5829163ee07284eea4e6055d918c7f51d757035ca763f080c3435a0821b18", "Linux archive"
    )
    with ZipFile(ARCHIVE) as z:
        pair = json.loads(z.read("linux-evidence/matrix/work/pair/comparison.json"))["builds"]
        control = json.loads(z.read("linux-evidence/matrix/work/control/results.json"))["builds"]
    refs = {"sim/models/" + n: h for n, h in pair["gates"].items()}
    for variant, build in [
        ("stock", pair["stock"]),
        ("pair", pair["control"]),
        ("control", control["control"]),
    ]:
        for n in ("kernel/Image", "guest.cpio.gz"):
            refs[f"kernels/{variant}/{n}"] = build[n]
    for group in ("trial", "history"):
        hashes = read(root / group / "freeze.json")["files"]
        require(all(hashes[k] == v for k, v in refs.items()), "binary references")
        for name, expected in hashes.items():
            if name in refs or name in ("sim/rtl.vvp", "sim/gates.vvp"):
                continue
            base = root if name.startswith(("trial/", "history/")) else ROOT
            require(digest(base / name) == expected, name)


def pins(folder, row, watch, sensor):
    """Recover bytes and verdict transitions without consuming the sample markers in the guest log."""
    require(digest(folder / "watch.hex") == digest(watch), "observer")
    require(digest(folder / "target.hex") == digest(sensor), "target")
    rows, wire, states = [], [], []
    with (folder / "pins.csv").open() as f:
        reader = csv.reader(f)
        require(next(reader) == ["ns", "host", "drive", "pads", "oe"], "pin header")
        for stamp, host, drive, pads, oe in reader:
            t = int(stamp)
            h, d, p, e = (int(x, 16) for x in (host, drive, pads, oe))
            require(h in range(4) and d == (3 ^ (h & 1)) and e in (48, 49), "extra pins")
            require(not d & e and p & ~48 == h & ~e, "open drain")
            rows.append((t, h, e & 1))
            if not wire or wire[-1][1] != p & 3:
                wire.append((t, p & 3))
            if not states or states[-1][1] != p >> 4:
                states.append((t, p >> 4))
    decoded = decode(rows)
    require(wire[1] == ((3 * row["h"] + row["offset"]) // 1000, 2), "start timing")
    log = [json.loads(s) for s in (folder / "exchanges.jsonl").read_bytes().splitlines()]
    failed = []
    for i, (call, req) in enumerate(zip(decoded.calls, log, strict=True)):
        reply = None if call.reply is None else call.reply.hex()
        require(req["seq"] == i + 1 and call.address == sysfs.ADDRESS[row["driver"]], "request")
        require((call.command.hex(), reply) == (req["tx"], req["rx"]), "wire bytes")
        if reply is None:
            require(req["phase"] == 8 and req["tx"] == TEMP[row["driver"]], "refused register")
            failed.append(i)
        else:
            require(len(call.reply) == req["n"], "reply length")
    vote = states[-1][1]
    require((folder / "vote.txt").read_text().split() == ["VOTE", str(vote)], "latched output")
    require(states[0] == (0, 0) and len(failed) == int(not row["clean"]), "fault count")
    latency = ""
    if failed:
        i = failed[0]
        half = row["h"] // 1000
        # Final rise before STOP is setup. The preceding one samples the NACK.
        nack = [t for t, _ in decoded.rises if t < log[i]["ns"]][-2]
        require(states[1][1] == 3 and 0 <= states[1][0] - nack < half, "fault signal")
        if vote != 3:
            # Address + ACK, then register + ACK.
            ack = [t for t, _ in decoded.rises if t > log[i]["ns"]][17]
            latency = states[-1][0] - ack
            require(0 <= latency < half, "decision outside next command ACK")
    return log, wire, states, failed, latency


def check_run(root, batch):
    first = batch == "study"
    base = root / batch
    source = root / ("trial" if first else "history")
    seal = read(base / "sealed.json")
    commitment = read(base / "commitment.json")
    require(seal["commitment"] == digest(base / "commitment.json"), "commitment")
    require(commitment["freeze"] == digest(source / "freeze.json"), "input hashes")
    require(commitment["key"] == digest(base / "key.json"), "assignment")
    key = read(base / "key.json")
    require(len(key) == len(seal["cases"]) == (48 if first else 16), "case count")
    require({r["id"] for r in key} == set(seal["cases"]), "case IDs")
    require(digest(base / "results.csv") == digest(HERE / (batch + ".csv")), "summary")
    with (base / "results.csv").open() as f:
        summary = {r["case"]: r for r in csv.DictReader(f)}
    require(set(summary) == set(seal["cases"]), "summary IDs")
    raw, timings, counts = {}, {}, Counter()
    histories = set()
    total = 0
    for r in key:
        cid, d, build, model, err, clean = (
            r[k] for k in ("id", "driver", "build", "model", "errno", "clean")
        )
        case = base / "cases" / cid
        for name, h in seal["cases"][cid].items():
            require(digest(case / name) == h, cid + "/" + name)
        require(timings.setdefault(d, (r["h"], r["offset"])) == (r["h"], r["offset"]), "timing hint")
        patched = build != "stock"
        require(not patched or build == ("pair" if d in SKIP else "control"), "kernel")
        s8 = sysfs.check((case / "guest/linux-console.log").read_text(), d, patched, err, clean)
        sensor = root / "trial" / ("clean.hex" if clean else "fault.hex")
        log, wire, states, failed, latency = pins(case / "pins", r, source / "watch.hex", sensor)
        expected = [0] if clean else [0, 3] + ([2 if patched else 1] if d in SKIP else [])
        require([v for _, v in states] == expected, cid + " vote")
        i = failed[0] if failed else None
        result = dict(
            driver=d,
            model=model,
            kernel=build,
            s8=s8,
            vote=VOTES[states[-1][1]],
            transfers=len(log),
            wire_transitions=len(wire) - 1,
            ns_after_command_ACK=latency,
            nack_register="" if clean else log[i]["tx"],
            successor="" if clean else log[i + 1]["tx"],
            successor_sample="" if clean else log[i + 1]["phase"],
        )
        if first:
            result.update(clean=int(clean), adapter_errno=err)
        else:
            result["context"] = next(
                (
                    q["tx"][:2]
                    for q in reversed(log[:i])
                    if sysfs.ADDRESS[d] == 72 and q["tx"][:2] not in ("aa", "00")
                ),
                "",
            )
        require(summary[cid] == dict(case=cid, **{k: str(v) for k, v in result.items()}), cid + " summary")
        raw[d, model, err, clean, patched] = (log, wire, i, digest(case / "pins/pins.csv"))
        histories.add(tuple(wire))
        total += len(log)
        counts[result["vote"]] += 1

    require(len(raw) == len(key), "duplicate combination")
    for d in TEMP:
        for patched in (False, True):
            baseline = raw[d, "rtl", 121, False, patched]
            if first or d in SKIP:
                require(raw[d, "gates", 121, False, patched] == baseline, d + " RTL vs gates")
            if first:
                require(raw[d, "rtl", 6, False, patched] == baseline, d + " errno")
        if first:
            require(raw[d, "rtl", 121, True, False] == raw[d, "rtl", 121, True, True], d + " clean")
        stock = raw[d, "rtl", 121, False, False]
        fixed = raw[d, "rtl", 121, False, True]
        if d not in SKIP:
            require(stock == fixed, d + " identical traces")
            continue
        x, w, i, _ = stock
        y, z, j, _ = fixed
        cut = x[i]["ns"]
        require(i == j and x[: i + 1] == y[: i + 1], d + " paired prefix")
        require([p for p in w if p[0] <= cut] == [p for p in z if p[0] <= cut], d + " edges")
        require([q["tx"] for q in x[i + 1 :] if q["phase"] == 8] == SKIP[d], d + " omissions")
        require(y[j + 1]["phase"] == 9 and y[j + 1]["tx"] == ("ac" if d == "ds1621" else "00"), d)
        end = x[i + len(SKIP[d])]["ns"]
        require(
            [(t - end, b) for t, b in w if t > end] == [(t - cut, b) for t, b in z if t > cut], d + " suffix"
        )
    print(
        f"{batch}: {len(key)} boots, {total} exchanges, {len(histories)} distinct SDA/SCL traces. {dict(counts)}"
    )


def stock_replay(root):
    """Reconstruct the two input wires from the older, unmodified archive."""
    with ZipFile(ARCHIVE) as z:
        sources = {
            n.split("/")[-2][:-4]: n
            for n in z.namelist()
            if n.startswith(STOCK) and n.endswith("-121/pins.csv")
        }
        require(len(sources) == 27, "stock archive")
        for version, image in (("original", "trial/watch.hex"), ("guarded", "history/watch.hex")):
            folder = root / "extra" / version
            results = read(folder / "results.json")
            require(digest(root / image) == results["image_sha256"], version)
            require(digest(root / "extra/replay.sv") == results["rtl_bench_sha256"], "replay bench")
            require({c["driver"] for c in results["cases"]} == set(sources), "replay coverage")
            false_calls = []
            for info in results["cases"]:
                d = info["driver"]
                case = folder / d
                raw = z.read(sources[d])
                require(sha256(raw).hexdigest() == info["pins_sha256"], d)
                wire = []
                for row in csv.DictReader(raw.decode().splitlines()):
                    level = int(row["pads"], 16) & 3
                    if not wire or wire[-1][1] != level:
                        wire.append((int(row["ns"]), level))
                # The replay retains a final idle timestamp after dropping the marker wires.
                if wire[-1][0] != int(row["ns"]):
                    wire.append((int(row["ns"]), level))
                require(wire[0] == (0, 3) and wire[-1][1] == 3, d)
                require((case / "wire.txt").read_text() == "".join(f"{t} {b}\n" for t, b in wire[1:]), d)
                require(digest(case / "wire.txt") == info["wire_sha256"], d)
                require(digest(case / "watch.hex") == results["image_sha256"], d)
                with (case / "votes.csv").open() as f:
                    votes = [[int(r["ns"]), r["vote"]] for r in csv.DictReader(f)]
                require(votes == info["transitions"] and votes[-1][1] == info["final"], d)
                if votes[-1][1] == "10":
                    false_calls.append(d)
                seq = ["00", "11"] + (["01"] if d in SKIP else ["10"] if d in false_calls else [])
                require([v for _, v in votes] == seq, d + " replay verdict")
            expected = ["lm73", "lm75", "lm92", "tmp103", "tmp108"] if version == "original" else []
            require(sorted(false_calls) == expected, version)
            print(
                f"27 stock replays, {version}: 2 stock, {len(false_calls)} false patched calls, "
                f"{25 - len(false_calls)} undecided."
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rtl", action="store_true", help="also replay ten request streams through Icarus")
    parser.add_argument("--jobs", type=int, default=2, help="parallel RTL simulations")
    args = parser.parse_args()
    if not __debug__:
        sys.exit("Run without -O or PYTHONOPTIMIZE so the guest checks stay enabled.")
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        unpack(root)
        inputs(root)
        check_run(root, "study")
        check_run(root, "followup")
        stock_replay(root)
        if args.rtl:
            from replay import replay

            replay(root, args.jobs)


if __name__ == "__main__":
    main()
