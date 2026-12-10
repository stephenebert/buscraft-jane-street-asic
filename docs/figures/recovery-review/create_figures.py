#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Draw two evidence-bound explanations of the stalled-host recovery results."""

import hashlib
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
for face in ("Arial.ttf", "Arial Bold.ttf"):
    path = Path("/System/Library/Fonts/Supplemental") / face
    if path.exists():
        font_manager.fontManager.addfont(str(path))
plt.rcParams.update({"font.family": "Arial", "font.size": 10,
                     "svg.fonttype": "none", "svg.hashsalt": "recovery-review"})
INK, GRAY, RULE, BLUE = "#172126", "#596267", "#B5BCC1", "#2257A5"
SOURCES = [
    "results/stalled_host_linux_clean.json",
    "results/stalled_host.json",
]
CAPTIONS = {
    "recovery-sequence": (
        "Recovery after the approval client disconnects. One 16 ms budget begins "
        "at the first SCL hold and persists across progress. The final held ACK is "
        "released at +16.000050 ms; the controller samples NACK and Linux receives "
        "EIO. A stale approval cannot revive the operation. After explicit rearm, "
        "the retry succeeds while the peer UART trace remains identical to its "
        "isolated reference. This is a conceptual sequence from a Linux/RTL "
        "simulation, not a physical waveform or calibrated Linux wall time."
    ),
    "recovery-integration": (
        "Recovery within unchanged Buscraft hardware. Engine 0 runs the unchanged "
        "11-word UART program while engine 1 runs a 50-word controlled ACK target. "
        "The existing watchdog enforces one 16 ms operation budget across progress. "
        "All eight planned RTL contract cases pass; expiry releases the bus, "
        "stale approval cannot revive the operation, and explicit rearm permits "
        "a successful retry. The complete peer UART trace matches its isolated "
        "reference. These are bounded digital cases, not physical measurements."
    ),
}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def text(ax, x, y, label, size=10, color=INK, bold=False, ha="left"):
    return ax.text(x, y, label, fontsize=size, color=color,
                   fontweight="bold" if bold else "normal", ha=ha,
                   va="center", linespacing=1.14)


def rule(ax, x0, x1, y, color=RULE, width=.65):
    ax.plot([x0, x1], [y, y], color=color, lw=width, zorder=1)


def canvas(height):
    fig = plt.figure(figsize=(6.5, height), dpi=200)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 6.5)
    ax.set_ylim(height, 0)
    ax.axis("off")
    return fig, ax


def save(fig, name):
    fig.canvas.draw()
    bounds = fig.bbox
    for item in fig.axes[0].texts:
        extent = item.get_window_extent(fig.canvas.get_renderer())
        if extent.x0 < 0 or extent.y0 < 0 or extent.x1 > bounds.width or extent.y1 > bounds.height:
            raise ValueError(f"Text exceeds figure bounds: {item.get_text()}")
    svg = OUT / (name + ".svg")
    fig.savefig(svg, facecolor="white", metadata={"Date": None})
    svg.write_text("\n".join(line.rstrip() for line in svg.read_text().splitlines()) + "\n")
    fig.savefig(OUT / (name + ".png"), facecolor="white", dpi=200)
    plt.close(fig)


def load_results():
    linux = json.loads((ROOT / SOURCES[0]).read_text())
    rtl = json.loads((ROOT / SOURCES[1]).read_text())
    lost = next(case["audit"] for case in linux["cases"] if case["id"] == "lost-third")
    assert linux["status"] == "qualified" and lost["status"] == "passed"
    assert lost["release_latency_ps"] == 16_000_050_000
    assert lost["guest_results"] == [
        {"phase": "initial", "return": -1, "errno": 5},
        {"phase": "retry", "return": 1, "errno": 0},
    ]
    assert lost["frames"][0]["acks"] == [0, 0, 1]
    assert lost["frames"][1]["acks"] == [0, 0, 0]
    assert all(frame["end_kind"] == "stop" for frame in lost["frames"])
    assert lost["uart"] == lost["isolated_uart"]
    assert lost["uart"]["complete_frames_lower_bound"] == 779
    assert linux["fresh_execution"]["linux_boots"] == 2
    assert linux["fresh_execution"]["observer_controls_rejected"] == 22
    arms = rtl["report"]["arms"]
    assert (arms["flex-v3"]["passed"], arms["flex-v3"]["cases"]) == (8, 8)
    assert arms["flex-v3"]["word_counts"] == [11, 50]
    assert not arms["flex-v3"]["extra_loopback"]
    return linux, rtl, lost


def recovery_sequence(lost):
    fig, ax = canvas(4.55)
    text(ax, .14, .19, "When approvals stop, the transaction can recover", 12, bold=True)
    text(ax, .14, .47, "Linux application + virtual I2C controller + Buscraft RTL", 10, GRAY)
    rule(ax, .14, 6.36, .69)
    # Positions express causal order only. The drawing has no linear time axis.
    ax.plot([1.64, 1.64], [.98, 3.36], color=RULE, lw=1, zorder=0)
    stages = [
        (.96, "0 ms", "First SCL hold", "One 16 ms operation budget starts; progress does not reset it."),
        (1.52, "After two\napprovals", "Approval client closes", "The third ACK decision never arrives; clock and controller continue."),
        (2.12, "+16.000050 ms", "Final held ACK released", "NACK → STOP; the virtual adapter delivers EIO to Linux."),
        (2.72, "+34 ms*", "Stale approval ignored", "The expired operation stays stopped."),
        (3.32, "+36 ms*", "Host rearms the target; retry succeeds", "All three ACKs and STOP; no global reset or UART restart."),
    ]
    for y, time, title, detail in stages:
        text(ax, 1.41, y, time, 9.5, GRAY, ha="right")
        ax.plot(1.64, y, "o", ms=4, color=BLUE, zorder=3)
        text(ax, 1.85, y-.035, title, 10.5, BLUE, True)
        text(ax, 1.85, y+.19, detail, 9.0)
    rule(ax, .14, 6.36, 3.71)
    text(ax, .14, 3.93, "Peer UART", 10.5, BLUE, True)
    text(ax, 1.12, 3.93, f"≥{lost['uart']['complete_frames_lower_bound']} complete frames; full output/enable trace identical to its isolated reference.", 9.4)
    text(ax, .14, 4.18, "Sequence, not a waveform. Times are relative to first hold; *scheduled host operations.", 9, GRAY)
    text(ax, .14, 4.39, "Digital simulation only. EIO mapping is fixture behavior; no SDF, board or silicon measurements.", 9, GRAY)
    save(fig, "recovery-sequence")


def recovery_integration():
    fig, ax = canvas(4.18)
    text(ax, .14, .19, "Recovery within fixed Buscraft hardware", 12, bold=True)
    text(ax, .14, .47, "One engine handles approval stalls; its peer keeps sending UART.", 10, GRAY)
    rule(ax, .14, 6.36, .69)

    # Separate program stores make the scope of the recovery explicit.
    for x, title, words, detail in [
        (.14, "ENGINE 0 (UART)", "11 / 128 words", "Unchanged program\nUninterrupted output/enable trace"),
        (3.40, "ENGINE 1 (ACK TARGET)", "50 / 128 words", "Existing watchdog\nOne RESUME command per approval"),
    ]:
        text(ax, x, .92, title, 10.3, BLUE, True)
        text(ax, x, 1.25, words, 17, BLUE, True)
        text(ax, x, 1.69, detail, 10)
    rule(ax, .14, 6.36, 2.06)

    text(ax, .14, 2.30, "16 ms", 17, BLUE, True)
    text(ax, 1.25, 2.26, "One budget starts at the first SCL hold.", 10.5, bold=True)
    text(ax, 1.25, 2.51, "Progress does not restart it. Expiry releases the held ACK.", 10)
    rule(ax, .14, 6.36, 2.78)
    text(ax, .14, 3.04, "8 / 8", 17, BLUE, True)
    text(ax, 1.25, 3.00, "Planned RTL contract cases passed", 10.5, bold=True)
    text(ax, 1.25, 3.25, "Valid delays, missing decisions, partial packets and late replies.", 9.7)
    text(ax, .14, 3.63, "Release bus  →  Ignore stale approval  →  Explicit rearm  →  Successful retry", 10.2, bold=True)
    text(ax, .14, 3.93, "20 MHz RTL simulation; 16-bit instruction words. The 16 ms deadline is instrument policy.", 9, GRAY)
    text(ax, .14, 4.10, "Power, clock and independent controller continue. No SDF, board or silicon measurements.", 9, GRAY)
    save(fig, "recovery-integration")


def main():
    linux, rtl, lost = load_results()
    recovery_sequence(lost)
    recovery_integration()
    metadata = {
        "schema": "recovery-review-figures-v1",
        "kind": "explanatory diagrams from retained simulation results",
        "dimensions_inches": {"recovery-sequence": [6.5, 4.55], "recovery-integration": [6.5, 4.18]},
        "png_dpi": 200,
        "linux_execution_commit": linux["execution_source_commit"],
        "rtl_execution_commit": rtl["source_revision"],
        "source_sha256": {path: digest(ROOT / path) for path in SOURCES},
        "generator_sha256": digest(Path(__file__)),
        "figures": {
            name: {"caption": caption,
                   "sha256": {extension: digest(OUT / (name + "." + extension)) for extension in ["png", "svg"]}}
            for name, caption in CAPTIONS.items()
        },
        "limits": [
            "Conceptual sequence, not a measured waveform or linear time axis.",
            "Chip clock, chip power and independent I2C controller continue after the approval client disconnects.",
            "EIO is the virtual adapter's mapping; physical controllers can report different errors or time out sooner.",
            "The 16 ms budget is instrument policy, not an I2C requirement.",
            "The UART check covers full output/enable traces from 100 us through 50 ms.",
            "The eight RTL cases exercise a controlled ACK target, not a complete I2C device implementation.",
            "No SDF, board or silicon measurement is added."
        ],
    }
    (OUT / "figure-notes.json").write_text(json.dumps(metadata, indent=2) + "\n")


if __name__ == "__main__":
    main()
