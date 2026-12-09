#!/usr/bin/env python3
"""Original explanatory figures from the project's source evidence.

These are conceptual diagrams, not measured waveforms or physical observations.
No source files or Google Docs are modified.
"""
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

OUT = Path(__file__).resolve().parent
TEAL = "#134d52"
INK = "#21343b"
MUTED = "#53676e"
LINE = "#5d7b83"
PALE = "#eef5f5"
BLUE = "#eef2f7"
GREY = "#f3f5f6"
RUST = "#974a30"

plt.rcParams.update({"font.family": "DejaVu Sans", "svg.fonttype": "none"})


def canvas(height):
    fig, ax = plt.subplots(figsize=(13, height / 100), dpi=200)
    fig.subplots_adjust(0, 0, 1, 1)
    ax.set_xlim(0, 1300)
    ax.set_ylim(height, 0)
    ax.axis("off")
    return fig, ax


def text(ax, x, y, value, size=17, color=INK, weight="normal", ha="left", va="center"):
    # Figure is authored at 13 inches and printed at 6.5: 16 pt becomes 8 pt.
    return ax.text(x, y, value, fontsize=max(16, size), color=color, weight=weight,
                   ha=ha, va=va, linespacing=1.55)


def box(ax, x, y, w, h, color=PALE, border=LINE):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=12",
                              facecolor=color, edgecolor=border, linewidth=1.05))


def arrow(ax, points, color=LINE, dashed=False, both=False):
    if len(points) > 2:
        ax.plot([p[0] for p in points[:-1]], [p[1] for p in points[:-1]],
                color=color, linewidth=1.25, linestyle="--" if dashed else "-")
    ax.add_patch(FancyArrowPatch(points[-2], points[-1],
        arrowstyle="<->" if both else "-|>", mutation_scale=12,
        linewidth=1.25, color=color, linestyle="--" if dashed else "-",
        shrinkA=0, shrinkB=0))


def save(fig, name):
    fig.savefig(OUT / f"{name}.svg", facecolor="white")
    fig.savefig(OUT / f"{name}.png", facecolor="white", dpi=200)
    plt.close(fig)


def architecture():
    fig, ax = canvas(990)
    text(ax, 35, 40, "From a programmed pin edge to a Linux event", 23, TEAL, "bold")
    text(ax, 35, 80, "Conceptual architecture of the complete-Linux digital fixture", 16, MUTED)

    # Functional IRQ return. The initiating second IRQ source is a virtual fixture.
    arrow(ax, [(1080, 180), (1080, 136), (245, 136), (245, 180)])
    text(ax, 655, 118, "MCP IRQ → virtual shared parent IRQ", 15, MUTED, ha="center")

    box(ax, 35, 180, 420, 365, BLUE)
    text(ax, 60, 216, "Complete Linux in QEMU", 18, TEAL, "bold")
    text(ax, 245, 275, "Userspace GPIO events", 17, ha="center")
    text(ax, 245, 320, "↕", 23, MUTED, ha="center")
    text(ax, 245, 360, "MCP23017 driver", 18, weight="bold", ha="center")
    text(ax, 245, 395, "Regmap · mutex · IRQ handling", 14.5, MUTED, ha="center")
    text(ax, 245, 438, "↕", 23, MUTED, ha="center")
    text(ax, 245, 482, "Virtual I2C adapter", 17, ha="center")
    text(ax, 245, 520, "Actual kernel and module execution", 14, MUTED, ha="center")

    box(ax, 540, 372, 225, 173, GREY)
    text(ax, 652, 415, "Pin-level", 18, TEAL, "bold", ha="center")
    text(ax, 652, 448, "I2C fixture", 18, TEAL, "bold", ha="center")
    text(ax, 652, 493, "RPC ↔ pin clocks", 14, MUTED, ha="center")
    arrow(ax, [(455, 482), (540, 482)], both=True)
    text(ax, 497, 458, "RPC", 13.5, MUTED, ha="center")

    box(ax, 850, 180, 415, 365, BLUE)
    text(ax, 875, 216, "Separate MCP23017 model", 18, TEAL, "bold")
    text(ax, 875, 278, "Bounded BANK=0 behavior", 16)
    text(ax, 875, 327, "Registers and interrupt effects", 16)
    text(ax, 875, 376, "Ideal digital pins", 16)
    text(ax, 875, 425, "No driver-version selector", 16)
    text(ax, 875, 510, "GPA0 is driven by actual RTL P2", 14, MUTED)
    arrow(ax, [(765, 482), (850, 482)], both=True)
    text(ax, 807, 461, "I2C", 13.5, MUTED, ha="center")

    box(ax, 455, 682, 485, 205, PALE, TEAL)
    text(ax, 480, 719, "Production ASIC RTL", 20, TEAL, "bold")
    text(ax, 480, 762, "64 × 16-bit writable instructions", 17)
    text(ax, 480, 805, "Pin engine at a 20 MHz core clock", 16)
    text(ax, 480, 854, "Digital simulation · public pins only", 15, MUTED)
    arrow(ax, [(806, 482), (806, 682)], color=TEAL)
    ax.plot(806, 482, marker="o", color=TEAL, markersize=3.5)
    text(ax, 790, 581, "Observe SDA / SCL", 15, TEAL, ha="right")
    text(ax, 790, 616, "P0 / P1", 17, TEAL, "bold", ha="right")

    arrow(ax, [(940, 786), (1095, 786), (1095, 545)], color=TEAL)
    text(ax, 1115, 626, "P2 → GPA0", 17, TEAL, "bold")
    text(ax, 1115, 665, "Persistent", 15, TEAL)
    text(ax, 1115, 697, "input rise", 15, TEAL)

    box(ax, 35, 696, 330, 179, GREY)
    text(ax, 58, 731, "Host software", 18, TEAL, "bold")
    text(ax, 58, 773, "Compile · qualify · load", 15)
    text(ax, 58, 824, "No loader command", 14.5, MUTED)
    text(ax, 58, 851, "after arming", 14.5, MUTED)
    arrow(ax, [(365, 786), (455, 786)], dashed=True)
    text(ax, 409, 725, "Public", 13, MUTED, ha="center")
    text(ax, 409, 754, "loader", 13, MUTED, ha="center")
    text(ax, 35, 930, "Only explicit bus/loader/idle operations advance RTL time; guest waiting does not.", 15, MUTED)
    text(ax, 35, 964, "A second virtual shared-IRQ source starts service. This is not a physical-bench diagram.", 15, MUTED)
    save(fig, "linux-fixture-architecture")


def short_read():
    fig, ax = canvas(630)
    text(ax, 35, 40, "The legal short read that exposed our firmware defect", 22, TEAL, "bold")
    text(ax, 35, 82, "Causal schematic from retained traces · horizontal distance is not elapsed time", 15, MUTED)

    xs = [35, 380, 720, 1015]
    widths = [300, 295, 250, 250]
    values = [("Match target", "Pointer write +\nread address"),
              ("Read one byte", "Controller NACK\nends this read"),
              ("STOP", "Valid bus\ntermination"),
              ("Later traffic", "Unrelated\ntransaction")]
    for x, w, (head, body) in zip(xs, widths, values):
        box(ax, x, 130, w, 143, BLUE)
        text(ax, x+15, 161, head, 17, TEAL, "bold")
        text(ax, x+15, 221, body, 15)
    for x, w, nextx in zip(xs[:-1], widths[:-1], xs[1:]):
        arrow(ax, [(x+w, 202), (nextx, 202)])

    box(ax, 35, 316, 1230, 115, "#faf2ee", "#bc9c8e")
    text(ax, 60, 349, "61-word program", 17, RUST, "bold")
    text(ax, 60, 390, "Keeps its pending count", 15, RUST)
    arrow(ax, [(380, 373), (999, 373)], color=RUST)
    text(ax, 660, 351, "Later clocks finish the stale count", 16, RUST, ha="center")
    text(ax, 1030, 350, "Incorrect P2 rise", 16, RUST, "bold")
    text(ax, 1030, 390, "in the next address", 15, RUST)

    box(ax, 35, 466, 1230, 115, PALE, TEAL)
    text(ax, 60, 499, "64-word repair", 17, TEAL, "bold")
    text(ax, 60, 540, "Checks controller ACK", 15, TEAL)
    arrow(ax, [(380, 523), (999, 523)], color=TEAL)
    text(ax, 660, 500, "NACK returns to START search", 16, TEAL, ha="center")
    text(ax, 1030, 500, "No stale P2 rise", 16, TEAL, "bold")
    text(ax, 1030, 540, "New read must match", 14.5, TEAL)
    save(fig, "short-read-causal-repair")


if __name__ == "__main__":
    architecture()
    short_read()
