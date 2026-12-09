#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Re-decode previously captured RTL and routed GPIO/monitor experiments with Python alone."""
import argparse
from bisect import bisect_right
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.hx711_linux.run import RTL, sha
from experiments.hx711_monitor.archived_capture import verify_archived_folder
from experiments.hx711_monitor.check_linux import bus_transitions, check_alarm, gpio_trace, rows
from experiments.hx711_monitor.firmware import monitor_program
from experiments.hx711_monitor.replay import CASES, RECORDINGS, RECORDINGS_SHA256, check, decode, stimulus
from experiments.hx711_timing.firmware import channel_target
from tools.check_buscraft_build import verify as verify_rtl


def verify_case(folder, profile, saved, *, archived=False):
    commands, steps = stimulus(profile, True)
    sensor = channel_target(a128=CASES[profile][0], b32=CASES[profile][1], prepared=True, fast=True)
    expected_flags = {"nominal": [], "stale": [4, 5, 6], "lowbit-a": [1, 2, 3, 7],
                      "middlebyte-b": [4, 5, 6], "highbyte-b": [4, 5, 6]}
    traces = {}
    for mode in ("off", "on"):
        d = folder / profile / mode
        for file, words, label in (("monitor.hex", monitor_program().words, "monitor"),
                                   ("firmware.hex", sensor, "sensor")):
            check((d / file).read_text() == "".join(f"{w:04x}\n" for w in words), "wrong " + file)
            check(sha(d / file) == saved[label + "_sha256"] and len(words) == saved[label + "_words"],
                  "wrong firmware manifest")
        pins, gpio, alarm = [rows(d, name + ".csv") for name in ("pins", "gpio", "alarm")]
        check(len(gpio) == len(commands) == 568, "incomplete GPIO transcript")
        pin_times = [int(r["time_ps"]) for r in pins]
        check(all(x < y for x, y in zip(pin_times, pin_times[1:])), "unordered bus trace")
        t = pin_times[0]
        for idx, (g, r, n) in enumerate(zip(gpio, commands, steps), 1):
            t += 25000 * n
            check(int(g["seq"]) == idx and g["request"] == r["request"] and int(g["cycles"]) == n
                  and int(g["time_ps"]) == t, "GPIO differs from requested stimulus")
            public = pins[bisect_right(pin_times, t) - 1]
            check(g["sck"] == r["sck"] == public["sck"] and g["dout"] == public["dout"], "GPIO/pin mismatch")
            check(g["reply"] == (g["dout"] if r["request"] == "G" else "K"), "GPIO reply mismatch")
            if profile in ("nominal", "stale"):
                check(g["dout"] == r["dout"], "public pin differs from Linux recording")
        check(all(r["oe"] == "02" and int(r["pins"], 16) == int(r["dout"]) * 2 for r in pins),
              "emulator drives unexpected bus pin")
        verdict = check_alarm(pins, alarm, decode(pins, gpio, CASES[profile]), mode == "on",
                              end_time_ps=int(gpio[-1]["time_ps"]), archived=archived)
        check(verdict["alarmed_wire_frames"] == (expected_flags[profile] if mode == "on" else []),
              "alarm fails selective fault check for " + profile)
        check(verdict == saved["runs"][mode], "summary differs from reconstructed alarm")
        traces[mode] = (bus_transitions(pins), gpio_trace(gpio),
                        [(int(r["time_ps"]) - pin_times[0], r["alarm"], r["oe"], r["pins"]) for r in alarm])
    check(traces["on"][:2] == traces["off"][:2], "monitor changed bus")
    check(saved["identical_bus_and_gpio"] and saved["bus_states"] == len(traces["on"][0])
          and saved["gpio_requests"] == len(commands), "incorrect counts in summary")
    check(saved["programmed_raw"] == [f"{v:06x}" for v in CASES[profile]], "wrong stimulus word labels")
    return traces


def inspect(folder, expected_sources, *, archived=False):
    summary = json.loads((folder / "summary.json").read_text())
    check(summary["sources"] == expected_sources and summary["short_conversions"] is True
          and summary["sck_half_ns"] == 2500 and summary["recordings_sha256"] == sha(RECORDINGS) == RECORDINGS_SHA256,
          "wrong replay sources/timing")
    check(set(summary["cases"]) == set(CASES), "missing controls")
    return {name: verify_case(folder, name, summary["cases"][name], archived=archived) for name in CASES}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("rtl", type=Path)
    p.add_argument("routed", type=Path)
    p.add_argument("--archived", action="store_true", help="verify the original pinned monitor recordings")
    a = p.parse_args()
    if a.archived:
        verify_archived_folder(a.rtl, "rtl")
        verify_archived_folder(a.routed, "routed")
    binding = verify_rtl(ROOT)
    rtl = inspect(a.rtl, {f: binding["source_sha256"][f] for f in RTL}, archived=a.archived)
    gate_sources = {"tt_um_stephen_ebert_flex.nl.v": binding["archived_hook_build"]["exports_sha256"]["netlist"],
                    "sg13cmos5l_stdcell.v": "485945f1b167daa68354548f46c95bdbff7d931516fc5b4edd47f2e2cd555735",
                    "sg13cmos5l_udp.v": "5491a3edf7468792b5222e7abe057e0583a407c01b2086d4fd44a55b6cf88055"}
    gates = inspect(a.routed, gate_sources, archived=a.archived)
    for name in CASES:
        for mode in ("off", "on"):
            check(rtl[name][mode] == gates[name][mode], f"RTL/routed public bus, GPIO or raw alarm traces differ: {name} {mode}")
    print("PASS 5 fault/control profiles, on/off, on two implementations. All bus, GPIO and alarm traces agree across RTL and routed functional gates.")


if __name__ == "__main__":
    main()
