"""Check the saved boots in memory or audit new, unarchived runs."""

import argparse
import csv
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import re
import sys
import zipfile

if sys.version_info < (3, 9) or not __debug__:
    sys.exit("Use Python 3.9 or later without -O.")

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from chip.audit import verify as check_pins
from chip import firmware
from experiments.build7.blind import run as base

PACK = "3ed89444aff02ed0bc83d7c798b087ccbf1dbfb9ae1a616cb3e75331247093df"
ORIGINAL = "4c90983aa78444b8b2c5b7a6cbb7aeee7b4fb1ddbf69a1f1b54d28b3eb1432e9"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def manifest(path):
    return {name: h for h, name in (s.split(None, 1) for s in path.read_text().splitlines())}


def inputs(pack):
    """Check original files and cross-reference hashes for the omitted guest images."""
    assert digest(pack / "SHA256SUMS") == ORIGINAL
    original = manifest(pack / "SHA256SUMS")
    for entry in pack.root.infolist():
        name = entry.filename
        data = pack.root.read(entry)
        if name == "SHA256SUMS" or name.endswith("/meta.json"):
            continue  # Metadata uses relative host paths. PACK covers packaged bytes.
        if re.match(r"boot/(gates|rtl)-[^/]+/chip/sim.log$", name):
            continue  # Shortened path in the Icarus finish message.
        if re.match(r"boot/(gates|rtl)-[^/]+/chip/result.json$", name):
            # Restore the recorded log digest to check all other fields.
            log = name.replace("result.json", "sim.log")
            data = data.replace(digest(pack / log).encode(), original[log].encode())
        assert sha256(data).hexdigest() == original[name], name
    for name in (
        "PLAN.md",
        "results.csv",
        "chip/firmware.py",
        "chip/bench.sv",
        "chip/audit.py",
        "linux/guest.c",
        "linux/link.h",
        "linux/link_gpio.c",
        "linux/pace.py",
        "linux/init",
        "linux/comparison.diff",
        "linux/kernel.requested",
        "linux/Kbuild",
    ):
        assert digest(HERE / name) == original[name], name

    # Cross-check two build-time manifests. These are records of the builds,
    # not freshly computed digests of the absent binary files.
    check = manifest(pack / "out/check.log")
    for driver, source in (("stock", "dht11.c"), ("comparison", "compare.c")):
        files = manifest(pack / f"out/{driver}.sha256")
        path = f"/tmp/board-{driver}/dht11.c"
        assert files[path] == check[path] == original["linux/" + source]
        for module in ("link_gpio.ko", "dht11.ko"):
            assert files[module] == check[f"/tmp/guest-{driver}/{module}"]
        assert files["init"] == original["linux/init"]
        assert files["/out/Image"] == original["out/Image"]
        assert files[f"/out/{driver}.gz"] == original[f"out/{driver}.gz"]
    stock, comparison = [manifest(pack / f"out/{name}.sha256") for name in ("stock", "comparison")]
    for name in ("guest", "link_gpio.ko", "init"):
        assert stock[name] == comparison[name]
    assert stock["dht11.ko"] != comparison["dht11.ko"]
    assert check["drivers/iio/humidity/dht11.c"] == original["linux/dht11.c"]
    return original


def check_model(config, engine, original):
    """Match the recorded build to this checkout and the Build 7 release hashes."""
    compiled = config["compiled"]
    sources = compiled["inputs"]
    for name in base.RAM + (base.CELLS + (base.NET,) if engine == "gates" else base.RTL):
        assert sources[name] == base.FREEZE["files"][name]
        if name in base.RTL:
            assert sources[name] == digest(ROOT / "src" / name)
    assert sources["loader_tasks.vh"] == digest(base.LOADER)
    assert sources["qualification-inputs.sha256"] == digest(
        ROOT / "experiments/build7/qualification-inputs.sha256"
    )
    assert sources["bench.sv"] == original["chip/bench.sv"]
    scripts = config["source_sha256"]
    assert Path(firmware.op.__file__).resolve() == (ROOT / "tools/protocol_program.py").resolve()
    for name in ("protocol_program.py", "hardware_profile.py"):
        assert scripts[name] == digest(ROOT / "tools" / name)
    for name in ("firmware.py", "livechip.py"):
        assert scripts[name] == original["chip/" + name]
    if engine == "verilator":
        assert sources["compile.sh"] == original["fast/compile.sh"]
        assert scripts["fast/livechip.py"] == original["fast/livechip.py"]
        assert compiled["verilator"] == original["fast/obj_dir/fast_sim"]
    else:
        assert compiled["vvp"] == original[f"chip/build/{engine}.vvp"]


def check_firmware(chip, first, second):
    program = firmware.target(bytes.fromhex(first), bytes.fromhex(second))
    for name, words in [("target", program), ("observer", firmware.observer())]:
        assert "".join(f"{w:04x}\n" for w in words) == (chip / (name + ".hex")).read_text()


cases = {
    "primary": (["EIO", "0"], [1, 1], ["320018054f"]),
    "other": (["EIO", "0"], [1, 1], ["320018024c"]),
    "checksum": (["EIO", "25000"], [1, 2], ["320018054b", "320019004b"]),
    "comparison": (["EIO", "25000"], [1, 2], ["320018054f", "320019004b"]),
    "valid": (["24000", "24000"], [1, 1], ["320018004a"]),
    "expiry": (["EIO", "0", "25000"], [1, 1, 2], ["320018054f", "320019004b"]),
    "primed": (["24000", "EIO", "24000"], [1, 2, 2], ["320018004a", "320018054f"]),
    "cached17": (["17000", "EIO", "17000"], [1, 2, 2], ["3200110043", "320018054f"]),
    "cached31": (["31000", "EIO", "31000"], [1, 2, 2], ["32001f0051", "320018054f"]),
}


def lines(path):
    return [json.loads(s) for s in path.read_text().splitlines()]


def unpack(highs):
    assert len(highs) == 40
    return int("".join("1" if x > 49000 else "0" for x in highs), 2).to_bytes(5, "big")


def outcome(b):
    if sum(b[:4]) % 256 != b[4]:
        return "invalid checksum"
    assert b[0] >= 4
    if b[1] or b[3]:
        return "Don't know how to decode data: " + " ".join(map(str, b[:4]))
    return str(1000 * b[2])


def check(folder, original=None):
    meta = json.loads((folder / "meta.json").read_text())
    data = json.loads((folder / "result.json").read_text())
    case = meta["case"]
    target, starts, wanted = cases[case]
    actual = data["reads"]
    assert meta["driver"] == ("comparison" if case == "comparison" else "stock")
    schedule = "expiry" if case == "expiry" else "pair"
    if case in ("primed", "cached17", "cached31"):
        schedule = "primed"
    assert meta["schedule"] == schedule
    assert meta["second"] == ("320018054f" if schedule == "primed" else "320019004b")
    if original is not None:
        assert (
            meta["image"] == original["out/Image"]
            and meta["initrd"] == original["out/" + meta["driver"] + ".gz"]
        )
    assert "/input/" + meta["driver"] + ".gz" in meta["qemu"]
    assert "shift=0,align=off,sleep=off" in meta["qemu"] and "/study/pace.py" in meta["qemu"]
    chip = folder / "chip"
    audit = check_pins(chip)
    config = json.loads((chip / "config.json").read_text())
    assert config["first"] == meta["first"] == wanted[0] and config["second"] == meta["second"]
    engine = "verilator" if "verilator" in config["compiled"] else meta["model"]
    assert config["model"] == meta["model"] == ("gates" if engine == "gates" else "rtl")
    assert folder.name == ("full-rtl" if engine == "verilator" else engine) + "-" + case
    if original is not None:
        check_model(config, engine, original)
    check_firmware(chip, meta["first"], meta["second"])
    assert audit["starts"] == data["starts"] == data["watcher_starts"] == len(wanted)
    cmds = lines(chip / "commands.jsonl")
    requests = [c for c in cmds if c["kind"] == "request"]
    assert [r["frame"] for r in requests] == wanted
    with (chip / "pins.csv").open() as f:
        pins = list(csv.DictReader(f))

    def rises(k):
        return [int(q["ns"]) for p, q in zip(pins, pins[1:]) if p[k] == "0" and q[k] == "1"]

    assert len(rises("host_low")) == len(wanted)
    assert rises("qualified") == [t + 100110 for t in rises("host_low")]
    assert rises("repeat_low") == rises("qualified")[1:]
    assert len(rises("armed")) == len(wanted)
    assert all(r["bus"] == "1" for r in pins if r["event"] in ("ready", "end", "close"))
    link = lines(folder / "link.jsonl")
    assert link[-1] == dict(event="done", starts=len(wanted), chip_ns=audit["duration_ns"])
    model_commands = iter(cmds)
    count = 0
    next_step = 0
    gap_total = 0
    prior = 0
    tchip = 0
    cursor = None
    transit = []
    for index, evt in enumerate(link):
        kind = evt["event"]
        if kind == "start":
            start = evt
            assert start["start"] == cursor or count == 0
            assert start["seq"] == count + 1 and start["prev_end"] == prior
            assert start["chip_ns"] == tchip and start["low"] >= 18000000
            assert start["start"] >= actual[next_step]["begin"]
            request = next(model_commands)
            assert request["kind"] == "request" and request["requested_ns"] == start["low"]
            count += 1
        elif kind == "response":
            tchip = request["end_ns"]
            assert evt["chip_ns"] == tchip and evt["seq"] == count
            assert evt["edges_ns"] == request["edges_ns"] and evt["tail"] == request["tail_ns"]
            assert (
                actual[next_step]["start"] == start["start"]
                and actual[next_step]["low"] == start["low"]
            )
            t0 = actual[next_step]["zero"]
            assert start["start"] + start["low"] <= t0 < actual[next_step]["end"]
            transit.append(t0 - start["start"] - start["low"])
            cursor = t0 + evt["edges_ns"][-1] + evt["tail"]
            prior = cursor - evt["tail"]
        elif kind == "read":
            r = actual[next_step]
            assert evt == dict(event="read", **r)
            assert (
                r["step"] == next_step + 1
                and starts[next_step] == count == r["starts"] == r["releases"]
            )
            assert (r["driven"], r["count"], r["calls"], r["res"]) == (0, 84, 83, 16)
            assert r["last"] == prior and r["end"] > r["begin"] and r["at"] >= r["end"]
            assert ("EIO" if r["err"] == 5 else str(r["value"])) == target[next_step]
            assert r["err"] in (0, 5) and ("value" in r) == (r["err"] == 0)
            if next_step and count == starts[next_step - 1]:
                # Entire explicit call lies in a continuous, armed idle segment.
                idle = link[index + 1]
                assert (
                    idle["event"] == "idle"
                    and idle["start"] == cursor
                    and idle["stop"] == r["at"]
                    and not idle["elided_ns"]
                )
                assert cursor <= r["begin"] < r["end"] < r["at"] and r["end"] - cursor < 10000000
            next_step += 1
        elif kind == "idle":
            c = next(model_commands)
            tchip = c["end_ns"]
            assert evt["start"] == cursor and evt["chip_ns"] == tchip
            assert (
                c["kind"] == "idle" and c["armed_begin"] == c["armed_end"] == 1 and not c["markers"]
            )
            assert evt["elapsed_ns"] == evt["stop"] - cursor == c["requested_ns"] + evt["elided_ns"]
            if evt["elided_ns"]:
                assert engine != "verilator" and evt["elided_ns"] == 2100000000
                assert meta["schedule"] in ("primed", "expiry")
            gap_total += evt["elided_ns"]
            cursor = evt["stop"]
        else:
            assert kind == "done"
    assert next(model_commands, None) is None and len(actual) == next_step == len(target)
    assert cursor == actual[-1]["at"]
    assert gap_total == (2100000000 if engine != "verilator" and schedule != "pair" else 0)
    log = (folder / "linux.log").read_text()
    assert "Linux version 7.3.8 " in log and "LIVE_EXIT 0\nreboot: Power down" in log
    assert not re.search("Kernel panic|BUG:|WARNING: CPU|Oops:", log)
    assert log.count("CHECK 0 0\n") == len(actual)
    assert log.count("83 edges detected:") == len(wanted)
    assert log.count("current timeresolution: 16ns") == len(wanted)
    assert (folder / "qemu.log").read_text().count("QEMU paused for ") == len(wanted)
    intervals = re.findall(r"dht11 dht11: (\d+): (\d+) ns (high|low)", log)
    assert len(intervals) == 82 * len(wanted)
    worst = 0
    errs = []
    for j, frame in enumerate(wanted):
        chunk = intervals[j * 82 : j * 82 + 82]
        edges = requests[j]["edges_ns"]
        for k, (num, width, level) in enumerate(chunk, 1):
            assert int(num) == k and level == ("high" if k % 2 == 0 else "low")
            diff = abs(int(width) - (edges[k] - edges[k - 1]))
            worst = max(worst, diff)
            assert diff < 2000
        high = [int(w) for _, w, level in chunk if level == "high"]
        b = unpack(high[1:])
        assert b.hex() == frame
        o = outcome(b)
        if o.isdigit():
            assert o == target[starts.index(j + 1)]
        else:
            assert target[starts.index(j + 1)] == "EIO"
            errs.extend([o, "lost synchronisation at edge 2", outcome(unpack(high[:-1]))])
    assert [
        line[len("dht11 dht11: ") :]
        for line in log.splitlines()
        if line.startswith(("dht11 dht11: Don", "dht11 dht11: lost", "dht11 dht11: invalid"))
    ] == errs
    captures = re.findall(r"^RETURN READ (.+)$", log, re.M)
    states = re.findall(r"^STATE (.+)$", log, re.M)
    assert len(states) == len(actual)
    readings = re.findall(r"^PIN (\d+) (\d+) (\d+) (\d+)$", log, re.M)
    assert len(readings) == 84 * len(actual) and len(captures) == len(actual)
    for i, r in enumerate(actual):
        keys = "step begin end err value starts releases driven count calls start low zero last at res".split()
        assert captures[i] == " ".join(str(r.get(key, "NA")) for key in keys)
        assert states[i] == " ".join(str(r[key]) for key in keys[5:])
        edges = requests[r["starts"] - 1]["edges_ns"]
        for j, sample in enumerate(readings[84 * i : 84 * i + 84]):
            idx, t, sampled, level = map(int, sample)
            assert (j, edges[j]) == (idx, t)
            if j == 83:
                assert sampled == 0
            else:
                assert t <= sampled < edges[j + 1] and level == j % 2
    retry = 2 if meta["schedule"] == "primed" else 1
    gap = actual[retry]["begin"] - actual[retry - 1]["end"]
    assert 0 < gap < 10000000
    if len(actual) == 3:
        a = 1 if retry == 2 else 2
        assert actual[a]["begin"] - actual[a - 1]["end"] >= 2100000000
    return dict(
        id=folder.name,
        case=case,
        engine=engine,
        driver=meta["driver"],
        reads_mC=" ".join(target),
        frames=" ".join(wanted),
        starts_after_reads=" ".join(map(str, starts)),
        retry_gap_ns=gap,
        retry_host_pulses=starts[retry] - starts[retry - 1],
        marker_times_ns=" ".join(map(str, rises("qualified"))),
        repeat_times_ns=" ".join(map(str, rises("repeat_low"))),
        idle_elision_ns=gap_total,
        max_interval_difference_ns=worst,
        bridge_overhead_ns=" ".join(map(str, transit)),
        observer_sha256=digest(chip / "observer.hex"),
        target_sha256=digest(chip / "target.hex"),
        pins_sha256=digest(chip / "pins.csv"),
    )


def saved():
    path = HERE / "recordings.zip"
    assert digest(path) == PACK, "recordings.zip"
    with zipfile.ZipFile(path) as z:
        pack = zipfile.Path(z)
        original = inputs(pack)
        print("PASS  Archive, original input hashes and recorded guest identities")
        boots = pack / "boot"
        ids = {"rtl-" + k for k in cases} | {"full-rtl-" + k for k in cases} | {"gates-primary"}
        assert {p.name for p in boots.iterdir() if p.is_dir()} == ids
        records = [check(boots / name, original) for name in sorted(ids)]
        assert len({r["observer_sha256"] for r in records}) == 1
        assert (
            len(
                {
                    r["target_sha256"]
                    for r in records
                    if r["case"] in ("primary", "comparison", "expiry")
                }
            )
            == 1
        )
        primary = [
            lines(boots / name / "chip/commands.jsonl")[0]["edges_ns"]
            for name in ("rtl-primary", "full-rtl-primary", "gates-primary")
        ]
        assert len(primary[0]) == 84 and primary[0] == primary[1] == primary[2]
    table = StringIO()
    w = csv.DictWriter(table, fieldnames=list(records[0]), lineterminator="\n")
    w.writeheader()
    w.writerows(records)
    assert table.getvalue() == (HERE / "results.csv").read_text()
    reads = sum(len(r["reads_mC"].split()) for r in records)
    transactions = sum(len(r["frames"].split()) for r in records)
    worst = max(r["max_interval_difference_ns"] for r in records)
    print(
        f"PASS  {len(records)} boots, {reads} reads, {transactions} wire transactions and results.csv"
    )
    print("PASS  Reassembled both programs and checked all recorded pin changes")
    print("PASS  All 84 fresh-driver response edges match on both RTL models and gates")
    print(f"Maximum difference between simulated and Linux pulse intervals: {worst} ns")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "boots", nargs="*", type=Path, help="new boot directories instead of recordings.zip"
    )
    args = parser.parse_args()
    if not args.boots:
        saved()
    for boot in args.boots:
        record = check(boot)
        print("PASS", record["id"], record["reads_mC"], "starts", record["starts_after_reads"])
