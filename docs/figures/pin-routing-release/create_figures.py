#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Draw source-grounded Buscraft figures; copy the qualified layout unchanged.

The four diagrams are explanations, not measurement or assembly evidence.
The fifth figure is the physical flow's authentic, unmodified PNG render.
Run from any directory; --output may select a separate document staging folder.
"""
from pathlib import Path
import argparse
import hashlib
import json
import shutil
import subprocess

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import Rectangle, FancyArrowPatch

ROOT = Path(__file__).resolve().parents[3]
for face in ("Arial.ttf", "Arial Bold.ttf"):
    path = Path("/System/Library/Fonts/Supplemental") / face
    if path.exists():
        font_manager.fontManager.addfont(str(path))
plt.rcParams.update({"font.family": "Arial", "font.size": 10,
                     "svg.fonttype": "none", "svg.hashsalt": "flex-v3-release",
                     "pdf.fonttype": 42})
INK, GRAY, RULE, BLUE = "#172126", "#596267", "#A5ABB0", "#2257A5"
OUT = Path(__file__).resolve().parent


def canvas(height):
    fig = plt.figure(figsize=(6.5, height), dpi=200)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 6.5)
    ax.set_ylim(height, 0)
    ax.axis("off")
    return fig, ax


def text(ax, x, y, label, size=10, color=INK, bold=False, ha="left", **kw):
    return ax.text(x, y, label, fontsize=size, color=color,
                   fontweight="bold" if bold else "normal", ha=ha,
                   va="center", linespacing=1.12, zorder=10, **kw)


def box(ax, x, y, width, height, color=INK, lw=.8):
    ax.add_patch(Rectangle((x, y), width, height, facecolor="white",
                           edgecolor=color, lw=lw, zorder=3))


def line(ax, points, color=INK, dash=False, lw=.85):
    ax.plot([p[0] for p in points], [p[1] for p in points], color=color,
            lw=lw, ls=(0, (3, 2)) if dash else "-", zorder=2)


def arrow(ax, points, color=INK, both=False, dash=False):
    if len(points) > 2:
        line(ax, points[:-1], color, dash)
    ax.add_patch(FancyArrowPatch(points[-2], points[-1],
                 arrowstyle="<->" if both else "-|>", mutation_scale=9,
                 shrinkA=0, shrinkB=0, lw=.85, color=color,
                 linestyle=(0, (3, 2)) if dash else "-", zorder=5))


def dot(ax, x, y):
    ax.plot(x, y, "o", ms=2.7, color=BLUE, zorder=6)


def save(fig, name):
    svg = OUT / (name + ".svg")
    fig.savefig(svg, facecolor="white", metadata={"Date": None})
    # Matplotlib emits trailing spaces in SVG paths; normalize text for Git.
    svg.write_text("\n".join(row.rstrip() for row in svg.read_text().splitlines()) + "\n")
    fig.savefig(OUT / (name + ".png"), facecolor="white", dpi=200)
    plt.close(fig)


def architecture():
    fig, ax = canvas(3.95)
    text(ax, .12, .17, "Two engines, configurable pins", 12, bold=True)
    text(ax, 6.38, .17, "Buscraft", 10, GRAY, ha="right")
    box(ax, .12, .45, 6.26, .46, GRAY)
    text(ax, .25, .68, "External host", 11, bold=True)
    text(ax, 1.45, .68, "One request owner · serialized load / control / readback", 9.8, GRAY)
    ax.add_patch(Rectangle((.12, 1.15), 6.26, 2.40, fill=False,
                           edgecolor=RULE, lw=.7, zorder=0))
    text(ax, 6.20, 1.15, "ASIC · shared 20 MHz clock / reset", 9.5, GRAY, ha="right",
         bbox=dict(facecolor="white", edgecolor="none", pad=2))
    box(ax, .30, 1.80, 1.48, .94)
    text(ax, .41, 1.98, "Host transport", 10.5, bold=True)
    text(ax, .41, 2.22, "UI: framed requests", 9.2)
    text(ax, .41, 2.44, "UO: ACK / status", 9.2)
    text(ax, .41, 2.63, "3 exchanges / byte", 9, GRAY)
    arrow(ax, [(1.04, .91), (1.04, 1.80)], GRAY, both=True)
    text(ax, 1.15, 1.48, "UI / UO", 9.5, GRAY)
    for y, engine in [(1.43, 0), (2.44, 1)]:
        box(ax, 2.10, y, 2.03, .76, BLUE, 1.0)
        text(ax, 2.23, y+.18, f"Engine {engine}", 10.8, BLUE, True)
        text(ax, 2.23, y+.41, "128 × 16-bit writable words", 9.3)
        text(ax, 2.23, y+.62, "4 logical pins · P0–P3", 9.4)
        arrow(ax, [(1.78, 2.02 if engine == 0 else 2.52),
                   (1.94, 2.02 if engine == 0 else 2.52),
                   (1.94, y+.37), (2.10, y+.37)], BLUE)
        arrow(ax, [(4.13, y+.37), (4.46, y+.37)], BLUE, both=True)
    box(ax, 4.46, 1.43, 1.72, 1.77, BLUE, 1.0)
    text(ax, 4.59, 1.63, "Pin routing", 10.8, BLUE, True)
    text(ax, 4.59, 1.91, "Each logical pin:", 9.5)
    text(ax, 4.59, 2.13, "any UIO0–7", 10.3, BLUE, True)
    text(ax, 4.59, 2.44, "Inputs may be shared", 9.1)
    text(ax, 4.59, 2.76, "Writable outputs:", 9.5)
    text(ax, 4.59, 2.98, "exclusive reservations", 9.1, BLUE)
    text(ax, .31, 3.34, "Separate programs, PCs, TX/RX, pause and watchdog state.", 9.6, GRAY)
    text(ax, .12, 3.77, "Configure a stopped engine; commit atomically; read back all four routes.", 9.7, GRAY)
    save(fig, "routing-internal-architecture")


def linux_fixture():
    fig, ax = canvas(3.50)
    text(ax, .12, .16, "Complete Linux test fixture", 12, bold=True)
    text(ax, 6.38, .16, "SIMULATION", 10, GRAY, ha="right")
    arrow(ax, [(5.36, .68), (5.36, .44), (1.26, .44), (1.26, .68)])
    text(ax, 3.22, .40, "Virtual shared parent IRQ", 10, GRAY, ha="center",
         bbox=dict(facecolor="white", edgecolor="none", pad=2))
    box(ax, .12, .68, 2.28, 1.09)
    text(ax, .24, .87, "Linux / QEMU", 11.5, bold=True)
    text(ax, .24, 1.12, "Userspace GPIO events")
    text(ax, .24, 1.37, "MCP driver · regmap · mutex", 9.6)
    text(ax, .24, 1.62, "Virtual I2C adapter")
    box(ax, 2.84, 1.26, 1.10, .51, GRAY)
    text(ax, 3.39, 1.40, "Pin-level", 10, ha="center")
    text(ax, 3.39, 1.63, "I2C fixture", 10, ha="center")
    arrow(ax, [(2.40, 1.61), (2.84, 1.61)], both=True)
    text(ax, 2.62, 1.41, "RPC", 9.5, GRAY, ha="center")
    arrow(ax, [(3.94, 1.61), (4.45, 1.61)], BLUE, both=True)
    box(ax, 4.45, .68, 1.93, 1.09)
    text(ax, 4.57, .87, "MCP23017 model", 11.0, bold=True)
    text(ax, 4.57, 1.12, "Registers + IRQ effects", 9.8)
    text(ax, 4.57, 1.37, "Bounded BANK=0")
    text(ax, 5.75, 1.62, "GPA0", 10, BLUE, ha="center")
    box(ax, .12, 2.23, 2.04, .60, GRAY)
    text(ax, .24, 2.40, "Host tools", 11, bold=True)
    text(ax, .24, 2.65, "Configure · qualify · load", 9.5)
    arrow(ax, [(2.16, 2.54), (2.86, 2.54)], GRAY, dash=True)
    text(ax, 2.51, 2.29, "Loader", 9.5, GRAY, ha="center")
    box(ax, 2.86, 2.23, 3.52, .60, BLUE, 1.1)
    text(ax, 3.00, 2.40, "Selected Buscraft engine", 11.3, BLUE, True)
    text(ax, 3.00, 2.65, "128 words · explicit routes · 20 MHz core", 9.6)
    dot(ax, 4.15, 1.61)
    arrow(ax, [(4.15, 1.61), (4.15, 2.23)], BLUE)
    text(ax, 4.00, 1.98, "P0/P1: SDA/SCL", 9.8, BLUE, ha="right")
    arrow(ax, [(5.75, 2.23), (5.75, 1.77)], BLUE)
    text(ax, 5.88, 2.01, "P2", 10, BLUE)
    text(ax, .12, 3.05, "Linux matrix: engine 0, map (2, 0, 5, 3), mask 4 → event on UIO5.", 9.4, GRAY)
    text(ax, .12, 3.28, "Race sweep: engine 1, map (6, 4, 1, 7), mask 4 → event on UIO1.", 9.4, GRAY)
    save(fig, "routing-linux-fixture")


def physical_setup():
    fig, ax = canvas(4.05)
    text(ax, .12, .16, "Proposed physical signal paths", 12, bold=True)
    text(ax, 6.38, .16, "UNBUILT", 10, GRAY, ha="right")
    box(ax, .12, .49, 1.67, .48)
    text(ax, .955, .73, "Pi 4 GPIO2/3", 11, bold=True, ha="center")
    box(ax, 4.66, .49, 1.72, .48)
    text(ax, 5.52, .73, "MCP SDA/SCL", 11, bold=True, ha="center")
    arrow(ax, [(1.79, .73), (4.66, .73)], BLUE, both=True)
    text(ax, 3.23, .56, "I2C", 10, BLUE, ha="center")
    dot(ax, 3.23, .73)
    arrow(ax, [(3.23, .73), (3.23, 1.10)], BLUE)
    text(ax, 3.23, 1.26, "ASIC P0/P1 observe on UIO2/UIO0", 10, BLUE, ha="center")
    line(ax, [(.12, 1.47), (6.38, 1.47)], RULE, lw=.6)
    text(ax, .22, 1.76, "ASIC P2 · UIO5", 10.6, bold=True)
    arrow(ax, [(1.79, 1.76), (4.66, 1.76)], BLUE)
    text(ax, 3.23, 1.59, "Programmed input edge", 10, BLUE, ha="center")
    text(ax, 4.80, 1.76, "MCP GPA0", 11, bold=True)
    line(ax, [(.12, 2.01), (6.38, 2.01)], RULE, lw=.6)
    text(ax, .22, 2.24, "MCP INTA", 11, bold=True)
    text(ax, .22, 2.60, "Pi GPIO27", 11, bold=True)
    text(ax, 1.43, 2.24, "active low", 9.5, GRAY)
    box(ax, 3.03, 2.15, .75, .54)
    text(ax, 3.405, 2.42, "AND", 11, bold=True, ha="center")
    arrow(ax, [(2.23, 2.24), (2.68, 2.24), (2.68, 2.30), (3.03, 2.30)])
    arrow(ax, [(1.35, 2.60), (2.68, 2.60), (2.68, 2.54), (3.03, 2.54)])
    arrow(ax, [(3.78, 2.42), (4.66, 2.42)])
    text(ax, 4.80, 2.30, "Pi GPIO17", 11, bold=True)
    text(ax, 4.80, 2.56, "Parent IRQ", 10, GRAY)
    line(ax, [(.12, 2.85), (6.38, 2.85)], RULE, lw=.6)
    text(ax, .12, 3.06, "Before arming, configure stopped engines and verify route readback:", 9.7, bold=True)
    text(ax, .12, 3.30, "1  Peer engine 1: map (4, 5, 6, 7), mask 13 → releases UIO5 reservation.", 9.1)
    text(ax, .12, 3.53, "2  Trigger engine 0: map (2, 0, 5, 3), mask 4 → only P2 may drive.", 9.4)
    text(ax, .12, 3.83, "Board controller supplies loader, reset and continuous 20 MHz clock.", 9.7, GRAY)
    save(fig, "routing-physical-signal-paths")


def startup():
    fig, ax = canvas(4.22)
    text(ax, .12, .16, "Startup and first output test", 12, bold=True)
    text(ax, 6.38, .16, "Buscraft · UNBUILT", 9.8, GRAY, ha="right")
    text(ax, .12, .44, "Manual clock · sequence schematic, not measured timing", 10, GRAY)
    release, edges = 2.62, [3.55, 4.50, 5.45]
    text(ax, 1.79, .72, "Reset held", 10, bold=True, ha="center")
    text(ax, release, .72, "Release", 10, bold=True, ha="center")
    for edge, label in zip(edges, ["1", "2", "3 (idle)"]):
        text(ax, edge, .72, label, 10, BLUE, True, "center")
        line(ax, [(edge, .85), (edge, 1.76)], RULE, True, .6)
    text(ax, .12, 1.00, "rst_n")
    line(ax, [(1.23, 1.08), (release, 1.08), (release, .90), (6.38, .90)], BLUE, lw=1.1)
    text(ax, .12, 1.32, "CLK")
    line(ax, [(1.23, 1.43), (1.29, 1.43)], GRAY)
    box(ax, 1.29, 1.19, 1.01, .25, RULE, .65)
    text(ax, 1.795, 1.315, "10 cycles", 9.5, GRAY, ha="center")
    pts = [(2.30, 1.43)]
    for edge in edges:
        pts.extend([(edge, 1.43), (edge, 1.22), (edge+.27, 1.22), (edge+.27, 1.43)])
    pts.append((6.38, 1.43))
    line(ax, pts, BLUE, lw=1.1)
    text(ax, .12, 1.67, "REQ = 0")
    line(ax, [(1.23, 1.71), (6.38, 1.71)], BLUE, lw=1.1)
    text(ax, 1.23, 1.91, "Pico UIO enables = 0; no protocol pin is initially driven.", 9.3, GRAY)
    line(ax, [(.12, 2.12), (6.38, 2.12)], RULE, lw=.65)
    text(ax, .12, 2.32, "1  Configure and read back", 11, BLUE, True)
    text(ax, .12, 2.57, "Engine 0 stopped: map (0, 1, 2, 3), writable mask 4.", 10)
    text(ax, .12, 2.79, "P2 → UIO2. Peer keeps default (4, 5, 6, 7): no output conflict.", 9.5, GRAY)
    line(ax, [(.12, 3.00), (6.38, 3.00)], RULE, lw=.65)
    text(ax, .12, 3.21, "2  Load HIGH", 11, BLUE, True)
    text(ax, 3.42, 3.21, "3  Replace with LOW", 11, BLUE, True)
    text(ax, .12, 3.46, "0xB004  0x1004  0x3002", 10.5)
    text(ax, 3.42, 3.46, "0xB004  0x1000  0x3002", 10.5)
    text(ax, .12, 3.69, "START → step(8) → UIO2 HIGH", 9.5)
    text(ax, 3.42, 3.69, "START → step(8) → UIO2 LOW", 9.5)
    text(ax, .12, 4.02, "Each load: STOP, CLEAR, REQ/ACK checks. Final STOP removes output drive; routes persist.", 9.0, GRAY)
    save(fig, "routing-startup-first-test")


SOURCES = [
    "src/flex_core.v", "src/flex_loader.v", "src/flex_top.v",
    "tools/hardware_profile.py", "demo/asic-startup/startup.py",
    "demo/asic-bringup/loader.py", "docs/pin-routing-migration.md",
    "experiments/linux_host_bridge/README.md",
    "experiments/linux_host_bridge/tt-linux-bridge-overlay.dts",
    "docs/archive/reviews/pin-routing-physical-review.md",
    "results/pin_routing_board_migration/manifest.json",
    "results/pin_routing_evidence/physical_qualification.json",
]
FIGURES = {
    "routing-internal-architecture": {
        "figure_number": 1, "kind": "source-grounded explanatory diagram",
        "description": "Shared host transport selects two independent 128-word engines. Each engine has four logical pins mapped onto any UIO0–7 inputs. Input observation may be shared; writable output reservations are exclusive.",
        "caption": "The Buscraft ASIC: two independent 128-word engines, one shared host transport, and configurable routes for each engine’s four logical pins. Input observations may be shared; writable outputs require exclusive reservations."
    },
    "routing-linux-fixture": {
        "figure_number": 2, "kind": "source-grounded simulation diagram",
        "description": "Linux under QEMU uses a virtual I2C adapter, actual driver/interrupt path, a pin-level fixture and bounded MCP23017 model. Selected Buscraft RTL observes SDA/SCL and drives GPA0. Current Linux and race runs use distinct cross-bank maps and run separately.",
        "caption": "The complete Linux simulation. The real driver and interrupt path communicate with a bounded peripheral model; the selected RTL engine observes the bus and generates the event autonomously. Linux matrix and race-window runs use the two explicit maps shown, in separate runs."
    },
    "routing-qualified-layout": {
        "figure_number": 6, "kind": "unmodified physical-flow PNG render",
        "description": "Authentic KLayout rendering of the placed and routed Buscraft block, copied byte for byte from the qualified pin-routing physical run. No labels or geometry have been added to the image.",
        "caption": "The qualified Buscraft layout: 6×4 tiles, 1,289.28 × 710.64 µm. Unmodified physical-flow render; reported standard-cell area is 580,339 µm². Geometry and timing checks qualify the recorded models, not manufactured silicon."
    },
    "routing-physical-signal-paths": {
        "figure_number": 7, "kind": "unbuilt physical integration plan",
        "description": "Pi I2C connects to MCP SDA/SCL and ASIC observer inputs UIO2/UIO0. ASIC UIO5 drives MCP GPA0. MCP INTA and Pi GPIO27 go to separate AND inputs; the output drives Pi GPIO17. Peer engine1 releases its UIO5 reservation before engine0 configures map(2,0,5,3),mask4.",
        "caption": "Proposed, unbuilt Pi/MCP23017 bench for Buscraft. Engine 0 uses map (2, 0, 5, 3), mask 4; first configure stopped engine 1 with its default map and mask 13 to release UIO5. Separate IRQ sources feed separate gate inputs. Power, pull-ups, carrier identity and electrical limits require the assembly guide and delivered-board checks."
    },
    "routing-startup-first-test": {
        "figure_number": 8, "kind": "unbuilt startup sequence schematic",
        "description": "Manual startup supplies ten reset-low clock cycles, releases reset while clock is low, then supplies three idle clocks with REQ0. Configure stopped engine0 default map and mask4, read back routes, then load high and low programs observing UIO2. STOP removes drive but retains routing.",
        "caption": "Initial isolated bring-up, before attaching the application: reset with a controlled clock, configure and read back engine 0 map (0, 1, 2, 3), mask 4, then observe HIGH and LOW on UIO2. This is a controller sequence schematic, not a measured waveform or completed hardware test."
    },
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    global OUT
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=OUT)
    parser.add_argument("--layout-source", type=Path,
                        default=ROOT / "results/pin_routing_evidence/layout.png")
    args = parser.parse_args()
    OUT = args.output.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    architecture()
    linux_fixture()
    physical_setup()
    startup()
    layout = args.layout_source.resolve()
    expected = ROOT / "results/pin_routing_evidence/layout.png"
    if sha(layout) != sha(expected):
        raise SystemExit("layout differs from the retained qualified render")
    shutil.copyfile(layout, OUT / "routing-qualified-layout.png")
    files = {}
    for name in FIGURES:
        for ext in ("png", "svg"):
            path = OUT / f"{name}.{ext}"
            if path.exists():
                files[path.name] = {"sha256": sha(path), "bytes": path.stat().st_size}
    provenance = {
        "schema": "pin-routing-document-figures-v1",
        "source_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "source_files": {p: sha(ROOT / p) for p in SOURCES},
        "generator_sha256": sha(Path(__file__)),
        "layout_original": str(layout.relative_to(ROOT)),
        "layout_sha256": sha(layout),
        "layout_unchanged": sha(layout) == sha(OUT / "routing-qualified-layout.png"),
        "figures": FIGURES, "output_files": files,
        "scope": "Explanatory diagrams plus authentic layout render. No new execution, measurement, physical build or electrical validation is claimed."
    }
    (OUT / "figure-notes.json").write_text(json.dumps(provenance, indent=2, ensure_ascii=False)+"\n")


if __name__ == "__main__":
    main()
