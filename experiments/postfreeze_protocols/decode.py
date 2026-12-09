#!/usr/bin/env python3
"""Independent pin-capture decoders for the predeclared post-freeze experiments.

Only the CSV pin observations and the published wire contracts enter these
decoders.  They import neither the firmware generators nor any DUT model.
All reported timestamps and timing extrema are integer picoseconds.
"""

from __future__ import annotations

import argparse
import bisect
import csv
import json
from pathlib import Path


US_PS = 1_000_000
COLUMNS = ("time_ps", "external", "out", "oe", "pins", "active", "done")


def _issue(result, code, message, **detail):
    if code not in result["errors"]:
        result["errors"].append(code)
    result["issues"].append(dict(code=code, message=message, **detail))


def _extrema(values):
    return {
        "count": len(values),
        "min_ps": min(values) if values else None,
        "max_ps": max(values) if values else None,
    }


def _read(path, protocol):
    result = {
        "protocol": protocol,
        "capture": str(path),
        "time_unit": "ps",
        "errors": [],
        "issues": [],
        "metrics": {},
    }
    rows = []
    try:
        with Path(path).open(newline="") as stream:
            reader = csv.DictReader(stream)
            missing = sorted(set(COLUMNS) - set(reader.fieldnames or []))
            if missing:
                _issue(result, "capture_schema", "Missing CSV columns", missing=missing)
                return [], result
            previous_time = None
            active_finished = False
            seen_active = False
            for line, record in enumerate(reader, 2):
                try:
                    row = {key: int(record[key], 10) for key in COLUMNS}
                except (ValueError, TypeError, KeyError) as exc:
                    _issue(result, "capture_value", "Noninteger CSV value", line=line, detail=str(exc))
                    continue
                if row["time_ps"] < 0 or (
                    previous_time is not None and row["time_ps"] < previous_time
                ):
                    _issue(result, "capture_time", "Timestamps must be nonnegative and nondecreasing", line=line)
                previous_time = row["time_ps"]
                if any(not 0 <= row[key] <= 255 for key in ("external", "out", "oe", "pins")):
                    _issue(result, "capture_value", "Bus value is outside 0..255", line=line)
                    continue
                if row["active"] not in (0, 1) or row["done"] not in (0, 1):
                    _issue(result, "capture_value", "active and done must be 0 or 1", line=line)
                    continue
                if not row["active"]:
                    if seen_active:
                        active_finished = True
                    continue
                if active_finished:
                    _issue(result, "active_segments", "Capture has more than one active segment", line=line)
                seen_active = True
                rows.append(row)
    except (OSError, csv.Error) as exc:
        _issue(result, "capture_read", "Cannot read capture", detail=str(exc))
    result["active_rows"] = len(rows)
    if not rows:
        _issue(result, "empty_capture", "No active pin observations")
        return rows, result
    result["active_start_ps"] = rows[0]["time_ps"]
    result["active_end_ps"] = rows[-1]["time_ps"]
    result["metrics"]["active_duration"] = _extrema([rows[-1]["time_ps"] - rows[0]["time_ps"]])
    bad_resolution, driven_high, other_driven = [], [], []
    for row in rows:
        expected = row["external"] & (~row["oe"] | row["out"]) & 255
        if row["pins"] != expected:
            bad_resolution.append(row["time_ps"])
        if row["oe"] & row["out"] & 3:
            driven_high.append(row["time_ps"])
        if row["oe"] & 252:
            other_driven.append(row["time_ps"])
    for code, times, message in (
        ("pin_resolution", bad_resolution, "pins differs from external & (~oe | out) & 255"),
        ("driven_high", driven_high, "Protocol outputs must drive low or release"),
        ("other_driven", other_driven, "Output enable asserted outside protocol bits 0 and 1"),
    ):
        if times:
            _issue(result, code, message, count=len(times), first_time_ps=times[0])
    result["final_idle"] = rows[-1]["pins"] & 3 == 3
    result["final_released"] = rows[-1]["oe"] & 3 == 0
    if not result["final_idle"]:
        _issue(result, "final_idle", "Protocol pins did not finish high")
    if not result["final_released"]:
        _issue(result, "final_release", "Protocol outputs were not released at capture end")
    return rows, result


def _finish(result):
    result["valid"] = not result["errors"]
    return result


def _timing(result, values, minimum, maximum, code, message):
    bad = [value for value in values if not minimum <= value <= maximum]
    if bad:
        _issue(result, code, message, count=len(bad), min_ps=min(bad), max_ps=max(bad),
               accepted_min_ps=minimum, accepted_max_ps=maximum)
    return not bad


def decode_ps2(path):
    """Decode one bounded PS/2 device-to-host byte from active pin events."""
    rows, result = _read(path, "ps2_device_to_host")
    result.update(bits=[], bit_string="", byte=None, byte_hex=None)
    if not rows:
        return _finish(result)
    # Initial host inhibition precedes Data's start transition.  It must not be
    # misclassified as a keyboard-generated clock pulse or data sample.
    start_index = next((index for index in range(1, len(rows))
                        if rows[index - 1]["pins"] & 2 and not rows[index]["pins"] & 2), None)
    if start_index is None:
        _issue(result, "start", "No Data falling transition for the start bit")
        return _finish(result)
    start_time = rows[start_index]["time_ps"]
    result["data_start_ps"] = start_time
    if not rows[start_index]["pins"] & 1:
        _issue(result, "start_setup", "Data start transition occurred while Clock was low")
    high_start = rows[0]["time_ps"] if rows[0]["pins"] & 3 == 3 else None
    for index in range(1, start_index):
        previous, row = rows[index - 1], rows[index]
        if row["pins"] & 3 == 3:
            if previous["pins"] & 3 != 3:
                high_start = row["time_ps"]
        else:
            high_start = None
    idle_high = start_time - high_start if high_start is not None else 0
    result["metrics"]["preframe_both_high"] = _extrema([idle_high])
    if idle_high < 50 * US_PS:
        _issue(result, "preframe_idle", "Both lines were not high for at least 50 us before start", measured_ps=idle_high)

    falls, rises, bits = [], [], []
    low_widths, high_widths = [], []
    low_start = None
    high_since = None
    for index in range(start_index + 1, len(rows)):
        previous, row = rows[index - 1], rows[index]
        before, after = previous["pins"] & 1, row["pins"] & 1
        time = row["time_ps"]
        if before and not after:
            if falls and high_since is not None:
                high_widths.append(time - high_since)
            falls.append(time)
            bits.append((row["pins"] >> 1) & 1)
            low_start = time
        elif not before and after:
            rises.append(time)
            if low_start is not None:
                low_widths.append(time - low_start)
                low_start = None
            high_since = time
    result.update(bits=bits, bit_string="".join(str(bit) for bit in bits),
                  clock_falling_ps=falls, clock_rising_ps=rises, bit_count=len(bits))
    if len(bits) != 11:
        _issue(result, "frame_bit_count", "Expected exactly 11 Clock falling-edge samples", actual=len(bits), expected=11)
    if bits:
        result["start_bit"] = bits[0]
        if bits[0] != 0:
            _issue(result, "start", "Start bit is not zero")
    if len(bits) >= 9:
        value = sum(bit << index for index, bit in enumerate(bits[1:9]))
        result.update(byte=value, byte_hex=f"{value:02X}")
    if len(bits) >= 10:
        result["parity_bit"] = bits[9]
        result["odd_parity"] = sum(bits[1:10]) % 2 == 1
        if not result["odd_parity"]:
            _issue(result, "parity", "Data and parity do not have odd parity")
    if len(bits) >= 11:
        result["stop_bit"] = bits[10]
        if bits[10] != 1:
            _issue(result, "stop", "Stop bit is not one")
    if low_start is not None:
        _issue(result, "clock_incomplete_low", "Final Clock low pulse has no rising edge", start_ps=low_start)
    if falls:
        setup = falls[0] - start_time
        result["metrics"]["initial_data_setup"] = _extrema([setup])
        _timing(result, [setup], 5 * US_PS, 25 * US_PS, "start_setup",
                "Initial Data setup must be 5-25 us")
    result["metrics"]["clock_low"] = _extrema(low_widths)
    result["metrics"]["clock_high"] = _extrema(high_widths)
    _timing(result, low_widths, 30 * US_PS, 50 * US_PS, "clock_low_timing", "Clock low half must be 30-50 us")
    _timing(result, high_widths, 30 * US_PS, 50 * US_PS, "clock_high_timing", "Clock high half must be 30-50 us")

    after_rise, before_fall = [], []
    data_change_times = []
    if falls:
        # A final release after the stop sample is idle cleanup, not another
        # in-frame data bit.  Unchanged bit values require no transition.
        for index in range(start_index + 1, len(rows)):
            previous, row = rows[index - 1], rows[index]
            time = row["time_ps"]
            if time >= falls[-1] or not (previous["pins"] ^ row["pins"]) & 2:
                continue
            data_change_times.append(time)
            if not (previous["pins"] & 1 and row["pins"] & 1):
                _issue(result, "data_change_clock_low", "In-frame Data changed outside Clock high", time_ps=time)
            previous_rise_index = bisect.bisect_right(rises, time) - 1
            next_fall_index = bisect.bisect_left(falls, time)
            if previous_rise_index >= 0:
                after_rise.append(time - rises[previous_rise_index])
            else:
                _issue(result, "data_change_timing", "In-frame Data changed before a preceding Clock rise", time_ps=time)
            if next_fall_index < len(falls):
                before_fall.append(falls[next_fall_index] - time)
    result["data_change_ps"] = data_change_times
    result["metrics"]["data_change_after_clock_rise"] = _extrema(after_rise)
    result["metrics"]["data_change_before_clock_fall"] = _extrema(before_fall)
    if any(value < 5 * US_PS for value in after_rise + before_fall):
        _issue(result, "data_change_timing", "In-frame Data must change at least 5 us after rise and before fall")
    return _finish(result)


def decode_wiegand(path):
    """Decode one 26-bit H10301 credential from active D0/D1 pin events."""
    rows, result = _read(path, "wiegand26_reader_to_panel")
    result.update(bits=[], bit_string="", facility=None, credential_id=None)
    if not rows:
        return _finish(result)
    lows = [None, None]
    pulses = []
    fall_events = {}
    overlap = []
    if rows[0]["pins"] & 3 != 3:
        _issue(result, "initial_idle", "Wiegand capture did not begin with both lines high")
    for row in rows:
        if row["pins"] & 3 == 0:
            overlap.append(row["time_ps"])
    for previous, row in zip(rows, rows[1:]):
        time = row["time_ps"]
        for line in (0, 1):
            mask = 1 << line
            before, after = previous["pins"] & mask, row["pins"] & mask
            if before and not after:
                lows[line] = time
                fall_events.setdefault(time, []).append(line)
            elif not before and after and lows[line] is not None:
                pulses.append(dict(line=line, start_ps=lows[line], end_ps=time,
                                   width_ps=time - lows[line]))
                lows[line] = None
    if overlap:
        _issue(result, "simultaneous_low", "D0 and D1 were low together", count=len(overlap), first_time_ps=overlap[0])
    for line, start in enumerate(lows):
        if start is not None:
            _issue(result, "pulse_incomplete", "Low pulse has no release", line=line, start_ps=start)
            pulses.append(dict(line=line, start_ps=start, end_ps=None, width_ps=None))
    pulses.sort(key=lambda pulse: (pulse["start_ps"], pulse["line"]))
    onsets = sorted(fall_events)
    bits = [lines[0] if len(lines) == 1 else None for _, lines in sorted(fall_events.items())]
    result.update(pulses=pulses, pulse_count=len(pulses), bit_event_count=len(bits), bits=bits,
                  bit_string="".join("?" if bit is None else str(bit) for bit in bits),
                  pulse_onset_ps=onsets)
    if len(pulses) != 26:
        _issue(result, "pulse_count", "Expected exactly 26 nonoverlapping pulses", actual=len(pulses), expected=26)
    if len(bits) != 26:
        _issue(result, "frame_bit_count", "Expected exactly 26 bit events", actual=len(bits), expected=26)
    if len(bits) == 26 and all(bit in (0, 1) for bit in bits):
        result["leading_parity_even"] = sum(bits[:13]) % 2 == 0
        result["trailing_parity_odd"] = sum(bits[13:]) % 2 == 1
        if not result["leading_parity_even"]:
            _issue(result, "leading_parity", "Leading half does not have even parity")
        if not result["trailing_parity_odd"]:
            _issue(result, "trailing_parity", "Trailing half does not have odd parity")
        result["facility"] = int("".join(str(bit) for bit in bits[1:9]), 2)
        result["credential_id"] = int("".join(str(bit) for bit in bits[9:25]), 2)
        result["payload_hex"] = f"{result['facility']:02X}{result['credential_id']:04X}"
    widths = [pulse["width_ps"] for pulse in pulses if pulse["width_ps"] is not None]
    intervals = [right - left for left, right in zip(onsets, onsets[1:])]
    gaps = []
    for left, right in zip(pulses, pulses[1:]):
        if left["end_ps"] is not None:
            gaps.append(right["start_ps"] - left["end_ps"])
    result["metrics"]["pulse_low"] = _extrema(widths)
    result["metrics"]["falling_edge_interval"] = _extrema(intervals)
    result["metrics"]["high_gap"] = _extrema(gaps)
    nominal_width = _timing(result, widths, 45 * US_PS, 55 * US_PS, "pulse_width_timing", "Nominal low pulse must be 45-55 us")
    nominal_interval = _timing(result, intervals, 1900 * US_PS, 2100 * US_PS, "pulse_interval_timing", "Nominal onset interval must be 1900-2100 us")
    broad_width = _timing(result, widths, 20 * US_PS, 100 * US_PS, "guideline_pulse_width", "Published guideline low pulse must be 20-100 us")
    broad_interval = _timing(result, intervals, 200 * US_PS, 20_000 * US_PS, "guideline_pulse_interval", "Published guideline onset interval must be 200 us-20 ms")
    result["nominal_timing_ok"] = bool(widths and intervals) and nominal_width and nominal_interval
    result["guideline_timing_ok"] = bool(widths and intervals) and broad_width and broad_interval
    return _finish(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("protocol", choices=("ps2", "wiegand"))
    parser.add_argument("capture", type=Path)
    args = parser.parse_args()
    result = (decode_ps2 if args.protocol == "ps2" else decode_wiegand)(args.capture)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
