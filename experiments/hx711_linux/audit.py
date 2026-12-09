#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Independently decode GPIO pulse trains and match samples to Linux sysfs reads."""
import bisect
import csv
from decimal import Decimal
import json
import re
from pathlib import Path

SEQUENCE = ["a", "a", "b", "b", "a"]
BASE_VALUES = {"a": 0x123456, "b": 0xe1c387}
PULSE_COUNTS = [[25], [25], [26, 26], [26], [25, 25]]


def rows(path):
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def audit(path):
    cfg = json.loads((path / "run.json").read_text())
    gpio = rows(path / "gpio.csv")
    pins = rows(path / "pins.csv")
    console = (path / "console.log").read_text()
    pin_times = [int(p["time_ps"]) for p in pins]
    reads = [(c, int(rc), int(value)) for c, rc, value in
             re.findall(r"^HX711_READ ([ab]) (\d+) (\d+)$", console, re.M)]
    values = dict(BASE_VALUES)
    if cfg["profile"] == "swapped":
        values = {"a": BASE_VALUES["b"], "b": BASE_VALUES["a"]}
    expected_wire = dict(values)
    if cfg["profile"] == "stale":
        expected_wire["b"] = values["a"]

    controls = []
    frames = []
    falls = []
    last_rise = None
    for a, b in zip(pins, pins[1:]):
        if (a["sck"], b["sck"]) == ("1", "0"):
            falls.append(int(b["time_ps"]))
        if (a["sck"], b["sck"]) != ("0", "1"):
            continue
        rise = int(b["time_ps"])
        if last_rise is None or rise - last_rise > 10_000_000:
            frames.append([])
        frames[-1].append(rise)
        last_rise = rise

    # Treat the interface trace and public-pin capture as separate observations.
    marks = [(int(g["time_ps"]), g["request"]) for g in gpio if g["request"] in SEQUENCE]
    # Marks can coincide with the end of the previous final pulse. Use the
    # *first rising edge* rather than the trailing sample to assign each frame.
    groups = [[] for _ in marks]
    pin_disagreements = 0
    transport_ok = re.findall(r"^TRANSPORT_ERRORS=(.*)$", console, re.M) == ["0"]
    for g in gpio:
        gi = bisect.bisect_right(pin_times, int(g["time_ps"])) - 1
        # Initial snapshot at capture time starts with idle SCK and the DOUT driver on.
        pin_disagreements += (gi < 0 or pins[gi]["dout"] != g["dout"] or
                              pins[gi]["sck"] != g["sck"] or
                              (g["request"] == "H" and g["sck"] != "1") or
                              (g["request"] == "L" and g["sck"] != "0") or
                              (g["request"] == "G" and g["reply"] != g["dout"]))
        if g["request"] == "G":
            transport_ok &= g["reply"] in ("0", "1")
        else:
            transport_ok &= g["request"] in ("H", "L", "a", "b") and g["reply"] == "K"
    last_selected = "a"
    for rises in frames:
        # Sample 1 ps before the next potential rising edge, on the low plateau:
        # 25 ns design clock, fixed 2.5 us controller high and 2.5 us low.
        bits = []
        for t in rises[:24]:
            sample_at = t + 5_000_000 - 2
            i = bisect.bisect_right(pin_times, sample_at) - 1
            bits.append(pins[i]["dout"])
        word = int("".join(bits), 2)
        index = bisect.bisect_right([m[0] for m in marks], rises[0]) - 1
        if not 0 <= index < len(groups):
            raise ValueError("frame outside a guest read")
        frame = {"pulse_count": len(rises), "wire_hex": f"{word:06x}",
                 "source_channel": last_selected, "first_rise_ps": rises[0],
                 "last_rise_ps": rises[-1]}
        groups[index].append(frame)
        controls.append(len(bits) == 24 and word == expected_wire[last_selected])
        last_selected = {25: "a", 26: "b", 27: "a64"}.get(len(rises), "invalid")

    all_rises = [t for frame in frames for t in frame]
    half_ps = 2_500_000
    clock_high_ps = [fall-rise for fall, rise in zip(falls, all_rises)]
    clock_period_ps = [b-a for frame in frames for a,b in zip(frame, frame[1:])]
    returns_after_clock = [int(g["time_ps"]) for i,g in enumerate(gpio) if i>=2 and
                           [gpio[i-2]["request"], gpio[i-1]["request"], g["request"]] == ["H","L","G"]]
    expected = [values[c] ^ 0x800000 for c in SEQUENCE]
    # Match the integer rounding of this Linux revision's fixed-3.3 V scale
    # table; signed digital counts are relative to offset-binary midscale.
    nano = Decimal(10) ** -9
    scale_by_gain = {c: (3_300_000 * 100 // gain // 1678) * nano
                     for c, gain in (("a", 128), ("b", 32))}
    displays = re.findall(r"^HX711_DISPLAY ([ab]) ([0-9.]+) ([-0-9.]+) ([-0-9.]+)$", console, re.M)
    matched_displays = len(displays) == len(SEQUENCE)
    display_rows = []
    for channel, scale, cached, fresh in displays:
        wire = expected_wire[channel]
        signed = wire if wire < 0x800000 else wire - 0x1000000
        matched_displays &= (Decimal(scale) == scale_by_gain[channel] and
                             Decimal(cached) == signed * scale_by_gain["a"] and
                             Decimal(fresh) == signed * scale_by_gain[channel])
        display_rows.append({"channel": channel, "sysfs_scale_mv_per_lsb": scale,
                             "cached_mv": cached, "per_read_mv": fresh})
    actual = [r[2] for r in reads]
    last_frame_matches_app = len(reads) == len(groups) and all(
        group and (int(group[-1]["wire_hex"], 16) ^ 0x800000) == read[2]
        for group, read in zip(groups, reads))
    discriminates = actual == expected
    shape = [[f["pulse_count"] for f in group] for group in groups]
    checks = {
        "guest_complete": "HX711_BEGIN" in console and "HX711_END" in console,
        "upstream_driver_bound": "IIO_DRIVER=/sys/bus/platform/drivers/hx711-gpio" in console and
                                 "IIO_NAME=hx711" in console,
        "driver_sequence": [m[1] for m in marks] == [r[0] for r in reads] == SEQUENCE
                           and all(rc == 0 for _, rc, _ in reads),
        "pulse_counts": shape == PULSE_COUNTS,
        "guest_midscale_referenced_displays": matched_displays and
              [d[0] for d in displays] == SEQUENCE and "HX711_SCALE_CACHE 0.000001536" in console,
        "controller_clock": len(falls) == len(all_rises) and set(clock_high_ps) == {half_ps}
                            and set(clock_period_ps) == {2*half_ps},
        "one_gpio_sample_per_pulse": len(returns_after_clock) == len(falls) and all(
            sample == fall + half_ps - 1 for sample,fall in zip(returns_after_clock,falls)),
        "every_gpio_operation_matches_public_pins": pin_disagreements == 0,
        "all_reads_have_expected_wire_source": bool(controls) and all(controls),
        "last_conversion_equals_sysfs": last_frame_matches_app,
        "control_matches_prediction": discriminates == (cfg["profile"] != "stale"),
        "only_dout_enabled": bool(pins) and all(p["oe"] == "02" for p in pins),
        "transport": transport_ok and
                     [int(g["seq"]) for g in gpio] == list(range(1, len(gpio) + 1)),
    }
    return dict(execution_pass=all(checks.values()), profile=cfg["profile"],
                channel_attribution_matches_independent_stimulus=discriminates,
                displays=display_rows, expected_app_codes=expected, actual_app_codes=actual, gpio_operations=len(gpio),
                sampled_gpios=sum(g["request"] == "G" for g in gpio), public_pin_rows=len(pins),
                gpio_pin_disagreements=pin_disagreements, total_clocks=len(all_rises),
                controller_high_ps=sorted(set(clock_high_ps)), controller_period_ps=sorted(set(clock_period_ps)),
                applications=[dict(channel=c, retval=reads[i][2] if i < len(reads) else None,
                                   wire_frames=group) for i, ((t, c), group) in enumerate(zip(marks, groups))],
                checks=checks)


if __name__ == "__main__":
    import sys
    verdict = audit(Path(sys.argv[1]))
    print(json.dumps(verdict, indent=2))
    sys.exit(0 if verdict["execution_pass"] else 1)
