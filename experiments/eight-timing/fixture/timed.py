# SPDX-License-Identifier: Apache-2.0
"""Compile once, then replay a full image and peer file against one Build 7 SDF."""

import argparse
import csv
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
BENCH = HERE / "pins_tb.sv"
BINARY = "pins.vvp"
PERIOD_PS = 20_000


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def save(path, item):
    path.write_text(json.dumps(item, sort_keys=True, indent=2) + "\n")


def now():
    return datetime.now(timezone.utc).isoformat()


def tools():
    result = {}
    for name in ("iverilog", "vvp"):
        path = Path(shutil.which(name)).resolve()
        version = subprocess.check_output([name, "-V"], text=True, stderr=subprocess.STDOUT)
        info = dict(version=version.splitlines()[0], sha256=digest(path))
        # OSS CAD Suite ships shell launchers with the binaries in libexec.
        binary = path.parent.parent / "libexec" / name
        if binary.is_file():
            info["libexec_sha256"] = digest(binary)
        result[name] = info
    return result


def dependencies(repo, wire):
    files = (BENCH, repo / "experiments/hx711_timing/loader_tasks.vh",
             wire.HERE / "wire_guard.vh", wire.HERE / "wire_delay.py",
             wire.HERE / "probe.sdf", wire.HERE / "probe.sv", wire.MANIFEST)
    return {p.name: digest(p) for p in files}


def prepare(args, wire):
    from check import prepare_models

    model = args.compiled.resolve()
    model.mkdir(parents=True, exist_ok=False)
    mode = wire.calibrate()
    sources, views = prepare_models(args.physical, model)
    deps = dependencies(args.source, wire)
    freeze = json.loads((args.source / "experiments/build7/blind/freeze.json").read_bytes())
    require(deps["loader_tasks.vh"] == freeze["files"]["loader_tasks.vh"], "loader hash")
    require(deps[wire.MANIFEST.name] == wire.MANIFEST_SHA, "timing manifest")
    loader = args.source / "experiments/hx711_timing/loader_tasks.vh"
    shutil.copyfile(loader, model / loader.name)
    guarded = model / "guarded.sv"
    guarded.write_text(wire.instrument(BENCH.read_text()))
    cmd = ["iverilog", "-g2012", "-DTIMED", "-gspecify", "-ginterconnect", "-Tmax",
           "-I", ".", "-s", "pins_tb", "-o", BINARY,
           *(str(p.relative_to(model)) for p in sources), guarded.name]
    with (model / "compile.log").open("xb") as log:
        subprocess.run(cmd, cwd=model, check=True, stdout=log, stderr=subprocess.STDOUT)
    diagnostics = (model / "compile.log").read_text().splitlines()
    require(all(": warning: Timing checks are not supported." in s for s in diagnostics),
            "unexpected compiler diagnostics")
    save(model / "build.json", dict(
        physical_sha256=freeze["physical_zip"], qualification_sha256=freeze["qualification_zip"],
        netlist_sha256=freeze["netlist"], dependencies=deps, guarded_sha256=digest(guarded),
        inputs=json.loads(wire.MANIFEST.read_bytes())["inputs"], views=views, command=cmd,
        compiler_timing_warnings=len(diagnostics), binary_sha256=digest(model / BINARY),
        tools=tools(), wire_mode=mode, frequency_hz=50_000_000))
    print("Prepared", model, mode, flush=True)


def parse_peer(raw):
    events = []
    for line in raw.decode("ascii").splitlines():
        require(re.fullmatch(r"[0-9]+\s+[0-9a-fA-F]{1,2}\s+[0-9a-fA-F]{1,2}", line),
                "invalid peer row")
        cycle, h, d = line.split()
        t = int(cycle)
        require(t > events[-1][0] if events else t == 0, "peer order/initial state")
        events.append((t, int(h, 16), int(d, 16)))
    require(len(events) >= 2, "empty peer file")
    return events


def check_trace(path, events, delay):
    # Keep electrical failures separate from a missing or damaged recording.
    expected = [(t * PERIOD_PS + (delay if t else 0), h, d)
                for i, (t, h, d) in enumerate(events)
                if not i or (h, d) != events[i - 1][1:]]
    seen = []
    previous = -1
    overlaps = conflicts = 0
    with path.open() as src:
        records = csv.reader(src)
        require(next(records) == ["cycle", "ps", "host", "drive", "pads", "oe", "out"], "schema")
        for count, (cycle, ps, *signals) in enumerate(records, 1):
            t = int(ps)
            require(t > previous and int(cycle) == t // PERIOD_PS, "trace time")
            require(all(re.fullmatch("[0-9a-fA-F]{2}", x) for x in signals), "unknown pin")
            h, d, p, o, v = [int(x, 16) for x in signals]
            require(p == ((h & ~o) | (v & o)), "pad resolution")
            overlaps += bool(o & d)
            conflicts += bool(o & d & (v ^ h))
            if not seen or seen[-1][1:] != (h, d):
                seen.append((t, h, d))
            previous = t
    require(seen == expected and previous == events[-1][0] * PERIOD_PS + delay,
            "peer transition or capture bounds")
    return dict(trace_rows=count, drive_overlap_rows=overlaps, drive_conflict_rows=conflicts)


def check_log(path, skipped, size, engine, delay, last):
    lines = path.read_text().splitlines()
    warnings = lines[:-3]
    require(len(set(warnings)) == len(warnings) == skipped and all(
        line.startswith("SDF WARNING:") and line.endswith("TIMINGCHECK not supported.")
        for line in warnings), "unexpected SDF or simulator diagnostics")
    require(lines[-3] == f"verified_words={size} arms=1 engine={engine} route=ba98 delay_ps={delay}",
            "missing upload or route verification")
    end = last * PERIOD_PS + delay
    match = re.fullmatch(fr"capture_complete cycles={last} status=([0-9a-fA-F]{{2}}) end_ps={end}",
                         lines[-2])
    require(match and "$finish called" in lines[-1], "incomplete capture or unknown status")
    return match[1]


def run(args, wire):
    model = args.compiled.resolve()
    image, peer = args.image.read_bytes(), args.peer.read_bytes()
    words = image.decode("ascii").splitlines()
    require(1 <= len(words) <= 512 and all(re.fullmatch("[0-9a-fA-F]{1,4}", w) for w in words),
            "invalid image")
    events = parse_peer(peer)
    last = events[-1][0]
    delay = args.delay_ps
    end = last * PERIOD_PS + delay
    require(0 <= delay < 2**31 and end < 2**63, "stimulus timing")
    build = json.loads((model / "build.json").read_bytes())
    require(build["dependencies"] == dependencies(args.source, wire), "rebuild changed fixture")
    require(build["tools"] == tools(), "simulator changed")
    require(build["binary_sha256"] == digest(model / BINARY), "compiled binary changed")
    name, = [n for n in build["views"] if n.startswith("nom_" + args.corner + "_")]
    spec = build["views"][name]
    sdf = model / (name + ".sdf")
    require(digest(sdf) == spec["adapted"], "SDF changed")

    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    (out / "image.hex").write_bytes(image)
    (out / "host.txt").write_bytes(peer)
    receipt = dict(
        started_utc=now(), status="running", engine=args.engine, corner=args.corner,
        delay_ps=delay, end_cycle=last, end_ps=end, peer_events=len(events), words=len(words),
        frequency_hz=50_000_000, route="ba98", image_sha256=sha256(image).hexdigest(),
        peer_sha256=sha256(peer).hexdigest(), compile_receipt_sha256=digest(model / "build.json"),
        runner_sha256=digest(Path(__file__)), netlist_sha256=build["netlist_sha256"],
        view=name, sdf_sha256=spec["adapted"], wire_mode=build["wire_mode"],
        omitted_macro_checks=len(spec["omitted_macro_checks"]), skipped_sections=spec["skipped_sections"])
    save(out / "receipt.json", receipt)
    start = time.monotonic()
    try:
        with wire.verified_sdf(sdf) as view, (out / "simulation.log").open("xb") as log:
            require(view.mode == build["wire_mode"], "calibration changed")
            cmd = ["vvp", "-i", model / BINARY, *view.plusargs,
                   f"+SIZE={len(words)}", f"+ENGINE={args.engine}", f"+DELAY_PS={delay}"]
            subprocess.run(cmd, cwd=out, stdout=log, stderr=subprocess.STDOUT, check=True)
            proof, = [v.split("=", 1)[1] for v in view.guard_args if v.startswith("+WIRE_PROOF=")]
            shutil.copyfile(proof, out / "clock.txt")
        # verified_sdf checks the measured file against both SDF arcs on context exit.
        rise, fall = map(int, (out / "clock.txt").read_text().split())
        receipt.update(clock_rise_ps=rise, clock_fall_ps=fall)
        status = check_log(out / "simulation.log", spec["skipped_sections"], len(words),
                           args.engine, delay, last)
        expected = ["operation,address,word", "25,-1,0701"]
        expected.extend(f"26,{i},{int(w, 16):04x}" for i, w in enumerate(words))
        require((out / "readback.csv").read_text().splitlines() == expected, "loader readback")
        receipt.update(upload_verified=True, final_status=status, running=int(status, 16) >> 5 == 1)
        receipt.update(check_trace(out / "pins.csv", events, delay))
        receipt["status"] = "capture-complete"
    except BaseException as exc:
        receipt.update(status="error", reason=str(exc))
        raise
    finally:
        for file in ("pins.csv", "readback.csv", "clock.txt", "simulation.log"):
            if (out / file).is_file():
                receipt[Path(file).stem + "_sha256"] = digest(out / file)
        receipt.update(elapsed_wall_seconds=round(time.monotonic() - start, 3), finished_utc=now())
        save(out / "receipt.json", receipt)
    print("Captured", out, "final status", status, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    build = sub.add_parser("prepare")
    build.add_argument("--physical", type=Path, required=True)
    play = sub.add_parser("run")
    for p in (build, play):
        p.add_argument("--source", type=Path, default=HERE.parents[2], help="chip repository")
        p.add_argument("--compiled", type=Path, required=True)
    play.add_argument("--corner", choices=["fast", "typ", "slow"], required=True)
    play.add_argument("--engine", type=int, choices=range(4), default=0)
    play.add_argument("--delay-ps", type=int, required=True, help="total host offset including input delay")
    for key in ("image", "peer", "out"):
        play.add_argument("--" + key, type=Path, required=True)
    args = parser.parse_args()
    args.source = args.source.resolve()
    sys.path.insert(0, str(args.source / "experiments/wire-delay"))
    import wire_delay
    if args.action == "prepare":
        prepare(args, wire_delay)
    else:
        run(args, wire_delay)


if __name__ == "__main__":
    main()
