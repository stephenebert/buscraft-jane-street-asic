"""Check the archived Buscraft and Linux DHT11 recordings without a simulator.

Only the host directory in three Docker mounts per meta.json was replaced
with ${ROOT}. original.sha256 preserves the complete study manifest, including
hashes of those original metadata files and the binaries omitted here.
SHA256SUMS covers the files as distributed in recordings.zip.
"""

from collections import Counter
from hashlib import sha256
from pathlib import Path
import csv
import io
import json
import re
import zipfile

ROOT = Path(__file__).resolve().parent
GROUPS = ("run", "run/control", "edge", "trace", "pulse48980", "pulse49020")
MANIFEST_SHA256 = "7bdd353da36647d9d76e594ee69d73ca1ea1b6eb8b6c4f795a6ac41b78cbfad3"


def manifest(data):
    return {line[66:]: line[:64] for line in data.decode("ascii").splitlines()}


def verify_files(archive):
    data = archive.read("SHA256SUMS")
    assert sha256(data).hexdigest() == MANIFEST_SHA256, "archive manifest changed"
    expected = manifest(data)
    assert len(set(archive.namelist())) == len(archive.namelist())
    assert set(archive.namelist()) == set(expected) | {"SHA256SUMS"}
    original = manifest(archive.read("original.sha256"))
    for name, checksum in expected.items():
        assert sha256(archive.read(name)).hexdigest() == checksum, name
        if name != "original.sha256" and not name.endswith("/meta.json"):
            assert original[name] == checksum, name
    # Link the plans and input hashes saved before each batch to the final study.
    plans = set()
    for batch in ("before", "extra", "boundary"):
        for path, checksum in manifest(archive.read(f"checks/{batch}.sha")).items():
            assert original[path] == checksum, path
            if path.endswith("/cases.json"):
                plans.add(path)
    assert plans == {f"{group}/cases.json" for group in GROUPS}
    return original


def check_firmware(folder, frames, pulse):
    """Build the expected 16-bit sensor instructions independently of the assembler."""
    words = [0x1000, 0xB000]  # OUT 0, release the data line

    def hold(sink, ticks):
        # DIR and WAIT consume one clock each.
        words.extend((0xB000 | sink, 0x2000 | (ticks - 2)))

    for number, frame in enumerate(frames):
        # On further requests, repeat the last reply.
        label = len(words)
        if len(frames) == 3:
            words.append(0x6008)  # COUNT 8
        words.extend([0x8004, 0x8000, 0x8004, 0x25D8])  # high, low, release, delay
        hold(1, 4000)
        hold(0, pulse // 20 if number == 0 else 4000)
        for idx, byte in enumerate(bytes.fromhex(frame)):
            if len(frames) == 3 and idx == 1:
                # Compress the zero humidity fraction. LOOP consumes one clock.
                assert byte == 0
                loop = len(words)
                hold(1, 2500)
                hold(0, 1299)
                words.append(0x7000 | loop)
            else:
                for bit in range(7, -1, -1):
                    hold(1, 2500)
                    hold(0, 3500 if byte & (1 << bit) else 1300)
        hold(1, 2500)
        words.append(0xB000)
    words.append(0x3000 | label)
    assert (folder / "target.hex").read_text().splitlines() == [
        f"{word:04x}" for word in words
    ], "sensor firmware"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check_pins(folder, pulse):
    """Predict all settled pins, including request markers from the observer."""
    config = json.loads((folder / "config.json").read_text())
    result = json.loads((folder / "result.json").read_text())
    require(config["routes"] == ["0008", "ba90"] and config["clock_hz"] == 50000000, config)
    size = 438 if "third" in config else 345
    require(config["words"] == [size, 31], "firmware length")
    for name in (
        "config.json",
        "sim.log",
        "observer.hex",
        "target.hex",
        "commands.jsonl",
        "pins.csv",
    ):
        require(sha256((folder / name).read_bytes()).hexdigest() == result["sha256"][name], name)
    require(
        result["sha256"]["observer.hex"]
        == "a1063fef6470f7d046743ce892fde893854bce0d73f9f742712f2a6c9a7ef279",
        "observer image",
    )
    log = (folder / "sim.log").read_text().splitlines()
    for message in (
        "ROUTE readback engine0=0008 engine1=ba90",
        f"READBACK engine=0 words={size}",
        "READBACK engine=1 words=31",
        "READY",
        "COMPLETE running=0,1",
    ):
        require(log.count(message) == 1, message)
    commands = [json.loads(line) for line in (folder / "commands.jsonl").read_text().splitlines()]
    with (folder / "pins.csv").open() as f:
        records = csv.reader(f)
        require(
            next(records)
            == "ns,seq,event,host_low,oe0,bus,qualified,armed,repeat_low,pads,oe,po,uo".split(","),
            "header",
        )
        seq = now = starts = 0

        def expect(time, event, host=0, sink=0, flags=4):
            bus = 1 - host - sink
            row = [
                time,
                seq,
                event,
                host,
                sink,
                bus,
                (flags >> 1) & 1,
                (flags >> 2) & 1,
                (flags >> 3) & 1,
                240 + flags + bus,
                14 + sink,
                flags,
                33,
            ]
            observed = next(records, None)
            require(
                observed == list(map(str, row)),
                f"line {records.line_num}, expected {row}, got {observed}",
            )

        expect(0, "ready")
        for seq, rec in enumerate(commands, 1):
            dt = 20 * ((rec["requested_ns"] + 10) // 20)
            require(
                rec["seq"] == seq
                and rec["begin_ns"] == now
                and rec["rounded_ns"] == dt
                and dt >= 0,
                seq,
            )
            require(rec["armed_begin"] == rec["armed_end"] == 1, "armed endpoints")
            expect(now, "begin")
            if rec["kind"] == "idle":
                require(not rec["markers"] and rec["tail_ns"] == 0, "idle commands")
                now += dt
            else:
                require(rec["kind"] == "request" and dt >= 101000, "host command")
                repeat = int(starts > 0)
                data = config[("first", "second", "third")[starts]]
                require(len(bytes.fromhex(data)) == 5 and rec["frame"] == data, "frame")
                release = now + dt
                expect(now, "edge", host=1)
                expect(now + 70, "edge", host=1, flags=0)
                expect(now + 100110, "edge", host=1, flags=2 + 8 * repeat)
                expect(release, "edge", flags=2 + 8 * repeat)
                expect(release + 70, "edge", flags=0)

                # Predict the wire from the five-byte input, independently of
                # code generation, returned edges and runtime verification.
                edges = [30010, 110010, 110010 + (pulse if starts == 0 else 80000)]
                for bit in format(int(data, 16), "040b"):
                    t = edges[-1]
                    edges.extend((t + 50000, t + (120000 if bit == "1" else 76000)))
                edges.append(edges[-1] + 50000)
                for index, t in enumerate(edges):
                    expect(release + t, "edge", sink=1 - index % 2, flags=0)
                final = release + edges[-1]
                rearm = final + 100 + 20 * repeat
                expect(rearm, "edge")
                markers = [
                    (m["ns"], m["armed"], m["qualified"], m["repeat_low"]) for m in rec["markers"]
                ]
                require(
                    markers
                    == [
                        (now + 70, 0, 0, 0),
                        (now + 100110, 0, 1, repeat),
                        (release + 70, 0, 0, 0),
                        (rearm, 1, 0, 0),
                    ],
                    "markers",
                )
                require(
                    rec["release_ns"] == release
                    and rec["edges_ns"] == edges
                    and rec["last_edge_ns"] == final
                    and rec["tail_ns"] == 190,
                    "edges and tail",
                )
                starts += 1
                now = final + 190
            expect(now, "end")
            require(rec["end_ns"] == now and rec["starts"] == starts, "command totals")
            require(log.count(f"RESULT {seq} {now}") == 1, "simulator result")
        expect(now, "close")
        require(next(records, None) is None, "late change")
    require(
        result["commands"] == len(commands)
        and result["starts"] == starts
        and result["duration_ns"] == now
        and result["model"] == config["model"]
        and result["running_end"] == [0, 1]
        and result["armed_end"],
        "summary",
    )
    return commands


def check_link(link, commands, reads, starts):
    """Match guest requests, replies and all idle periods to RTL commands."""
    assert all(event.get("elided_ns", 0) == 0 for event in link)
    assert [event for event in link if event["event"] == "read"] == [
        dict(event="read", **read) for read in reads
    ]
    pending = [event for event in link if event["event"] in ("idle", "start")]
    completed = [event for event in link if event["event"] in ("idle", "response")]
    assert len(pending) == len(completed) == len(commands)
    for begin, end, cmd in zip(pending, completed, commands):
        assert end["chip_ns"] == cmd["end_ns"]
        if cmd["kind"] == "idle":
            assert begin == end and begin["event"] == "idle"
            assert begin["stop"] - begin["start"] == begin["elapsed_ns"] == cmd["requested_ns"]
        else:
            assert begin["event"] == "start" and end["event"] == "response"
            assert begin["seq"] == end["seq"] == cmd["starts"]
            assert begin["chip_ns"] == cmd["begin_ns"] and begin["low"] == cmd["requested_ns"]
            assert end["edges_ns"] == cmd["edges_ns"] and end["tail"] == cmd["tail_ns"]
    assert link[-1] == dict(event="done", starts=starts, chip_ns=commands[-1]["end_ns"])
    requests = [event for event in link if event["event"] == "start"]
    assert len(requests) == starts
    for read in reads:
        request = requests[read["starts"] - 1]
        assert (request["low"], request["start"]) == (read["low"], read["start"])


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def load(p):
    return json.loads(p.read_bytes())


def dump(xs):
    return " ".join(map(str, xs))


def decode(widths):
    assert len(widths) == 40
    bits = "".join(str(int(ns > 49000)) for ns in widths)
    return int(bits, 2).to_bytes(5, "big")


def prediction(widths, omit, driver):
    """Infer the accepted offset from guest intervals, independently of the plan.

    Linux tries the last offset that leaves room for 40 bits, then backs
    up one edge at a time. The driver only prints failed attempts.
    """
    log = []
    for start in range(len(widths) - 80, -1, -1):
        if (start + 1 + omit) % 2 != 1:
            log.append("lost synchronisation at edge " + str(start + 1))
            continue
        values = decode(widths[start + 1 : start + 81 : 2])
        h, f, t, g, c = values
        if sum(values[:4]) % 256 != c:
            log.append("invalid checksum")
            continue
        if h < 4:
            return (
                log,
                start,
                (((t & 127) * 256 + g) * (-100 if t & 128 else 100), (h * 256 + f) * 100),
            )
        if f or g:
            log.append("Don't know how to decode data: " + dump(values[:4]))
            continue
        if h > 100 and driver in ("guarded", "trace"):
            continue
        return log, start, (t * 1000, h * 1000)
    return log, None, None


def wire(d, pulse=80000):
    """Decode frames from bus transitions alone, without the observer markers."""
    with (d / "chip/pins.csv").open() as f:
        p = list(csv.DictReader(f))
    trans = [
        (int(b["ns"]), int(b["host_low"]), int(b["bus"]))
        for a, b in zip(p, p[1:])
        if a["bus"] != b["bus"]
    ]
    assert len(trans) % 86 == 0
    for i in range(0, len(trans), 86):
        driven, release, *reply = trans[i : i + 86]
        assert driven[1:] == (1, 0) and release[1:] == (0, 1)
        assert 18000000 <= release[0] - driven[0] <= 30000000
        assert [r[1:] for r in reply] == [(0, 0), (0, 1)] * 42
        edges = [a[0] - release[0] for a in reply]
        widths = [b - a for a, b in zip(edges, edges[1:])]
        assert len(edges) == 84 and edges[0] == 30010
        assert widths[:2] == [80000, pulse if i == 0 else 80000] and widths[2::2] == [50000] * 41
        assert set(widths[3::2]) <= {26000, 70000}
        yield edges, widths, decode(widths[3::2]).hex()


def check(d, group, name, c, original):
    f = d / "boot" / ("full-rtl-" + name)
    meta = load(f / "meta.json")
    result = load(f / "result.json")
    config = load(f / "chip/config.json")
    linux = (f / "linux.log").read_text()
    driver = c["driver"]
    order = c["order"]
    omit = c.get("omitted", 0)
    reads = result["reads"]
    count = len(order)
    starts = c["starts"][-1]
    assert meta["case"] == name and meta["driver"] == driver and meta["schedule"] == order
    assert meta.get("omitted", 0) == omit
    assert meta["model"] == config["model"] == "rtl"
    assert meta["image"] == original[group + "/out/Image"] == original["run/out/Image"]
    assert meta["initrd"] == original[group + "/out/" + driver + ".gz"]
    args = meta["qemu"]
    assert args[args.index("--network") + 1] == "none"
    assert args[args.index("-initrd") + 1] == "/input/" + driver + ".gz"
    suffix = order + (f" {omit}" if "omitted" in meta else "")
    assert args[args.index("-append") + 1].endswith(" -- " + suffix)
    assert (
        config["compiled"]["verilator"]
        == original[group + "/fast/obj_dir/fast_sim"]
        == original["run/fast/obj_dir/fast_sim"]
    )
    assert config["compiled"]["inputs"]["bench.sv"] == original[group + "/chip/bench.sv"]
    assert config["source_sha256"]["firmware.py"] == original[group + "/chip/firmware.py"]
    assert len(c["frames"]) == (3 if "third" in config else 2)
    assert all(
        config[key] == meta[key] == fr for key, fr in zip(("first", "second", "third"), c["frames"])
    )
    assert "Linux version 7.4.0 " in linux and "LIVE_EXIT 0\nreboot: Power down" in linux
    assert not re.search(r"Kernel panic|BUG:|WARNING: CPU|Oops:", linux)
    pulse = {"pulse48980": 48980, "pulse49020": 49020}.get(group, 80000)
    check_firmware(f / "chip", c["frames"], pulse)
    commands = check_pins(f / "chip", pulse)
    assert starts == commands[-1]["starts"] == result["watcher_starts"] == result["starts"]
    assert starts == (f / "qemu.log").read_text().count("QEMU paused for ")
    link = [json.loads(line) for line in (f / "link.jsonl").read_text().splitlines()]
    check_link(link, commands, reads, starts)
    pins = list(wire(f, pulse))
    assert len(pins) == starts
    assert [p[2] for p in pins] == c["frames"][:starts]
    rawlines = re.findall(r"^RETURN READ (.+)$", linux, re.M)
    channels = re.findall(
        r"^CHANNEL (\d+) /sys/bus/iio/devices/iio:device0/in_(\w+)_input$", linux, re.M
    )
    assert channels == [
        (str(i + 1), "temp" if v == "t" else "humidityrelative")
        for i, v in enumerate(order.lower())
    ]
    assert len(rawlines) == len(reads) == count == linux.count("CHECK 0 0")
    k = min(83, 84 - omit)
    intervals = re.findall(r"dht11 dht11: (\d+): (\d+) ns (high|low)", linux)
    assert (
        linux.count(f"{k} edges detected:") == linux.count("current timeresolution: 16ns") == starts
    )
    assert len(intervals) == (k - 1) * starts
    samples = re.findall(r"^PIN (\d+) (\d+) (\d+) (\d+)$", linux, re.M)
    assert len(samples) == 84 * count
    logs = []
    offsets = []
    measurements = []
    stamped = []
    worst = 0
    for j, (edges, widths, raw) in enumerate(pins):
        chunk = intervals[j * (k - 1) : (j + 1) * (k - 1)]
        for i, (seq, ns, lvl) in enumerate(chunk):
            assert int(seq) == i + 1 and lvl == ("high" if (i + omit) % 2 else "low")
            worst = max(worst, abs(int(ns) - widths[i + omit]))
            if lvl == "high":
                assert (int(ns) > 49000) == (widths[i + omit] > 49000)
        assert worst < 2000, worst
        log, offset, val = prediction([int(row[1]) for row in chunk], omit, driver)
        logs += log
        offsets.append(offset)
        measurements.append(val)
        # Stock advances its timestamp after a valid checksum, even if
        # neither DHT11 nor DHT22 can use the decoded fractional fields.
        unsupported = any(message.startswith("Don't know how") for message in log)
        stamped.append(val is not None or (driver == "stock" and unsupported))
    actual = re.findall(
        r"^dht11 dht11: (Don't know how to decode data: .+|invalid checksum|lost synchronisation .+)$",
        linux,
        re.M,
    )
    assert logs == actual, (logs, actual)
    # Compare the host transcript with the individual sysfs reads and requests.
    transcript = d.root.read("checks/" + name + ".log").decode("ascii")
    assert transcript.endswith(" complete\n")
    assert transcript.count(" host start ") == transcript.count(" engine response ") == starts
    assert transcript.count(" read ") == count
    cache = (0, 0)
    valid = False
    vals = []
    counts = []
    delays = []
    snapshots = re.findall(r"^dht11 dht11: BC (before|after) (-?\d+) (-?\d+) (-?\d+)$", linux, re.M)
    assert len(snapshots) == (2 * count if driver == "trace" else 0)
    for i, r in enumerate(reads):
        keys = "step begin end err value starts releases driven count calls start low zero last at res".split()
        assert rawlines[i] == dump(r.get(a, "NA") for a in keys)
        assert r["step"] == i + 1 and r["starts"] == r["releases"] == c["starts"][i]
        assert r["count"] == 84 and r["calls"] == k and r["res"] == 16 and r["driven"] == 0
        assert r["err"] in (0, 5) and ("value" in r) == (r["err"] == 0)
        frame = r["starts"] - 1
        edges = pins[frame][0]
        assert r["last"] == r["zero"] + edges[-1]
        for n, row in enumerate(samples[84 * i : 84 * (i + 1)]):
            j, t, when, level = map(int, row)
            assert (j, t) == (n, edges[n])
            if omit <= n < omit + k:
                assert t <= when and (n == 83 or when < edges[n + 1]) and level == n % 2
            else:
                assert when == 0
        if i:
            gap = r["begin"] - reads[i - 1]["end"]
            assert gap > 2100000000 if order[i].isupper() else 0 < gap < 10000000, gap
            delays.append(gap)
        # The test schedules separate immediate reads from reads after
        # the two-second cache lifetime. Two missing edges leave only 82
        # captured edges, so a request must wait for the one-second timeout.
        fresh = not valid or order[i].isupper()
        previous = reads[i - 1]["starts"] if i else 0
        assert r["starts"] == previous + int(fresh)
        assert (r["end"] - r["begin"] > 1_000_000_000) == (fresh and k == 82)
        if fresh:
            valid = stamped[frame]
        sample = measurements[frame]
        observed = r.get("value", "EIO")
        if fresh and sample is not None:
            cache = sample
        if fresh and sample is None:
            assert observed == "EIO"
        else:
            # The stock driver can give a failed decode a fresh timestamp.
            if sample is None:
                assert driver == "stock"
            assert observed == cache[order[i].lower() == "h"]
        assert (
            f" read {i + 1}: {r.get('value', 'NA')} errno {r['err']}, {r['starts']} start(s)\n"
            in transcript
        )
        if snapshots:
            before, after = snapshots[2 * i : 2 * i + 2]
            assert before[0] == "before" and after[0] == "after"
            if i:
                assert before[1:] == snapshots[2 * i - 1][1:]
            if r["err"] or not fresh:
                assert before[1:] == after[1:]
            else:
                assert int(after[1]) > int(before[1])
                assert tuple(map(int, after[2:])) == sample
        vals.append(observed)
        counts.append(r["starts"])
    assert vals == c["expected"] and counts == c["starts"]
    return dict(
        test=name,
        group=group,
        driver=driver,
        omit=omit,
        order=order,
        frames=dump(p[2] for p in pins),
        sysfs=dump(vals),
        requests=dump(counts),
        inferred_offsets=dump(offsets),
        reads=count,
        transactions=starts,
        driver_edges=k,
        intervals=len(intervals),
        max_delta_ns=worst,
        gaps_ns=dump(delays),
        snapshots=len(snapshots),
        target=digest(f / "chip/target.hex"),
        watcher=digest(f / "chip/observer.hex"),
    )


def main():
    if not __debug__:
        raise SystemExit("Run without -O or PYTHONOPTIMIZE so every check runs.")
    rows = []
    with zipfile.ZipFile(ROOT / "recordings.zip") as archive:
        original = verify_files(archive)
        root = zipfile.Path(archive)
        for group in GROUPS:
            folder = root / group
            cases = load(folder / "cases.json")
            assert {p.name for p in (folder / "boot").iterdir()} == {
                "full-rtl-" + name for name in cases
            }, group
            for name, case in cases.items():
                try:
                    rows.append(check(folder, group, name, case, original))
                except Exception as exc:
                    raise ValueError(f"Failed in {group}/{name}") from exc
    drivers = Counter(row["driver"] for row in rows)
    assert drivers == {"stock": 47, "comparison": 47, "guarded": 47, "trace": 6}
    assert len(set(row["watcher"] for row in rows)) == 1
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=rows[0], lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    summary = (ROOT / "results.csv").read_bytes()
    assert sha256(summary).hexdigest() == original["results.csv"], "results.csv changed"
    assert summary == out.getvalue().encode("ascii"), "recomputed results disagree with results.csv"
    print(f"Verified {len(rows)} boots and results.csv")
    print(", ".join(f"{count} {name}" for name, count in drivers.items()))
    print(
        ", ".join(
            f"{sum(r[key] for r in rows):,} {key}"
            for key in ("reads", "transactions", "intervals", "snapshots")
        )
    )
    print(
        "Largest difference between guest and RTL intervals (ns)",
        max(r["max_delta_ns"] for r in rows),
    )


if __name__ == "__main__":
    main()
