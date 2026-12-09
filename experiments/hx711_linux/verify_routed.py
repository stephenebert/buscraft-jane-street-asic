#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Verify Linux acquisition against the qualified sensor netlist from raw guest and pin records."""
import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path

from audit import audit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from experiments.hx711_timing.firmware import channel_target

MODEL_HASHES = {
    "sg13cmos5l_udp.v": "5491a3edf7468792b5222e7abe057e0583a407c01b2086d4fd44a55b6cf88055",
    "sg13cmos5l_stdcell.v": "485945f1b167daa68354548f46c95bdbff7d931516fc5b4edd47f2e2cd555735",
}
FILES = ("run.json", "firmware.hex", "console.log", "gpio.csv", "pins.csv", "pauses.csv", "audit.json")
PINNED = json.loads((HERE / "source-receipt.json").read_text())

def read(path):
    return json.loads(path.read_text())

def rows(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def require(ok, reason):
    if not ok:
        raise ValueError(reason)

def verify_case(folder, expected_netlist):
    cfg = read(folder / "run.json")
    ref = PINNED["cases"]["prepared"]
    profile = folder.name
    verdict = audit(folder)
    require(profile in {"nominal", "swapped", "stale"} and cfg["profile"] == profile, "profile mismatch")
    require(verdict["execution_pass"] and verdict == read(folder / "audit.json"), "guest or external pin audit failed")
    require(cfg["implementation"] == "routed build 4, functional cells, no SDF" and
            cfg["hashes"] == {**MODEL_HASHES, "tt_um_stephen_ebert_flex.nl.v": expected_netlist},
            "wrong gate netlist or PDK models")
    require(cfg["vm_paused_during_conversion_poll"] and cfg["prepared"] and not cfg["fast_conversion"] and
            (cfg["clock_ns"], cfg["half_cycles"], cfg["poll_cycles"], cfg["firmware_words"]) ==
            (25, 100, 400000, 76), "wrong clock or conversion profile")
    for key in ("image_sha256", "fixture_sha256", "driver_sha256"):
        require(cfg[key] == ref[key], "kernel, module or driver differs: " + key)
    raw_a, raw_b = {"nominal": (0x123456, 0xe1c387), "swapped": (0xe1c387, 0x123456),
                    "stale": (0x123456, 0x123456)}[profile]
    expected_hex = "".join(f"{word:04x}\n" for word in channel_target(a128=raw_a, b32=raw_b, prepared=True))
    require((folder / "firmware.hex").read_text() == expected_hex and
            digest(folder / "firmware.hex") == cfg["firmware_sha256"], "firmware payload changed")
    if profile == "nominal":
        require(cfg["firmware_sha256"] == ref["firmware_sha256"], "nominal firmware changed")
    console = (folder / "console.log").read_text(errors="replace").lower()
    require("kernel panic" not in console and not any("rcu" in line and "stall" in line for line in console.splitlines()),
            "guest panic or RCU stall")

    # Every requested DUT clock advance must appear in the pin-bridge timestamp.
    # At a repeated busy G, exactly 400,000 real gate clocks run while the guest pauses.
    pins = rows(folder / "pins.csv")
    last = int(pins[0]["time_ps"])
    previous_op = None
    after_fall = previous_busy = False
    pauses = []
    gates = 0
    for event in rows(folder / "gpio.csv"):
        op, data = event["request"], event["dout"]
        polling = op == "G" and not after_fall
        expected = 400000 if polling and previous_busy else 100 if op in ("H", "L") else 0
        cycles, now = int(event["cycles"]), int(event["time_ps"])
        require(cycles == expected and now - last == cycles * 25000, "missing or extra gate clocks")
        if expected == 400000:
            pauses.append((event["seq"], event["cycles"], event["time_ps"]))
        if op in ("H", "L", "G"):
            after_fall = op == "L" and previous_op == "H"
            previous_busy = polling and data == "1"
            previous_op = op
        gates += cycles
        last = now
    monitored = rows(folder / "pauses.csv")
    require(len(pauses) == 14 and pauses == [(row["seq"], row["cycles"], row["gate_end_time_ps"]) for row in monitored],
            "unexpected QEMU pause location")
    require(all(float(row["host_wait_seconds"]) > 0 for row in monitored), "missing host duration")

    # Each completed frame except the last is followed by one busy-to-ready transition
    # before the next application's clock. Digital firmware emits that transition
    # 12.5 ms plus instruction overhead after the last falling edge of the prior frame.
    frames = [frame for app in verdict["applications"] for frame in app["wire_frames"]]
    ready_after_fall = []
    for prev, curr in zip(frames, frames[1:]):
        fall = prev["last_rise_ps"] + 2500000
        ready = [int(b["time_ps"]) for a, b in zip(pins, pins[1:])
                 if fall < int(b["time_ps"]) < curr["first_rise_ps"] and a["dout"] == "1" and b["dout"] == "0"]
        require(len(ready) == 1, "conversion readiness window")
        ready_after_fall.append(ready[0] - fall)
    require(ready_after_fall == [12500412500] * 6, "wrong full conversion period")

    return {"channel_attribution_matches": verdict["channel_attribution_matches_independent_stimulus"],
            "actual_app_codes": verdict["actual_app_codes"], "gpio_operations": verdict["gpio_operations"],
            "wire_frames": len(frames), "clock_pulses": verdict["total_clocks"], "gate_clock_cycles": gates,
            "paused_polls": len(pauses), "conversion_ready_after_last_fall_ps": ready_after_fall,
            "gpio_pin_disagreements": verdict["gpio_pin_disagreements"],
            "sha256": {name: digest(folder / name) for name in FILES}}

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run", type=Path)
    p.add_argument("--nominal-only", action="store_true")
    p.add_argument("--output", type=Path)
    args = p.parse_args()
    reader = read(HERE.parent / "prepared_bit/identified-output-repair.json")
    netlist = reader["exports_sha256"]["netlist"]
    require(reader["hx711_qualification"]["status"] == "passed", "missing routed sensor qualification")
    names = ("nominal",) if args.nominal_only else ("nominal", "swapped", "stale")
    result = {"status": "passed", "netlist_sha256": netlist, "mode": "functional gate-level, no SDF",
              "linux_revision": PINNED["linux_revision"], "cases": {n: verify_case(args.run / n, netlist) for n in names}}
    text = json.dumps(result, indent=2) + "\n"
    if args.output:
        with args.output.open("x") as stream:
            stream.write(text)
    print(text, end="")

if __name__ == "__main__":
    main()
