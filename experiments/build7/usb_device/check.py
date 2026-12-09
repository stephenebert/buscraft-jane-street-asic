# SPDX-License-Identifier: Apache-2.0
"""Verify the saved line traffic, controller decisions and kernel records offline."""

import argparse
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

from ..blind import run as rig
from . import audit, bench, endpoint
from .linux.check import EXPECTED, check as guest_check
from .linux.controls import controls
from .wire import data, token, bits, SETUP, IN, OUT, DATA0, DATA1
from .audit import require

RESULTS = rig.ROOT / "results/build7/usb_device"
GROUPS = ("sample", "check", "guest", "aligned")
SESSIONS = [g + "-" + m for g in GROUPS for m in ("rtl", "gates")] + ["guest-slow"]
GUEST = ("guest/guest.log", "guest/guest-build.json", "guest/stream.json")
PROFILES = (
    "2d0010",
    "c38006000100001200e0f4",
    "c3fffffffffffffffffe70",
    "c37f3efc008001fff80b1d",
)


def script(negative):
    """Build an expected packet history directly from Chapter 8's transfer stages."""
    result = []
    addr = 0

    def host(packet):
        result.append(("host", packet.hex()))

    def device(packet):
        result.append(("device", packet.hex()))

    requests = list(EXPECTED)
    if negative:
        requests[0] = EXPECTED[2]
        for raw in ("2d0350", "2d80a0", "2d0039", "2d0018", "2d0010"):
            host(bytes.fromhex(raw))
            host(
                bytes.fromhex(
                    PROFILES[1] if raw != "2d0010" else "c38006000100001200e0f5"
                )
            )
    for ix, (request, answer) in enumerate(requests):
        if negative and ix == 2:
            host(token(SETUP, 0))
            host(bytes.fromhex(PROFILES[1]))
        host(token(SETUP, addr))
        host(data(DATA0, bytes.fromhex(request)))
        device(b"\xd2")
        if answer:
            buf = bytes.fromhex(answer)
            for offset in range(0, len(buf), 8):
                for _ in range(2 if negative and not ix and not offset else 1):
                    host(token(IN, addr))
                    device(
                        data(DATA0 if offset == 8 else DATA1, buf[offset : offset + 8])
                    )
                host(b"\xd2")
            host(token(OUT, addr))
            host(data(DATA1))
            device(b"\xd2")
        else:
            host(token(IN, addr))
            device(data(DATA1))
            host(b"\xd2")
        if ix == 1:
            addr = 2
    return result, [list(r) for r in requests]


def rows(path):
    with path.open() as f:
        inp = csv.reader(f)
        next(inp)
        return [
            (int(t), int(a), int(h), int(p, 16), int(o, 16)) for t, a, h, p, o in inp
        ]


def check_session(folder, fresh):
    name = folder.name
    pins = folder / "pins.csv"
    raw = rows(pins)
    packets = audit.audit(pins)
    fields = (folder / "sigrok.txt").read_text().splitlines()
    require(fields == audit.expected_sigrok(packets), "saved external annotations")
    if fresh:
        require(fields == audit.sigrok(pins), "fresh external annotations")
    damaged = [i for i, r in enumerate(packets) if not r["valid"]]
    report = dict(
        packets=len(packets),
        bad_checksums=damaged,
        annotations=len(fields),
        sha256=rig.digest(pins.read_bytes()),
    )
    actual = [(r["sender"], r["packet"]) for r in packets]
    if name.startswith("sample"):
        require(
            actual == [("host", p) for p in PROFILES] * 4 and not damaged,
            "sampler packets",
        )
        require(
            [r["start_ps"] % 20000 for r in packets]
            == [i for i in (1000, 6000, 11000, 16000) for _ in range(4)],
            "phases",
        )
        require(
            bench.strobes(raw) == bits(b"".join(bytes.fromhex(p) for _, p in actual)),
            "sampler bits",
        )
        return report
    negative = name.startswith("check")
    expected, transactions = script(negative)
    require(actual == expected, "wrong packet order, payload or driver")
    require(damaged == ([6, 9] if negative else []), "wrong CRC handling")
    responses = [r for r in packets if r["sender"] == "device"]
    require(all(r["turnaround_ok"] for r in responses), "late or premature reply")
    delays = [r["gap_ps"] for r in responses]
    activity = json.loads((folder / "traffic.json").read_text())
    require(activity["transactions"] == transactions, "host results")
    events = []
    for r in packets:
        if r["sender"] == "host":
            events.append([r["packet"], "", None])
        else:
            events[-1][1:] = [r["packet"], r["gap_ps"]]
    require(len(events) == len(activity["events"]), "missing adapter requests")
    for a, b in zip(events, activity["events"]):
        require(
            a[:2] == b[:2]
            and (
                (a[2] is None and b[2] is None)
                or (
                    a[2] is not None
                    and abs(a[2] - b[2]) <= (5000 if name == "guest-slow" else 0)
                )
            ),
            "adapter vs pins",
        )
    configured = [t for t, a, h, p, o in raw if p & o & 64]
    require(
        configured and min(configured) > packets[-1]["eop_ps"] and raw[-1][3] & 64,
        "configuration pin",
    )
    if not negative:
        records = guest_check(folder / "guest")
        require(
            [[r["setup"], r["reply"]] for r in records] == transactions, "Linux vs wire"
        )
        report["guest_controls"] = controls(folder / "guest")
        if name.startswith("aligned"):
            require(
                all(
                    p["start_ps"] % 20000 == 0 for p in packets if p["sender"] == "host"
                ),
                "clock offsets",
            )
    report.update(
        device_replies=len(delays),
        turnaround_ps=[min(delays), max(delays)],
        max_grid_error_ps=max(r["timing_error_ps"] for r in responses),
    )
    return report


def compare(root, group):
    files = [root / (group + "-" + m) / "pins.csv" for m in ("rtl", "gates")]
    require(audit.read(files[0]) == audit.read(files[1]), "wire history")
    a, b = map(rows, files)
    require(len(a) == len(b), "record lengths")
    count = 0
    for index, (x, y) in enumerate(zip(a, b)):
        if x != y:
            require(
                index
                and (x[3] ^ a[index - 1][3]) in (4, 8)
                and x[4] == a[index - 1][4],
                "timing difference outside auxiliary data/strobe",
            )
        require(
            x[1:] == y[1:] and abs(x[0] - y[0]) in (0, 20000),
            "state or timestamp change",
        )
        count += x != y
    same = files[0].read_bytes() == files[1].read_bytes()
    if group in ("sample", "aligned"):
        require(same, "off-edge mismatch")
    return dict(identical_csv=same, shifted_rows=count, rows=len(a))


def inventory(session):
    yield "pins.csv"
    yield "sigrok.txt"
    yield "sim.txt"
    if not session.startswith("sample"):
        yield "traffic.json"
        if not session.startswith("check"):
            yield from GUEST


def collect(work, archive):
    with ZipFile(archive, "x") as out:

        def save(path, raw):
            out.writestr(ZipInfo(path), raw, compress_type=ZIP_DEFLATED)

        for name in SESSIONS:
            loc = work / name
            external = audit.sigrok(loc / "pins.csv")
            model = name.split("-")[1]
            if model == "slow":
                doc = rig.ROOT / "results/build7/census/delay-inputs.json"
                view = json.loads(doc.read_text())
                folder = loc / "views"
                require(
                    (folder / "inputs.json").read_bytes() == doc.read_bytes(),
                    "delay metadata",
                )
                corner = "nom_slow_1p08V_125C"
                for key in ("sram.v", "gates.v"):
                    require(
                        rig.digest((folder / key).read_bytes()) == view["inputs"][key],
                        key,
                    )
                require(
                    rig.digest((folder / (corner + ".sdf")).read_bytes())
                    == view["views"][corner]["adapted"],
                    "slow delays",
                )
                require(
                    all(
                        "nom_slow_1p08V_125C.sdf:" in line
                        for line in (loc / "sim.log").read_text().splitlines()
                        if line.startswith("SDF WARNING:")
                    ),
                    "wrong SDF",
                )
            for key in rig.RAM if model == "rtl" else (*rig.RAM, *rig.CELLS, rig.NET):
                require(
                    rig.digest((loc / key).read_bytes()) == rig.FREEZE["files"][key],
                    key,
                )
            n = 1 if name.startswith("sample") else 4
            for j, program in enumerate(endpoint.images()[:n]):
                code = "".join(f"{w:04x}\n" for w in program).encode()
                require((loc / f"{j}.hex").read_bytes() == code, "firmware changed")
                if name == "guest-rtl":
                    save(f"{j}.hex", code)
            log = (loc / "sim.log").read_text().splitlines()
            warnings = [x for x in log if x.startswith("SDF WARNING:")]
            require(
                len(warnings) == (3044 if model == "slow" else 0)
                and all(x.endswith("TIMINGCHECK not supported.") for x in warnings),
                "unexpected SDF diagnostics",
            )
            require(
                log[-2] == f"PASS active {n}"
                and "$finish called" in log[-1]
                and all(x.startswith("READY ") for x in log[len(warnings) : -2]),
                "simulation completion",
            )
            for key in inventory(name):
                if key == "sigrok.txt":
                    raw = ("\n".join(external) + "\n").encode()
                elif key == "sim.txt":
                    raw = (
                        f"{len(warnings)} TIMINGCHECK skipped\n" + log[-2] + "\n"
                    ).encode()
                else:
                    raw = (loc / key).read_bytes()
                save(name + "/" + key, raw)
            print("collected", name, flush=True)


def grade(archive, fresh):
    rig.check_inputs()
    report = dict(
        netlist=rig.FREEZE["netlist"],
        clock_hz=50000000,
        images=[],
        zip_sha256=rig.digest(archive.read_bytes()),
        sessions={},
        pairs={},
    )
    manifest = json.loads(
        (rig.ROOT / "results/build7/census/delay-inputs.json").read_text()
    )
    report["sources"] = {
        p.name: rig.digest(p.read_bytes())
        for p in sorted(bench.HERE.iterdir())
        if p.suffix in (".py", ".sv")
    }
    require(manifest["inputs"][rig.NET] == report["netlist"], "hosted identity")
    require(
        rig.digest((rig.ROOT / "results/build7/census/delay-inputs.json").read_bytes())
        == json.loads((rig.ROOT / "results/build7/hx711-sdf.json").read_text())[
            "input_manifest_sha256"
        ],
        "delay registration",
    )
    report["slow_view"] = manifest["views"]["nom_slow_1p08V_125C"]
    with TemporaryDirectory() as temp, ZipFile(archive) as z:
        root = Path(temp)
        keys = [name + "/" + k for name in SESSIONS for k in inventory(name)]
        require(
            sorted(z.namelist()) == sorted(keys + [f"{i}.hex" for i in range(4)]),
            "capture inventory",
        )
        for i, program in enumerate(endpoint.images()):
            code = z.read(f"{i}.hex")
            require(
                code == "".join(f"{w:04x}\n" for w in program).encode(),
                "firmware mismatch",
            )
            report["images"].append(dict(words=len(program), sha256=rig.digest(code)))
        for key in keys:
            target = root / key
            target.parent.mkdir(exist_ok=True, parents=True)
            target.write_bytes(z.read(key))
        for name in SESSIONS:
            result = check_session(root / name, fresh)
            expected = f"{3044 if name == 'guest-slow' else 0} TIMINGCHECK skipped\nPASS active {1 if name.startswith('sample') else 4}\n"
            require(
                (root / name / "sim.txt").read_text() == expected, "simulation result"
            )
            report["sessions"][name] = result
        for group in GROUPS:
            report["pairs"][group] = compare(root, group)
    return report


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--collect", type=Path)
    cli.add_argument("--results", type=Path, default=RESULTS)
    cli.add_argument("--decode", action="store_true")
    args = cli.parse_args()
    archive = args.results / "captures.zip"
    record = args.results / "receipt.json"
    if args.collect:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / archive.name
            collect(args.collect.resolve(), path)
            report = grade(path, False)
            args.results.mkdir(parents=True, exist_ok=False)
            archive.write_bytes(path.read_bytes())
            rig.save(record, report)
    else:
        report = grade(archive, args.decode)
        require(report == json.loads(record.read_text()), "receipt mismatch")
    for name, s in report["sessions"].items():
        print(name, s["packets"], "packets", s.get("turnaround_ps", ""))
    print(
        "PASS fresh sigrok"
        if args.decode or args.collect
        else "SKIP fresh sigrok (use --decode)"
    )


if __name__ == "__main__":
    main()
