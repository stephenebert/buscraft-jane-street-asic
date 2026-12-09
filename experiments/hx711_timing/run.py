# SPDX-License-Identifier: Apache-2.0
"""Compile public-pin HX711 fixtures, run their controls and retain the evidence."""

import argparse
import csv
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from experiments.hx711_timing.firmware import (  # noqa: E402
    SCRIPT,
    channel_target,
    reader_program,
    scripted_target,
    write_hex,
)
from experiments.prepared_bit.candidate import materialize  # noqa: E402


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--iverilog", default="iverilog")
    parser.add_argument("--vvp", default="vvp")
    args = parser.parse_args()
    folder = args.output.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    compiler = shutil.which(args.iverilog)
    runtime = shutil.which(args.vvp)
    if not compiler or not runtime:
        parser.error("supply available --iverilog and --vvp executables")
    candidate = materialize(folder / "candidate_core.v")
    top = ROOT / "hardware/build3/src/flex_top.v"
    loader = ROOT / "hardware/build3/src/flex_loader.v"
    release = ROOT / "hardware/build3/src/flex_core.v"
    config = json.loads((ROOT / "hardware/build3/src/config.json").read_text())
    pin_budget = config["CLOCK_PERIOD"] * config["IO_DELAY_CONSTRAINT"] / 100
    checked_sources = [
        top,
        loader,
        release,
        candidate,
        *sorted(HERE.glob("*.py")),
        *sorted(HERE.glob("*.v")),
        *sorted(HERE.glob("*.vh")),
        HERE.parent / "prepared_bit/edge_shift.patch",
        HERE.parent / "prepared_bit/candidate.py",
        ROOT / "hardware/build3/src/config.json",
        ROOT / "tools/protocol_program.py",
        ROOT / "tools/hardware_profile.py",
    ]
    report = dict(
        clock_hz=40_000_000,
        configured_input_output_allowance_ns=pin_budget,
        design_revision=subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip(),
        simulator=subprocess.run(
            [compiler, "-V"], capture_output=True, text=True, check=True
        ).stdout.splitlines()[0],
        sources={p.name: digest(p) for p in checked_sources},
        images={},
        runs=[],
    )

    def image(name, words):
        path = folder / (name + ".hex")
        write_hex(path, words)
        report["images"][name] = dict(words=len(words), sha256=digest(path))
        return [f"+HEX={path}", f"+WORDS={len(words)}"]

    images = {}
    for mode in (25, 26, 27):
        images[mode] = image(f"reader_{mode}", reader_program(mode))
    for name, options in (
        ("script", {}),
        ("one", dict(fast=True)),
        ("prepared", dict(fast=True, prepared=True)),
        ("late", dict(fast=True, delayed=True)),
        ("early", dict(fast=True, early=True)),
    ):
        samples = SCRIPT if name == "script" else SCRIPT[:1]
        images[name] = image(name, scripted_target(samples, **options))
    for name, options in (
        ("channels", {"fast": True}),
        ("channels_full", {}),
        ("channel_alternating", {"fast": True, "a128": 0xAAAAAA}),
        ("channel_alternating_prepared", {"fast": True, "a128": 0xAAAAAA, "prepared": True}),
        ("channels_prepared", {"fast": True, "prepared": True}),
    ):
        images[name] = image(name, channel_target(**options))

    compiles = {}

    def executable(name, module, source, *, prepared=False, pin_delay=0):
        binary = folder / (name + ".vvp")
        extra = (
            [
                "-P",
                f"{module}.INPUT_DELAY_NS={pin_delay}",
                "-P",
                f"{module}.OUTPUT_DELAY_NS={pin_delay}",
            ]
            if pin_delay
            else []
        )
        cmd = [
            compiler,
            "-g2012",
            "-I",
            str(HERE),
            "-s",
            module,
            *extra,
            "-o",
            str(binary),
            str(top),
            str(loader),
            str(candidate if prepared else release),
            str(HERE / source),
        ]
        process = subprocess.run(cmd, capture_output=True, text=True)
        if process.returncode:
            raise RuntimeError(process.stderr)
        compiles[name] = binary

    def case(label, exe, flags, *, reject=None):
        trace = folder / f"{label}.csv"
        if exe.startswith("target"):
            flags = [*flags, f"+CSV={trace}"]
        process = subprocess.run(
            [runtime, str(compiles[exe]), *flags], capture_output=True, text=True, timeout=120
        )
        output = process.stdout + process.stderr
        (folder / f"{label}.log").write_text(output)
        ok = (
            (process.returncode == 0 and "PASS" in output)
            if reject is None
            else (process.returncode != 0 and reject in output)
        )
        if not ok:
            raise RuntimeError(f"{label} violated its expected outcome:\n{output}")
        timing = re.search(
            r"TIMING frames=(\d+) edges=(\d+) transitions=(\d+) min_ns=([\d.]+) "
            r"max_ns=([\d.]+) missed_100ns=(\d+) missed_late=(\d+)",
            output,
        )
        row = dict(
            case=label,
            expected="accept" if reject is None else "reject",
            exit_status=process.returncode,
            log_sha256=digest(folder / f"{label}.log"),
        )
        if timing:
            n, e, t, lo, hi, miss, late = timing.groups()
            row["timing"] = dict(
                frames=int(n),
                edges=int(e),
                transitions=int(t),
                min_ns=float(lo),
                max_ns=float(hi),
                missed_100ns=int(miss),
                missed_late=int(late),
            )
        if trace.exists():
            with trace.open() as captured:
                rows = list(csv.DictReader(captured))
            if len(rows) != row["timing"]["edges"]:
                raise RuntimeError("public-pin edge trace and summary disagree")
            if sum(r["expected"] != r["at_100ns"] for r in rows) != row["timing"]["missed_100ns"]:
                raise RuntimeError("100 ns capture and summary disagree")
            if sum(r["expected"] != r["late_low"] for r in rows) != row["timing"]["missed_late"]:
                raise RuntimeError("late low-phase capture and summary disagree")
            if row["timing"]["frames"] == 25:
                for pulse in range(1, 26):
                    phases = {int(r["phase_ns"]) for r in rows if int(r["pulse"]) == pulse}
                    if phases != set(range(25)):
                        raise RuntimeError(f"missing external-clock phase on pulse {pulse}")
            row["trace_sha256"] = digest(trace)
        gain = re.search(r"GAIN transitions=(\d+) min_ns=([\d.]+) max_ns=([\d.]+)", output)
        if gain:
            transitions, low, high = gain.groups()
            row["gain_busy_timing"] = dict(
                transitions=int(transitions), min_ns=float(low), max_ns=float(high)
            )
        print(label, row.get("timing", row["expected"]), flush=True)
        report["runs"].append(row)
        return row

    executable("reader", "hx711_reader_fixture", "reader_tb.v")
    executable("target", "hx711_target_fixture", "target_tb.v")
    executable("target_io", "hx711_target_fixture", "target_tb.v", pin_delay=5)
    executable("target_prepared", "hx711_target_fixture", "target_tb.v", prepared=True)
    executable(
        "target_prepared_io", "hx711_target_fixture", "target_tb.v", prepared=True, pin_delay=5
    )
    executable("target_budget", "hx711_target_fixture", "target_tb.v", pin_delay=pin_budget)
    executable(
        "target_prepared_budget",
        "hx711_target_fixture",
        "target_tb.v",
        prepared=True,
        pin_delay=pin_budget,
    )
    executable("channels", "hx711_channel_fixture", "channel_tb.v")
    executable("channels_prepared", "hx711_channel_fixture", "channel_tb.v", prepared=True)
    executable("paired", "paired_fixture", "paired_tb.v")
    for mode in (25, 26, 27):
        for delay in (0, 49, 100):
            case(
                f"reader_{mode}_at_{delay}ns",
                "reader",
                images[mode] + [f"+MODE={mode}", f"+DELAY={delay}"],
            )
    case(
        "reader_wrong_gain",
        "reader",
        images[26] + ["+MODE=25", "+DELAY=100"],
        reject="serial clock rose without a ready conversion",
    )
    case(
        "reader_changed_bit",
        "reader",
        images[25] + ["+MODE=25", "+DELAY=100", "+FLIP=1"],
        reject="UART byte 6",
    )
    case("full_script_no_io_delay", "target", images["script"])
    case("one_frame_no_io_delay", "target", images["one"] + ["+FRAMES=1"])
    limited = case(
        "one_frame_with_io_delay",
        "target_io",
        images["one"] + ["+FRAMES=1"],
        reject="target output timing",
    )
    retained = case(
        "predrive_low", "target", images["early"] + ["+FRAMES=1"], reject="target output timing"
    )
    if not limited["timing"]["missed_100ns"] or not retained["timing"]["missed_late"]:
        raise RuntimeError("controls failed to expose their intended underlying problem")
    case("delayed_data", "target", images["late"] + ["+FRAMES=1"], reject="target output timing")
    case("prepared_no_io_delay", "target_prepared", images["prepared"] + ["+FRAMES=1"])
    case("prepared_with_io_delay", "target_prepared_io", images["prepared"] + ["+FRAMES=1"])
    phases = ["+FRAMES=25", "+REPEAT_WORD"]
    for cohort, variant, fixture, rejection in (
        ("release", "one", "target_budget", "target output timing"),
        ("prepared", "prepared", "target_prepared_budget", None),
        ("channel_release", "channel_alternating", "target_budget", "target output timing"),
        ("channel_fused", "channel_alternating_prepared", "target_prepared_budget", None),
    ):
        row = case(
            f"{cohort}_design_io_budget", fixture, images[variant] + phases, reject=rejection
        )
        if row["gain_busy_timing"]["transitions"] != 25 or row["timing"]["transitions"] != 625:
            raise RuntimeError(
                "per-pin sweep failed to exercise all 25 gain edges and 600 data edges"
            )
    case("channel_2500ns_linux", "channels", images["channels"] + ["+HALF=2500"])
    case("channel_200ns_edges", "channels", images["channels"] + ["+HALF=200"])
    case("channel_12000ns_tail", "channels", images["channels"] + ["+HALF=200", "+TAIL_LOW=12000"])
    case(
        "channel_15000ns_tail",
        "channels",
        images["channels"] + ["+HALF=200", "+TAIL_LOW=15000"],
        reject="channel mismatch frame=2 got=123456 expected=e1c387",
    )
    case("channel_full_period", "channels", images["channels_full"] + ["+HALF=2500"])
    case("channel_prepared", "channels_prepared", images["channels_prepared"] + ["+HALF=200"])
    case(
        "pair",
        "paired",
        [
            f"+BRIDGE={folder / 'reader_25.hex'}",
            f"+BRIDGE_WORDS={len(reader_program())}",
            f"+TARGET={folder / 'script.hex'}",
            f"+TARGET_WORDS={len(scripted_target())}",
        ],
    )
    (folder / "results.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
