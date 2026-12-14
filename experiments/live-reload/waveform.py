# SPDX-License-Identifier: Apache-2.0
"""Draw the 20 µs around the first STOP command from offset-zero samples."""
from pathlib import Path
import sys
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
BEGIN = 584 * 50
END = 604 * 50
LINES = [("I²C data", 0), ("Marker", 4), ("SPI reply", 3), ("UART", 7)]


def traces(path):
    with ZipFile(path) as z:
        raw = z.read("rtl/start-0000.bin")
        control = z.read("rtl/control.bin")
    if len(raw) != 448200 or any((a ^ b) & 0xFC for a, b in zip(raw, control, strict=True)):
        raise ValueError("peer mismatch")
    for name, pin in LINES:
        # x is in microseconds from 584 us. Sample k is taken at
        # (k+1/2)*20 ns. Pin 3 floats after the reply ends.
        points = []
        for k in range(BEGIN, END):
            level = (raw[2 * k] >> pin) & 1
            if pin == 3 and not (raw[2 * k + 1] & 8):
                level = None
            if not points or level != points[-1][1]:
                points.append((0 if not points else (k - BEGIN + 0.5) / 50, level))
        yield name, points


def svg(path):
    print(
        """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 930 280" role="img" aria-labelledby="title desc">
<title id="title">Engine 0 reload during an SPI reply</title>
<desc id="desc">Clock samples at offset zero. I²C data rises for STOP. At 591.2 microseconds the first reload begins. The marker, SPI reply and UART match the control. Dashes show a released output.</desc>
<rect width="930" height="280" fill="#fff"/>
<g font-family="Arial, sans-serif" font-size="17" fill="#17252d">
<rect x="413.6" y="38" width="486.4" height="172" fill="#e6f0f8"/>
<path d="M413.6 32V210" stroke="#24557a" stroke-width="2"/>
<text x="424" y="26" fill="#24557a" font-weight="bold">Engine 0 reload begins at 591.2 µs</text>
<text x="224" y="26" text-anchor="middle">I²C STOP</text>
<path d="M224 32V50" stroke="#17252d"/>
<text x="520" y="267" text-anchor="middle">Time from start of capture (µs)</text>"""
    )
    for t in range(0, 21, 4):
        x = 140 + 38 * t
        print(
            f'<path d="M{x} 38V210" stroke="#cbd6dc"/><text x="{x}" y="234" text-anchor="middle">{584+t}</text>'
        )
    for lane, (name, points) in enumerate(traces(path)):
        y = 60 + 42 * lane
        print(f'<text x="124" y="{y+6}" text-anchor="end">{lane}   {name}</text>')
        d = ""
        for i, (t, level) in enumerate(points):
            x = 140 + 38 * t
            if level is None:
                print(
                    f'<path d="M{x:.2f} {y}H900" stroke="#506570" stroke-width="2" stroke-dasharray="6 5"/>'
                )
                break
            h = y + 11 - 22 * level
            d += f"H{x:.2f}V{h}" if i else f"M140 {h}"
        else:
            d += "H900"
        print(f'<path d="{d}" fill="none" stroke="#17252d" stroke-width="2.4"/>')
    print("</g></svg>")


if __name__ == "__main__":
    svg(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "captures.zip")
