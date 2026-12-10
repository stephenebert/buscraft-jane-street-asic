#!/usr/bin/env python3
"""Render measured points only from a completed, qualified race-window audit.

This reporting-only script lives outside the frozen experiment sources. It
does not run or import the simulator, guest, peer, compiler, or experiment audit.
Do not render before the final independent audit is available.
"""
import argparse
import hashlib
import json
from pathlib import Path
import textwrap

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

VARIANTS = ("old", "race_fix", "complete_fix")
NAMES = {"old": "Original driver", "race_fix": "Race repair only", "complete_fix": "Both repairs"}
COLORS = {"delivered": "#176b64", "consumed": "#ad5432", "blocked": "#72508e", "other": "#b51c59"}
MARKERS = {"delivered": "o", "consumed": "s", "blocked": "^", "other": "X"}
LABELS = {"delivered": "1 event; read completes", "consumed": "0 events; consumed", "blocked": "0 events; read blocks", "other": "Other observed outcome"}


def category(observed):
    if observed == dict(notifications=1, post_read_done=True, pending=0, mutex_blocked=False):
        return "delivered"
    if observed == dict(notifications=0, post_read_done=True, pending=0, mutex_blocked=False):
        return "consumed"
    if observed == dict(notifications=0, post_read_done=False, pending=1, mutex_blocked=True):
        return "blocked"
    return "other"


def control_text(cases, condition):
    found = {r["variant"]: r["observed"] for r in cases if r["condition"] == condition}
    if set(found) != set(VARIANTS):
        raise ValueError("Incomplete control inventory")
    if condition == "before" and all(o == dict(notifications=1, post_read_done=True, pending=0, mutex_blocked=False) for o in found.values()):
        return "Before-service control: all three drivers deliver 1 event and complete the input read."
    if condition == "none" and all(o["notifications"] == 0 for o in found.values()):
        blocked = [NAMES[v] for v in VARIANTS if found[v]["mutex_blocked"]]
        if blocked == ["Race repair only"] and all(found[v]["post_read_done"] == (v != "race_fix") for v in VARIANTS):
            return "No-event control: all report 0 events; only the race repair blocks the input read."
    def short(v):
        o = found[v]
        return f'{NAMES[v]} {o["notifications"]} event(s), read {"done" if o["post_read_done"] else "blocked"}, pending={o["pending"]}'
    return ("Before service: " if condition == "before" else "No event: ") + "; ".join(short(v) for v in VARIANTS) + "."


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("audit", type=Path)
    parser.add_argument("--output-prefix", type=Path, default=Path(__file__).resolve().parent / "race-window-observed")
    args = parser.parse_args()
    raw = args.audit.read_bytes()
    report = json.loads(raw)
    if report.get("schema") != "mcp23017-race-window-audit-v1" or report.get("status") != "qualified" or report.get("qualification_failures"):
        raise ValueError("A completed independently qualified audit is required")
    cases = report["cases"]
    if len(cases) != 30 or any(r.get("qualification") != "passed" for r in cases):
        raise ValueError("All 30 cases must qualify")
    late = [r for r in cases if r["condition"] == "late"]
    if len(late) != 24 or any(sum(r["variant"] == v for r in late) != 8 for v in VARIANTS):
        raise ValueError("Expected eight measured placements for each of three drivers")
    if len({(r["variant"], r["case_id"]) for r in cases}) != 30:
        raise ValueError("Duplicate case")
    expected_nominal = {10, 90, 120, 450, 575, 665, 1100, 1300}
    if any({r["delay_us"] for r in late if r["variant"] == v} != expected_nominal for v in VARIANTS):
        raise ValueError("Unexpected nominal inventory; revise figure labels explicitly")

    # This is a reference timeline from the original driver only. Repaired
    # zero-flag paths skip those later reads, so no common read timeline is implied.
    old = [r for r in late if r["variant"] == "old"]
    boundary_keys = [("first_intfa_snapshot", "INTFA snapshot"),
                     ("first_intcapa_clear", "INTCAPA clear"),
                     ("first_gpioa_clear", "GPIOA clear")]
    boundaries = []
    for key, label in boundary_keys:
        observed = {r["boundaries_relative_ps"][key] for r in old}
        if len(observed) != 1:
            raise ValueError("Old-driver reference boundaries differ; a single timeline would be misleading")
        boundaries.append(dict(key=key, label=label, actual_delta_us=observed.pop() / 1e6))
    if boundaries[0]["actual_delta_us"] != 0:
        raise ValueError("Anchor is not first INTFA snapshot")

    plot_rows = [dict(variant=r["variant"], case_id=r["case_id"],
                     actual_delta_us=r["actual_delta_ps"] / 1e6,
                     observed=r["observed"], category=category(r["observed"]),
                     discrepancies=r["discrepancies"]) for r in late]
    per_variant = {v: [r for r in sorted(plot_rows, key=lambda r: r["actual_delta_us"]) if r["variant"] == v] for v in VARIANTS}
    delay_sets = {tuple(r["actual_delta_us"] for r in per_variant[v]) for v in VARIANTS}
    if len(delay_sets) == 1:
        delays = delay_sets.pop()
        delay_text = "Observed P2 offsets (µs), each driver: " + ", ".join(f"{v:.3f}" for v in delays) + "."
    else:
        delay_text = "Observed P2 offsets differ between drivers; see the companion plotted-data JSON."
    controls = [control_text(cases, name) for name in ("before", "none")]

    plt.rcParams.update({"font.family": "DejaVu Sans", "svg.fonttype": "none", "font.size": 18})
    fig = plt.figure(figsize=(13, 8.8), dpi=200, facecolor="white")
    fig.text(.022, .955, "Where the same input reaches Linux or disappears", fontsize=22, color="#134d52", weight="bold")
    fig.text(.022, .909, "Observed points from 30 separate guest boots with an ideal digital peripheral model", fontsize=18, color="#53676e")
    ax = fig.add_axes([.235, .423, .735, .365])
    ax.set_xlim(-28, 1390)
    ax.set_ylim(-.45, 2.75)
    ymap = {"old": 2, "race_fix": 1, "complete_fix": 0}
    for variant in VARIANTS:
        y = ymap[variant]
        ax.axhline(y, color="#e4ebed", lw=.75, zorder=0)
        for row in per_variant[variant]:
            cat = row["category"]
            ax.scatter(row["actual_delta_us"], y, s=105, marker=MARKERS[cat],
                       c=COLORS[cat], edgecolors="white", linewidths=.5, zorder=4)
            if row["discrepancies"]:
                ax.scatter(row["actual_delta_us"], y, s=210, facecolors="none", edgecolors="#b51c59", linewidths=1.4, zorder=5)
    for b in boundaries:
        x = b["actual_delta_us"]
        ax.plot([x, x], [2.13, 2.53], color="#758990", lw=1, linestyle="--")
        align = "left" if x == 0 else "center"
        ax.text(x, 2.58, f'{b["label"]}\n{x:g} µs', fontsize=18, color="#53676e", ha=align, va="bottom", linespacing=1.3)
    ax.set_yticks([2, 1, 0], [NAMES[v] for v in VARIANTS], fontsize=18)
    ax.tick_params(axis="y", length=0, pad=16)
    ax.set_xticks([0, 250, 500, 750, 1000, 1250])
    ax.tick_params(axis="x", labelsize=18, colors="#53676e")
    ax.set_xlabel("Actual P2 rise after first INTFA snapshot (µs)", fontsize=18, color="#21343b", labelpad=11)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.spines["bottom"].set_color("#a4b4b9")
    for key, xpos in zip(("delivered", "consumed", "blocked"), (.24, .50, .73)):
        fig.text(xpos, .318, {"delivered": "●", "consumed": "■", "blocked": "▲"}[key], color=COLORS[key], fontsize=20, va="center")
        fig.text(xpos+.022, .318, LABELS[key], color="#21343b", fontsize=18, va="center")
    fig.text(.022, .265, "Dashed marks show the first old-driver service only; repaired paths skip the later reads.", fontsize=18, color="#53676e")
    wrapped = textwrap.wrap(delay_text, width=96)
    yy = .221
    for line in wrapped:
        fig.text(.022, yy, line, fontsize=16, color="#53676e")
        yy -= .035
    for line in controls:
        for wrapped_line in textwrap.wrap(line, width=105):
            fig.text(.022, yy, wrapped_line, fontsize=18, color="#21343b")
            yy -= .035
    discrepancy_count = len(report.get("prediction_discrepancies", []))
    footer = "Sampled placements only; no continuous failure band or physical race-window width is claimed."
    fig.text(.022, .048, footer, fontsize=18, color="#53676e")
    if discrepancy_count:
        fig.text(.022, .014, f"{discrepancy_count} prediction discrepancies retained; outlined points identify affected cases.", fontsize=18, color="#b51c59")
    else:
        fig.text(.022, .014, "All observed outcomes matched the frozen predictions; no discrepancy was discarded.", fontsize=18, color="#53676e")
    args.output_prefix.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.output_prefix.with_suffix(".png"), dpi=200, facecolor="white")
    fig.savefig(args.output_prefix.with_suffix(".svg"), facecolor="white")
    plt.close(fig)
    derived = dict(schema="race-window-figure-data-v1", audit_path=str(args.audit.resolve()),
                   audit_sha256=hashlib.sha256(raw).hexdigest(), source_release_commit=report["source_release_commit"],
                   points=plot_rows, old_driver_reference_boundaries=boundaries, controls=controls,
                   prediction_discrepancies=report["prediction_discrepancies"],
                   note="Only observed qualified points; no interpolation, physical width, or new DUT execution.")
    args.output_prefix.with_suffix(".json").write_text(json.dumps(derived, indent=2) + "\n")
    print(json.dumps({"figure": str(args.output_prefix), "cases": len(cases), "points": len(plot_rows), "discrepancies": discrepancy_count}))


if __name__ == "__main__":
    main()
