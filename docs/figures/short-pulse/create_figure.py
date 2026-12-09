#!/usr/bin/env python3
"""Plot one retained observation; no simulator or experiment source is imported.

The archive and selected member hashes must agree with the qualified report.
UART byte rectangles represent decoded start/stop intervals, not voltage levels.
"""
import argparse
import bisect
import hashlib
import json
import platform
import tarfile
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CASE = "complete_fix-delay_0010us_pulse_1200us"
WINDOW_US = (0, 1850)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def require(condition, why):
    if not condition:
        raise ValueError(why)


def project(rows, field, begin, end, bit=None):
    times = [r["t_ps"] for r in rows]
    def value(row):
        return row[field] if bit is None else (row[field] >> bit) & 1
    previous = value(rows[bisect.bisect_right(times, begin) - 1])
    out = [[begin, previous]]
    for row in rows[bisect.bisect_right(times, begin):]:
        if row["t_ps"] > end:
            break
        v = value(row)
        if v != previous:
            out.append([row["t_ps"], v])
            previous = v
    out.append([end, previous])
    return out


def decode_uart(rows, begin, end, period):
    """Decode observed 8N1 levels, checking every transition within every bit."""
    levels = project(rows, "uio_out", begin, end, bit=3)
    enables = project(rows, "uio_oe", begin, end, bit=3)
    times = [r[0] for r in levels]
    enable_times = [r[0] for r in enables]
    def at(t):
        return levels[bisect.bisect_right(times, t) - 1][1]
    def oe(t):
        return enables[bisect.bisect_right(enable_times, t) - 1][1]
    falls = [r[0] for a, r in zip(levels, levels[1:]) if a[1] == 1 and r[1] == 0]
    frames = []
    search = begin
    while True:
        start = next((t for t in falls if t >= search), None)
        if start is None or start + 10 * period > end:
            break
        bits = []
        for i in range(10):
            lo = start + i * period
            hi = lo + period
            value = at(lo + period // 2)
            require(oe(lo) == 1 and all(v == 1 for t, v in enables if lo < t < hi), "UART OE interruption")
            require(at(lo) == value and all(v == value for t, v in levels if lo < t < hi), "UART bit glitch")
            bits.append(value)
        require(bits[0] == 0 and bits[9] == 1, "UART framing error")
        value = sum(v << i for i, v in enumerate(bits[1:9]))
        frames.append(dict(start_ps=start, end_ps=start + 10 * period, value=value))
        search = start + 10 * period
    return frames, levels, enables


def load_data(report_path, archive_path):
    report_raw = report_path.read_bytes()
    report = json.loads(report_raw)
    require(report["status"] == "qualified" and report["cases"] == 20, "Expected qualified 20-case report")
    require(sha(archive_path.read_bytes()) == report["evidence"]["sha256"], "Archive identity differs from report")
    row = next(r for r in report["results"] if r["variant"] == "complete_fix" and r["case_id"] == "delay_0010us_pulse_1200us")
    require(row["qualification"] == "passed" and row["uart"]["status"] == "passed", "Unqualified example")
    identities = {}
    with tarfile.open(archive_path, "r:gz") as archive:
        manifest = json.load(archive.extractfile("manifest.json"))["files"]
        def member(name):
            raw = archive.extractfile(name).read()
            require(sha(raw) == manifest[name]["sha256"] and len(raw) == manifest[name]["bytes"], "Member identity mismatch: " + name)
            identities[name] = dict(sha256=sha(raw), bytes=len(raw))
            return raw
        obs_name = f"matrix/{CASE}/wire/observations.json"
        obs_raw = member(obs_name)
        require(sha(obs_raw) == row["evidence_sha256"]["wire/observations.json"], "Observation not bound to case")
        obs = json.loads(obs_raw)
        isolated_raw = member(f"matrix/{CASE}/wire/uart-isolated.json")
        require(sha(isolated_raw) == row["evidence_sha256"]["wire/uart-isolated.json"], "Reference not bound to case")
        iso = json.loads(isolated_raw)
        console_raw = member(f"matrix/{CASE}/console.log")
        require(sha(console_raw) == row["evidence_sha256"]["console.log"], "Console not bound to case")
        audit_raw = member("audit.json")
        require(sha(audit_raw) == report["evidence"]["full_audit_sha256"], "Audit identity mismatch")
        plan = json.loads(member("matrix/plan.json"))
    anchor = row["anchor_time_ps"]
    begin, end = [anchor + int(t * 1e6) for t in WINDOW_US]
    rows = obs["pin_rows"]
    pulse = project(rows, "gpa0", begin, end)
    require([v for _, v in pulse] == [0, 1, 0, 0], "Unexpected pulse transition inventory")
    require(pulse[1][0] == row["event_time_ps"] and pulse[2][0] == row["falling_time_ps"], "Pulse differs from independent audit")
    require(pulse[2][0] - pulse[1][0] == 1200000000, "Unexpected pulse width")
    meta = obs["short_pulse"]
    frames, uart_levels, uart_enables = decode_uart(rows, meta["uart_observation_origin_ps"], obs["end_ps"], 128 * obs["core_period_ps"])
    require(bytes(f["value"] for f in frames).hex() == row["uart"]["decoded_hex"], "Independent byte decode differs from audit")
    require(len(frames) == row["uart"]["complete_frames"], "Frame count differs")
    # Align only the public START origin. Full-duration output/OE comparison.
    origin = meta["uart_observation_origin_ps"]
    iso_origin = iso["origin_ps"] if "origin_ps" in iso else iso["uart_observation_origin_ps"]
    iso_end = iso["end_ps"]
    for field in ("uio_out", "uio_oe"):
        observed = [[t - origin, v] for t, v in project(rows, field, origin, obs["end_ps"], bit=3)]
        reference = [[t - iso_origin, v] for t, v in project(iso["pin_rows"], field, iso_origin, iso_end, bit=3)]
        require(observed == reference, "Full UART trace mismatch: " + field)
    registers = []
    for name, address, value in [("INTCAPA", 16, 1), ("GPIOA", 18, 0)]:
        prefix = "first_" + name.lower()
        snapshot = row["boundaries_ps"][prefix + "_snapshot"]
        clear = row["boundaries_ps"][prefix + "_clear"]
        events = [e for e in obs["peer_events"] if e["kind"] == "read_byte" and e.get("register") == address and abs(e["t_ps"] - snapshot) <= 2]
        require(len(events) == 1 and events[0]["value"] == value, "Read value differs from model record")
        registers.append(dict(name=name, address=address, returned_bit0=value, snapshot_ps=snapshot, clear_ps=clear,
                              peer_snapshot_ps=events[0]["t_ps"], wire_recorder_offset_ps=snapshot - events[0]["t_ps"]))
    require(obs["guest_summary"]["notifications"] == row["observed"]["notifications"] == 0, "Unexpected app outcome")
    require(bool(obs["guest_summary"]["post_read_done"]) == row["observed"]["post_read_done"] is True, "Post-read did not complete")
    shown_frames = [f for f in frames if f["end_ps"] > begin and f["start_ps"] < end]
    return dict(schema="short-pulse-waveform-data-v1", case=CASE,
        source_release_commit=report["source_release_commit"], baseline_commit=report["baseline_commit"],
        driver=dict(variant="complete_fix", commit=plan["source_variants"]["complete_fix"],
                    source_sha256=plan["driver_source_sha256"]["complete_fix"]),
        renderer=dict(script="docs/figures/short-pulse/create_figure.py", script_sha256=sha(Path(__file__).read_bytes()),
                      python=platform.python_version(), matplotlib=matplotlib.__version__, size_inches=[6.5, 5.25], png_dpi=240),
        inputs=dict(report="results/short_pulse_linux.json", report_sha256=sha(report_raw),
                    archive="results/short_pulse_linux_evidence.tar.gz", archive_sha256=sha(archive_path.read_bytes()), members=identities),
        clock=dict(core_period_ps=obs["core_period_ps"], uart_bit_period_ps=128 * obs["core_period_ps"]),
        time_axis=dict(origin_ps=anchor, origin="first INTFA read-address ACK / whole-byte snapshot", window_us=WINDOW_US,
                       scale="linear; no cuts, shifted intervals or compressed gaps", timestamp_units="integer picoseconds"),
        plotted=dict(gpa0=pulse, irq_n=project(rows, "irq_n", begin, end), register_reads=registers,
                     uart_frames=shown_frames, uart_representation="Decoded frame intervals, not voltage waveform; boundary frames clipped"),
        outcome=dict(notifications=0, post_read_done=True, pending=row["observed"]["pending"],
                     uart_complete_frames=len(frames), uart_full_trace_duration_ps=row["uart"]["duration_ps"],
                     uart_full_trace_equals_isolated=True),
        scope=["RTL simulation with ideal digital MCP23017 model and pinned historical repaired driver",
               "Whole-byte snapshot/read-clear instants are explicit peripheral model assumptions",
               "Linux CPU/IPC waiting advances no chip time; bus/query operations advance both engines",
               "No current-Linux defect claim, physical minimum pulse width, SDF or silicon result"])


def plot(data, out):
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9.5,
                         "svg.fonttype": "none", "svg.hashsalt": "short-pulse-v1"})
    ink, muted, blue, orange, green = "#182b3a", "#586674", "#245e88", "#9b4a22", "#32645b"
    fig = plt.figure(figsize=(6.5, 5.25), dpi=240, facecolor="white")
    fig.text(.025, .957, "Captured high, read low, no rising event", weight="bold", fontsize=14, color=ink)
    fig.text(.025, .911, "Historical driver with both repairs · 1200 µs pulse · concurrent UART", fontsize=9.5, color=muted)
    ax = fig.add_axes([.17, .28, .80, .56])
    ax.set_xlim(*WINDOW_US)
    ax.set_ylim(-.05, 4.6)
    anchor = data["time_axis"]["origin_ps"]
    def us(t): return (t - anchor) / 1e6
    for x in (0, 500, 1000, 1500):
        ax.axvline(x, color="#e3e7ea", lw=.65, zorder=0)
    for key, low, color, label in [("gpa0", 3.65, blue, "Input GPA0"), ("irq_n", 2.55, ink, "IRQ active low")]:
        rows = data["plotted"][key]
        ax.step([us(t) for t, _ in rows], [low + v * .38 for _, v in rows], where="post", color=color, lw=1.6)
        ax.text(-.035, (low + .19 + .05) / 4.65, label.replace(" ", "\n", 1), transform=ax.transAxes,
                ha="right", va="center", fontsize=9, color=ink, linespacing=1.3)
        for bit in (0, 1):
            ax.text(-18, low + bit * .38, str(bit), fontsize=7.5, color=muted, ha="right", va="center")
    rise, fall = [us(data["plotted"]["gpa0"][i][0]) for i in (1, 2)]
    ax.annotate(f"{fall-rise:g} µs high", xy=((rise + fall) / 2, 4.03), xytext=((rise + fall) / 2, 4.29),
                ha="center", fontsize=9.5, color=blue)
    ax.annotate(f"falls at\n{fall:.3f} µs", xy=(fall, 3.69), xytext=(fall + 120, 3.48), ha="left", va="top",
                fontsize=8.5, color=blue, arrowprops=dict(arrowstyle="-", color=blue, lw=.8))
    ax.text(18, 3.43, f"rises at {rise:.3f} µs", fontsize=8.5, color=blue)
    ax.text(-.035, (1.47 + .05) / 4.65, "Driver reads\nbit 0", transform=ax.transAxes, ha="right", va="center",
            fontsize=9, color=ink, linespacing=1.3)
    for r in data["plotted"]["register_reads"]:
        start, end = us(r["snapshot_ps"]), us(r["clear_ps"])
        ax.add_patch(Rectangle((start, 1.39), end - start, .27, facecolor="#eedccf", edgecolor=orange, lw=.8))
        ax.plot([start, start], [1.66, 2.0], color=orange, lw=.8)
        ax.scatter([start], [1.525], s=14, color=orange, zorder=3)
        ax.text(start, 2.06, f'{r["name"]} = {r["returned_bit0"]}\n{start:g} µs', color=orange,
                fontsize=9, ha="center", va="bottom", linespacing=1.35)
        ax.plot([end, end], [1.35, 1.19], color=orange, lw=.8)
        ax.text(end, 1.10, f'clear {end:g}', color=muted, fontsize=7.7, ha="center", va="top")
    ax.text(-.035, (.45 + .05) / 4.65, "UART bytes\n(decoded)", transform=ax.transAxes, ha="right", va="center",
            fontsize=9, color=ink, linespacing=1.3)
    for f in data["plotted"]["uart_frames"]:
        left, right = us(f["start_ps"]), us(f["end_ps"])
        ax.add_patch(Rectangle((left, .28), right - left, .38, facecolor="#e7f0ed", edgecolor=green, lw=.55, clip_on=True))
        if left >= WINDOW_US[0] and right <= WINDOW_US[1]:
            value = f["value"]
            label = {32: "·", 13: "r", 10: "n"}.get(value, chr(value))
            ax.text((left + right) / 2, .47, label, ha="center", va="center", fontsize=7.7, family="DejaVu Sans Mono", color=green)
    ax.set_xticks([0, 500, 1000, 1500, 1850])
    ax.set_xticklabels(["0", "500", "1000", "1500", "1850"], fontsize=8.5, color=muted)
    ax.tick_params(axis="x", length=3, color="#9aa5ad")
    ax.set_xlabel("Time after first INTFA read-address ACK (µs)", fontsize=9, color=ink, labelpad=8)
    ax.set_yticks([])
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.spines["bottom"].set_color("#9aa5ad")
    fig.text(.025, .165, "Linux result: 0 rising notifications; subsequent GPIO read completes.", weight="bold", fontsize=9.5, color=ink)
    count = data["outcome"]["uart_complete_frames"]
    fig.text(.025, .119, f"UART: {count} complete frames in this run; full trace matches its isolated reference.", fontsize=9, color=green)
    fig.text(.025, .077, "Read boxes span modeled snapshot → clear. UART boxes are decoded frame intervals;", fontsize=8.5, color=muted)
    fig.text(.025, .045, "· = space, r/n = CR/LF. One linear simulation-time axis; RTL + digital model, no silicon.", fontsize=8.5, color=muted)
    fig.savefig(out.with_suffix(".png"), dpi=240, facecolor="white", metadata={"Software": "Matplotlib; retained simulation evidence"})
    fig.savefig(out.with_suffix(".svg"), facecolor="white", metadata={"Date": None, "Creator": "create_figure.py; retained simulation evidence"})
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, default=ROOT / "results/short_pulse_linux.json")
    parser.add_argument("--archive", type=Path, default=ROOT / "results/short_pulse_linux_evidence.tar.gz")
    parser.add_argument("--output-prefix", type=Path, default=HERE / "short-pulse-observed")
    args = parser.parse_args()
    data = load_data(args.report, args.archive)
    args.output_prefix.parent.mkdir(parents=True, exist_ok=True)
    args.output_prefix.with_suffix(".json").write_text(json.dumps(data, indent=2) + "\n")
    plot(data, args.output_prefix)
    print(json.dumps(dict(status="passed", case=CASE, uart_frames=data["outcome"]["uart_complete_frames"], output=str(args.output_prefix))))


if __name__ == "__main__":
    main()
