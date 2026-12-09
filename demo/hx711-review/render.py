#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Render the captured HX711 comparison as a single, 60-second GIF."""

import argparse
from functools import lru_cache
import json
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


SIZE = (1120, 820)
INK = "#172735"
MUTED = "#506371"
BACKGROUND = "#F4F7F9"
BORDER = "#D7E1E7"
CLOCK = "#395B74"
GOOD = "#07685D"
FAULT = "#A03721"
GOOD_FILL = "#E2F2EF"
FAULT_FILL = "#FCEDE6"

# These dwell times are presentation time. Each plotted axis uses capture time.
SCENES = (
    (5, 4, "Two boots, one driver. See how a successful read can carry the wrong data."),
    (4, 1, "In frame 1, both boots report the same correct A reading."),
    (4, 2, "In frame 2, Linux returns the second A reading. Both alarms stay low."),
    (7, 3, "Linux discards frame 3 while switching from A to B."),
    (9, 4, "Linux reports frame 4 as B. The stale firmware sends A’s value and the alarm pulses."),
    (9, 5, "The next B read succeeds with the same wrong value. The alarm pulses again."),
    (9, 6, "Linux discards frame 6 while switching back to A. The alarm still pulses."),
    (4, 7, "Frame 7 delivers the expected A reading in both boots. The alarm is low."),
    (9, 4, "Two wrong readings and one discarded conversion all raised an alarm."),
)


def validate(evidence):
    """Reject a changed comparison that would make the narration inaccurate."""
    nominal, stale = (evidence["runs"][name] for name in ("nominal", "stale"))
    start, stop = evidence["window_us"]
    for rows in (nominal, stale):
        if [row["frame"] for row in rows] != list(range(1, 8)):
            raise ValueError("Expected seven conversions in captured order")
        for row in rows:
            for key in ("clock", "dout", "alarm"):
                points = row[key]
                times = [time for time, _ in points]
                if (not times or times[0] != start or times[-1] != stop
                        or times != sorted(set(times))
                        or any(level not in (0, 1) for _, level in points)):
                    raise ValueError(f"Invalid {key} trace for frame {row['frame']}")
    expected_reads = [1, 2, None, 3, 4, None, 5]
    for rows in (nominal, stale):
        if [row["linux_read"] for row in rows] != expected_reads:
            raise ValueError("Unexpected Linux read/discard positions")
    if any(row["alarm_us"] for row in nominal) or [
        row["frame"] for row in stale if row["alarm_us"]
    ] != [4, 5, 6]:
        raise ValueError("Unexpected alarm comparison")
    if [row["frame"] for row, fault in zip(nominal, stale)
        if row["linux_value"] != fault["linux_value"]] != [4, 5]:
        raise ValueError("Unexpected Linux reading comparison")


def plot_pin(draw, points, left, right, y, window, color):
    """Use orthogonal steps at the actual transition positions."""
    start, stop = window

    def position(time, level):
        return (round(left + (time - start) / (stop - start) * (right - left)), y - 16 * level)

    x, old_y = position(*points[0])
    path = [(x, old_y)]
    for time, level in points[1:]:
        x, new_y = position(time, level)
        path.extend(((x, old_y), (x, new_y)))
        old_y = new_y
    draw.line(path, fill=color, width=3)


def draw_panel(draw, label, rows, x, w, active, window, color, selected_fill, write):
    draw.rounded_rectangle((x, 139, x + w, 728), radius=16, fill="#FFFFFF", outline=BORDER, width=2)
    draw.rounded_rectangle((x + 18, 157, x + 25, 191), radius=3, fill=color)
    write(x + 37, 155, label, 32, bold=True)
    count = sum(len(row["alarm_us"]) for row in rows)
    write(x + 20, 204, f"5 Linux reads  ·  {count} alarm pulses", 19, muted=True)

    columns = (20, 103, 205, 411)
    for offset, title in zip(columns, ("Frame", "Channel", "Linux raw code", "Alarm")):
        write(x + offset, 245, title, 17, bold=True, muted=True)
    draw.line((x + 20, 268, x + w - 20, 268), fill=BORDER, width=2)

    for row in rows:
        frame = row["frame"]
        y = 273 + (frame - 1) * 34
        alarm = bool(row["alarm_us"])
        selected = frame == active
        if alarm or selected:
            draw.rounded_rectangle((x + 11, y, x + w - 11, y + 31), radius=5,
                                   fill=selected_fill if selected else "#FFF5EF")
        if selected:
            draw.rounded_rectangle((x + 11, y + 3, x + 15, y + 28), radius=2, fill=color)
        channel = row["channel"]
        if row["linux_read"] is None:
            channel += f" → {row['next_channel']}"
            code = "Discarded"
        else:
            code = f"Read {row['linux_read']}  ·  {row['linux_value']:,}"
        write(x + columns[0], y + 5, str(frame), 19, bold=selected)
        write(x + columns[1], y + 5, channel, 19)
        write(x + columns[2], y + 5, code, 19, bold=alarm, color=FAULT if alarm else INK)
        write(x + columns[3], y + 5, "Pulse" if alarm else "Low", 19, bold=alarm,
              color=FAULT if alarm else MUTED)

    row = rows[active - 1]
    draw.line((x + 20, 522, x + w - 20, 522), fill=BORDER, width=2)
    write(x + 20, 535, f"Frame {active} · captured pins", 22, bold=True)
    write(x + w - 20, 536, f"0x{row['wire_hex'].upper()}", 19, muted=True, anchor="ra")
    left, right = x + 113, x + w - 22
    start, stop = window
    for time in range(math.ceil(start / 2) * 2, math.floor(stop) + 1, 2):
        px = round(left + (time - start) / (stop - start) * (right - left))
        draw.line((px, 568, px, 666), fill="#B2C2CB" if time == 0 else "#E0E7ED")
        write(px, 674, str(time), 15, muted=True, anchor="ma")
    for key, name, y in (("clock", "Clock", 592), ("dout", "DOUT", 627), ("alarm", "Alarm", 662)):
        write(x + 20, y - 16, name, 18, bold=key == "alarm", muted=key != "alarm")
        draw.line((left, y, right, y), fill=BORDER)
        plot_pin(draw, row[key], left, right, y, window, color if key == "alarm" else CLOCK)
    write(left, 700, "µs from the 24th clock rise", 17, muted=True)
    if row["alarm_us"]:
        start_alarm, stop_alarm = row["alarm_us"][0]
        write(right, 700, f"{stop_alarm - start_alarm:.3f} µs high", 17, bold=True, color=FAULT, anchor="ra")


def render(evidence, output, font_path, bold_path):
    validate(evidence)

    @lru_cache(maxsize=None)
    def font(size, bold):
        path = (bold_path or font_path) if bold else font_path
        return ImageFont.truetype(str(path), size) if path else ImageFont.load_default(size=size)

    # Pillow's built-in face omits these glyphs.
    fallback_symbols = str.maketrans({"×": "x", "→": "to", "µ": "u"})
    frames = []
    elapsed = 0
    for index, (duration, active, note) in enumerate(SCENES):
        image = Image.new("RGB", SIZE, BACKGROUND)
        draw = ImageDraw.Draw(image)

        def write(x, y, label, size, *, bold=False, muted=False, color=INK, anchor="la"):
            if not (font_path or (bold and bold_path)):
                label = label.translate(fallback_symbols)
            draw.text((x, y), label, font=font(size, bold), fill=MUTED if muted else color, anchor=anchor)

        write(32, 20, "BUSCRAFT  /  HX711 REPLAY", 20, bold=True, color=GOOD)
        write(32, 45, "Same driver, different data", 47, bold=True)
        write(32, 101, "Two Linux boots on Build 7  ·  50 MHz  ·  8×4 Tiny Tapeout tiles", 22, muted=True)
        stage = f"0:{elapsed:02d} / 1:00" if index < len(SCENES) - 1 else "Replay summary"
        write(1088, 104, stage, 20, muted=True, anchor="ra")
        draw_panel(draw, "Correct firmware", evidence["runs"]["nominal"], 32, 519, active,
                   evidence["window_us"], GOOD, GOOD_FILL, write)
        draw_panel(draw, "Stale firmware", evidence["runs"]["stale"], 569, 519, active,
                   evidence["window_us"], FAULT, FAULT_FILL, write)
        write(32, 746, note, 23, bold=True)
        write(32, 784, "Matched by conversion number  ·  Functional gate simulation  ·  Alarm on UIO4", 17, muted=True)
        frames.append(image)
        elapsed += duration

    # The first frame contains the colors shared by the comparison panels.
    palette = frames[0].quantize(colors=128)
    images = [image.quantize(palette=palette, dither=Image.Dither.NONE) for image in frames]
    output.parent.mkdir(parents=True, exist_ok=True)
    images[0].save(output, format="GIF", save_all=True, append_images=images[1:],
                   duration=[seconds * 1000 for seconds, _, _ in SCENES], optimize=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path, help="JSON produced by evidence.py")
    parser.add_argument("output", type=Path)
    parser.add_argument("--font", help="optional regular font file")
    parser.add_argument("--bold-font", help="optional bold font file")
    args = parser.parse_args()
    render(json.loads(args.evidence.read_text()), args.output, args.font, args.bold_font)


if __name__ == "__main__":
    main()
