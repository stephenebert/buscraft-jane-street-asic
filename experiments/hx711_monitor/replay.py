#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Replay released Linux GPIO requests with two actual Buscraft engines."""
import argparse
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
import csv
import io
import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.hx711_linux.run import RTL, routed_sources, sha
from experiments.hx711_monitor.bridge import compile_bridge, sim_command
from experiments.hx711_monitor.check_linux import bus_transitions, check_alarm, gpio_trace, rows
from experiments.hx711_monitor.firmware import monitor_program
from experiments.hx711_timing.firmware import channel_target, write_hex

A, B = 0x123456, 0xE1C387
CASES = {"nominal": (A, B), "stale": (A, A), "lowbit-a": (A ^ 1, B),
         "middlebyte-b": (A, B ^ 0x0100), "highbyte-b": (A, B ^ 0x010000)}
RECORDINGS = ROOT / "experiments/hx711_linux/routed-recordings.zip"
RECORDINGS_SHA256 = "2015addb10d478e1599452e9c08231e937eaccdc0b4462ecd8432240744afdff"


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def decode(pins, gpio, values):
    marks = [(int(r["time_ps"]), r["request"]) for r in gpio if r["request"] in ("a", "b")]
    check([r for _, r in marks] == ["a", "a", "b", "b", "a"], "incorrect application sequence")
    expected_words = dict(zip(("a", "b"), values))
    frames = []
    for old, new in zip(pins, pins[1:]):
        if old["sck"] == "1" and new["sck"] == "0":
            end = int(new["time_ps"])
            if not frames or end - frames[-1][-1][0] > 10_000_000:
                frames.append([])
            frames[-1].append((end, new["dout"]))
    check([len(f) for f in frames] == [25, 25, 26, 26, 26, 25, 25], "incorrect wire pulse counts")
    apps = [{"wire_frames": []} for _ in marks]
    channel = "a"
    for frame in frames:
        rose = frame[0][0] - 2_500_000
        ix = bisect_right([time for time, _ in marks], rose) - 1
        check(ix >= 0, "wire frame before first request")
        word = int("".join(d for _, d in frame[:24]), 2)
        check(word == expected_words[channel], "wire payload differs from programmed sensor")
        apps[ix]["wire_frames"].append(dict(source_channel=channel, wire_hex=f"{word:06x}",
                                            first_rise_ps=rose, pulse_count=len(frame)))
        channel = {25: "a", 26: "b"}[len(frame)]
    check([len(app["wire_frames"]) for app in apps] == [1, 1, 2, 1, 2], "incorrect frame dispositions")
    return {"applications": apps}


def stimulus(profile, short_conversions):
    source_profile = "stale" if profile == "stale" else "nominal"
    with ZipFile(RECORDINGS) as archive:
        with archive.open(f"primary/{source_profile}/gpio.csv") as raw:
            commands = list(csv.DictReader(io.TextIOWrapper(raw)))
    steps = [int(r["cycles"]) for r in commands]
    if short_conversions:
        # The first poll still sees busy and the next sees ready. At start
        # Linux has already consumed 100 clocks before the first busy poll.
        long_polls = [i for i, n in enumerate(steps) if n == 400000]
        check(len(long_polls) == 14, "unexpected conversion poll sequence")
        for j, idx in enumerate(long_polls):
            steps[idx] = (500, 800)[j % 2]
    return commands, steps


def replay_case(profile, args, binary):
    values = CASES[profile]
    commands, steps = stimulus(profile, args.short_conversions)
    sensor = channel_target(a128=values[0], b32=values[1], prepared=True, fast=args.short_conversions)
    monitor = monitor_program().words
    opcodes = {"H": 1, "L": 2, "G": 0, "a": 0, "b": 0}
    data = "".join(f"{opcodes[r['request']]} {n}\n" for r, n in zip(commands, steps)) + "9 0\n"
    runs = {}
    traces = []
    for mode in ("off", "on"):
        folder = binary.parent / profile / mode
        folder.mkdir(parents=True)
        write_hex(folder / "firmware.hex", sensor)
        write_hex(folder / "monitor.hex", monitor)
        proc = subprocess.run(sim_command(binary, folder, len(sensor), len(monitor), mode == "on", args.vvp),
                              input=data, text=True, capture_output=True)
        (folder / "sim.log").write_text(proc.stdout + proc.stderr)
        proc.check_returncode()
        result = proc.stdout.splitlines()
        check(result[0] == "READY", "bridge did not start")
        returns = [l.split() for l in result[1:] if l.startswith("PIN ")]
        check(len(returns) == len(commands) == 568, "missing GPIO responses")
        with (folder / "gpio.csv").open("w", newline="") as out:
            writer = csv.DictWriter(out, fieldnames=list(commands[0]))
            writer.writeheader()
            for r, n, (_, time, clock, dout) in zip(commands, steps, returns):
                check(clock == r["sck"], "wrong clock level")
                if profile in ("nominal", "stale"):
                    check(dout == r["dout"], f"GPIO sample differs from release at request {r['seq']}")
                writer.writerow(dict(r, cycles=n, time_ps=time, sck=clock, dout=dout,
                                     reply=dout if r["request"] == "G" else "K"))
        pins = rows(folder, "pins.csv")
        gpio = rows(folder, "gpio.csv")
        decoded = decode(pins, gpio, values)
        runs[mode] = check_alarm(pins, rows(folder, "alarm.csv"), decoded, mode == "on",
                                 end_time_ps=int(gpio[-1]["time_ps"]))
        traces.append((bus_transitions(pins), gpio_trace(gpio)))
    check(traces[0] == traces[1], f"observer changes the public bus in {profile}")
    return dict(runs=runs, gpio_requests=len(commands), bus_states=len(traces[0][0]),
                identical_bus_and_gpio=True, programmed_raw=[f"{v:06x}" for v in values],
                monitor_words=len(monitor), monitor_sha256=sha(folder / "monitor.hex"),
                sensor_words=len(sensor), sensor_sha256=sha(folder / "firmware.hex"))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("--layout", type=Path)
    p.add_argument("--models", type=Path)
    p.add_argument("--short-conversions", action="store_true",
                   help="keep Linux's 2.5 us halves; shorten only device conversion and busy-poll waits")
    p.add_argument("--profiles", nargs="+", choices=CASES, default=list(CASES))
    p.add_argument("--jobs", type=int, default=1)
    p.add_argument("--iverilog", default="iverilog")
    p.add_argument("--vvp", default="vvp")
    args = p.parse_args()
    if bool(args.layout) != bool(args.models) or args.jobs < 1 or len(set(args.profiles)) != len(args.profiles):
        p.error("use --layout with --models, positive --jobs and distinct profiles")
    check(sha(RECORDINGS) == RECORDINGS_SHA256, "wrong released Linux recording")
    sources = (routed_sources(args.layout, args.models) if args.layout else {f: ROOT / f for f in RTL})
    if not args.layout:
        from tools.check_buscraft_build import verify
        verify(ROOT)
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    binary = out / "bridge.vvp"
    compile_bridge(binary, sources.values(), args.iverilog)
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        cases = dict(zip(args.profiles, pool.map(lambda n: replay_case(n, args, binary), args.profiles)))
    report = dict(implementation="routed functional gates" if args.layout else "build 4 RTL",
                  sources={n: sha(path) for n, path in sources.items()}, recordings_sha256=RECORDINGS_SHA256,
                  short_conversions=args.short_conversions, sck_half_ns=2500, cases=cases)
    (out / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
