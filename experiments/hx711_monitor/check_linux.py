#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the second engine's alarm against the actual wire frames and Linux reads."""
import argparse
import csv
import hashlib
import io
import json
import sys
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.hx711_linux.audit import audit
from experiments.hx711_monitor.archived_capture import verify_archived_folder
from experiments.hx711_monitor.firmware import monitor_program
from tools.check_buscraft_build import verify as verify_build


def require(condition, message):
    if not condition:
        raise ValueError(message)


def rows(folder, name):
    with (folder / name).open(newline="") as f:
        return list(csv.DictReader(f))


def bus_transitions(pins):
    """Ignore transitions on unrelated pins and the absolute loader completion time."""
    origin = int(pins[0]["time_ps"])
    trace = []
    previous = None
    for row in pins:
        state = (row["sck"], row["dout"], int(row["oe"], 16) & 3)
        if state != previous:
            trace.append((int(row["time_ps"]) - origin, *state))
            previous = state
    return trace


def gpio_trace(gpio):
    origin = int(gpio[0]["time_ps"])
    return [(int(r["time_ps"]) - origin, r["request"], int(r["cycles"]),
             r["sck"], r["dout"], r["reply"]) for r in gpio]


def signal_changes(samples):
    """Keep the initial sample and the time of each change in level."""
    changes = []
    for time_ps, level in samples:
        if not changes or level != changes[-1][1]:
            changes.append((time_ps, level))
    return changes


def check_capture(pins, alarm, falls, end_time_ps, archived):
    require(alarm, "empty alarm capture")
    if not archived:
        require(len(alarm) >= 2 and alarm[-1].get("event") == "end",
                "missing final alarm capture end marker")
        require(all(row.get("event") == "sample" for row in alarm[:-1]),
                "unexpected event before alarm capture end marker")
        end = alarm[-1]
        require(falls and int(end["time_ps"]) > falls[-1], "alarm capture ends before final frame completes")
        require(int(end["time_ps"]) == end_time_ps, "alarm capture end differs from final GPIO timestamp")
        require(all(end[k] == alarm[-2][k] for k in ("alarm", "oe", "pins")),
                "alarm capture end snapshot differs from last sample")
    times = [int(row["time_ps"]) for row in alarm]
    require(all(a <= b for a, b in zip(times, times[1:])), "unordered alarm capture")
    # Both loggers see DOUT. A surviving end marker cannot vouch for missing samples.
    alarm_dout = signal_changes((t, (int(row["pins"], 16) >> 1) & 1) for t, row in zip(times, alarm))
    bus_dout = signal_changes((int(row["time_ps"]), int(row["dout"])) for row in pins)
    require(alarm_dout == bus_dout, "alarm capture DOUT changes differ from bus trace")


def check_alarm(pins, alarm, verdict, enabled, *, end_time_ps, archived=False):
    # The existing Linux checker decodes all payloads and marks which frame reached
    # each application read. Independently use each decoded word as the alarm oracle.
    frames = []
    for read_number, app in enumerate(verdict["applications"], 1):
        for pos, frame in enumerate(app["wire_frames"]):
            frames.append((read_number, pos == len(app["wire_frames"]) - 1, frame))
    require(len(frames) == 7, "expected seven physical frames")
    falls = [int(b["time_ps"]) for a, b in zip(pins, pins[1:])
             if (a["sck"], b["sck"]) == ("1", "0")]
    check_capture(pins, alarm, falls, end_time_ps, archived)
    expected_oe = 0x12 if enabled else 0x02
    changes = []
    previous = "0"
    require(alarm and alarm[0]["alarm"] == "0", "alarm must start low")
    require(int(alarm[0]["time_ps"]) == int(pins[0]["time_ps"]), "alarm capture start")
    for row in alarm:
        require(int(row["oe"], 16) == expected_oe, "unexpected output ownership")
        level = row["alarm"]
        require(level in ("0", "1"), "unknown alarm pin")
        if enabled:
            require(int(level) == ((int(row["pins"], 16) >> 4) & 1), "alarm disagrees with UIO4")
        if level != previous:
            changes.append((int(row["time_ps"]), level))
            previous = level
    require(previous == "0", "alarm did not return low")
    rises = [t for t, level in changes if level == "1"]
    clears = [t for t, level in changes if level == "0"]
    flagged, delivered, discarded = [], [], []
    consumed = 0
    for index, (read_number, used, f) in enumerate(frames, 1):
        edges = falls[consumed:consumed + f["pulse_count"]]
        consumed += f["pulse_count"]
        require(len(edges) >= 25, "incomplete frame")
        expected_word = {"a": "123456", "b": "e1c387"}[f["source_channel"]]
        mismatch = f["wire_hex"] != expected_word
        # Require a pulse on this frame while the read is still in progress.
        matches = [t for t in rises if edges[23] <= t < edges[24]]
        require(len(matches) == int(enabled and mismatch), f"wrong alarm on wire frame {index}")
        if matches:
            require(rises[len(flagged)] == matches[0], "out-of-window alarm")
            clear = clears[len(flagged)]
            require(matches[0] < clear, "invalid pulse width")
            if index < len(frames):
                require(clear < frames[index][2]["first_rise_ps"], "alarm merged successive frames")
            flagged.append(index)
            if used:
                delivered.append(read_number)
            else:
                discarded.append(index)
    require(consumed == len(falls) and len(flagged) == len(rises), "extra clock or alarm")
    return {"alarmed_wire_frames": flagged, "pulse_width_ps": [end - start for start, end in zip(rises, clears)],
            "alarmed_application_reads": delivered,
            "alarmed_discarded_wire_frames": discarded}


def check_pair(folder, profile, reference, build, *, archived=False):
    runs = {}
    reference_run = json.loads(reference.read(f"primary/{profile}/run.json"))
    monitor_image = "".join(f"{w:04x}\n" for w in monitor_program().words).encode()
    for mode in ("off", "on"):
        case = folder / f"{profile}-{mode}"
        verdict = audit(case)
        cfg = json.loads((case / "run.json").read_text())
        require(cfg["profile"] == profile and verdict["execution_pass"], f"Linux audit: {case.name}")
        require(cfg["monitor_enabled"] is (mode == "on") and
                cfg["implementation"] == "released build-4 RTL, functional simulation", "wrong configuration")
        for field in ("driver_sha256", "image_sha256", "fixture_sha256", "clock_ns", "half_cycles", "poll_cycles",
                      "firmware_sha256", "fast_conversion", "prepared"):
            require(cfg[field] == reference_run[field], f"{case.name}: differs from released {field}")
        require(all(cfg["source_sha256"][name] == sha for name, sha in build["source_sha256"].items()
                    if name.startswith("src/") and name.endswith(".v")), "unqualified RTL")
        require((case / "firmware.hex").read_bytes() == reference.read(f"primary/{profile}/firmware.hex"),
                "sensor firmware differs from release")
        require((case / "monitor.hex").read_bytes() == monitor_image and
                cfg["monitor_sha256"] == hashlib.sha256(monitor_image).hexdigest(), "wrong checker firmware")
        pins = rows(case, "pins.csv")
        gpio = rows(case, "gpio.csv")
        expected = [9581654, 9581654, 6407047, 6407047, 9581654] if profile == "nominal" else [9581654] * 5
        require(verdict["actual_app_codes"] == expected, "wrong application readings")
        result = check_alarm(pins, rows(case, "alarm.csv"), verdict, mode == "on",
                             end_time_ps=int(gpio[-1]["time_ps"]), archived=archived)
        require(result["alarmed_application_reads"] == ([3, 4] if mode == "on" and profile == "stale" else []),
                "alarm disagrees with returned samples")
        runs[mode] = {**result, "application_codes": verdict["actual_app_codes"]}
    off, on = (folder / f"{profile}-{mode}" for mode in ("off", "on"))
    for name in ("pins.csv", "gpio.csv"):
        require((off / name).read_bytes() == (on / name).read_bytes(), f"{profile}: {name} changed")
    def released(name):
        with reference.open(f"primary/{profile}/{name}") as f:
            return list(csv.DictReader(io.TextIOWrapper(f, encoding="utf-8")))
    reference_gpio = gpio_trace(released("gpio.csv"))
    reference_bus = bus_transitions(released("pins.csv"))
    # The release used functional routed cells. Extra loader commands move the
    # absolute start time of this experiment, but not any relative bus edge.
    require(gpio_trace(gpio) == reference_gpio, f"{profile}: GPIO differs from the qualified release")
    require(bus_transitions(pins) == reference_bus, f"{profile}: sensor pins differ from the qualified release")
    return {"runs": runs, "identical_bus_states_and_transition_times": len(reference_bus),
            "identical_gpio_exchanges": len(reference_gpio)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--archived", action="store_true", help="verify the original pinned monitor recordings")
    args = parser.parse_args()
    if args.archived:
        verify_archived_folder(args.captures, "linux")
    build = verify_build()
    with ZipFile(ROOT / "experiments/hx711_linux/routed-recordings.zip") as ref:
        result = {p: check_pair(args.captures, p, ref, build, archived=args.archived) for p in ("nominal", "stale")}
    text = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.write_text(text)
    print(text, end="")


if __name__ == "__main__":
    main()
