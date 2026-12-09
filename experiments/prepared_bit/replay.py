"""Measure an exported netlist through the HX711 or SPI public-pin fixture.

Retain timing misses as observations. A simulator error, incomplete transaction or
annotation diagnostic is a different outcome. Source identity and layout signoff
are verified against the independent CAD receipts.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from collections import Counter

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from experiments.hx711_timing.firmware import scripted_target, write_hex  # noqa: E402
from experiments.prepared_bit.run import spi_image  # noqa: E402


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("--netlist", required=True, type=Path)
    p.add_argument(
        "--models", required=True, type=Path, help="PDK cell Verilog directory"
    )
    p.add_argument("--sdf", type=Path)
    p.add_argument("--prepared", action="store_true")
    p.add_argument(
        "--send-early",
        action="store_true",
        help="check an ordinary SPI sampler with early MISO",
    )
    p.add_argument("--protocol", choices=("spi", "hx711"), default="hx711")
    p.add_argument(
        "--phase-matrix",
        action="store_true",
        help="sweep all HX711 bit positions at every phase",
    )
    p.add_argument("--phase-offset-ps", type=int, choices=(0, 250, 500, 750), default=0,
                   help="shift the HX711 1 ns phase grid within each interval")
    p.add_argument("--in-ns", type=int, choices=range(26), default=10)
    p.add_argument("--out-ns", type=int, choices=range(26), default=10)
    p.add_argument("--timeout", type=int, default=1800)
    a = p.parse_args()
    if a.phase_matrix and a.protocol != "hx711":
        p.error("--phase-matrix is for the HX711 fixture")
    if a.phase_offset_ps and not a.phase_matrix:
        p.error("--phase-offset-ps requires --phase-matrix")
    if a.send_early and (a.protocol != "spi" or a.prepared):
        p.error("--send-early requires baseline SPI")
    out = a.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    models = [
        a.models.resolve() / f"sg13cmos5l_{part}.v" for part in ("udp", "stdcell")
    ]
    netlist = a.netlist.resolve()
    rtl = ROOT / "experiments/hx711_timing"
    hx = a.protocol == "hx711"
    tb = rtl / "target_tb.v" if hx else HERE / "spi_tb.v"
    original_tb = tb
    if a.phase_offset_ps:
        source = tb.read_text()
        original = "#(phase+0.001);"
        if source.count(original) != 1:
            raise ValueError("expected one 1 ps phase offset in the HX711 fixture")
        tb = out / "fractional_target_tb.v"
        tb.write_text(source.replace(original, f"#(phase+0.{1 + a.phase_offset_ps:03d});"))
    module = "hx711_target_fixture" if hx else "spi_edge_tb"
    words = (
        scripted_target((0xAAAAAA,), fast=True, prepared=a.prepared)
        if hx
        else spi_image(a.prepared, send_early=a.send_early)
    )
    image = out / "image.hex"
    write_hex(image, words)
    inputs = [netlist, *models, tb, image, *((rtl / "loader_tasks.vh",) if hx else ())]
    binary = out / "design.vvp"
    compile_cmd = [
        os.getenv("IVERILOG", "iverilog"),
        "-g2012",
        "-s",
        module,
        "-I",
        rtl,
        "-o",
        binary,
    ]
    if hx:
        compile_cmd += [
            "-P",
            f"{module}.INPUT_DELAY_NS={a.in_ns}",
            "-P",
            f"{module}.OUTPUT_DELAY_NS={a.out_ns}",
        ]
        frames = 25 if a.phase_matrix else 1
        sim_args = [
            f"+HEX={image}",
            f"+WORDS={len(words)}",
            f"+FRAMES={frames}",
            "+REPEAT_WORD",
            f"+CSV={out / 'pins.csv'}",
        ]
    else:
        sim_args = [
            f"+IMAGE={image}",
            f"+WORDS={len(words)}",
            f"+IN_NS={a.in_ns}",
            f"+OUT_NS={a.out_ns}",
            "+FIXED_RATE",
        ]
        if a.send_early:
            sim_args.append("+SAMPLE_ONLY")
    if a.sdf:
        inputs.extend([a.sdf.resolve(), HERE / "annotate.v"])
        compile_cmd += [
            "-gspecify",
            "-ginterconnect",
            "-Tmax",
            "-s",
            "annotate",
        ]
        if not hx:
            compile_cmd += ["-DSPI_FIXTURE"]
        compile_cmd += [HERE / "annotate.v"]
        sim_args += [f"+SDF={a.sdf.resolve()}"]
    else:
        compile_cmd += ["-DSIM", "-DFUNCTIONAL"]
    compile_cmd += [*models, netlist, tb]
    sim_cmd = [os.getenv("VVP", "vvp"), binary, *sim_args]
    report = dict(
        protocol=a.protocol,
        send_early=a.send_early,
        prepared=a.prepared,
        input_delay_ns=a.in_ns,
        output_delay_ns=a.out_ns,
        sdf_requested=bool(a.sdf),
        words=len(words),
        inputs_sha256={str(path): digest(path) for path in inputs},
        commands=[list(map(str, c)) for c in (compile_cmd, sim_cmd)],
    )
    if a.phase_offset_ps:
        report.update(phase_offset_ps=a.phase_offset_ps, original_fixture_sha256=digest(original_tb))
    try:
        for name, cmd in zip(("compile", "simulation"), (compile_cmd, sim_cmd)):
            log = out / (name + ".log")
            with log.open("w") as f:
                proc = subprocess.run(
                    cmd, cwd=out, stdout=f, stderr=subprocess.STDOUT, timeout=a.timeout
                )
            report[name + "_exit"] = proc.returncode
            if name == "compile" and proc.returncode:
                raise RuntimeError("compilation failed")
        text = (out / "simulation.log").read_text(errors="replace")
        # Icarus reports each unsupported timing-check section. Track every such
        # section independently against the SDF. Propagation can be observed
        # even though setup/hold, pulse width and notifier behavior require STA.
        annotation = [
            line
            for line in text.splitlines()
            if re.search(
                r"SDF (?:WARNING|ERROR)|Unable to (?:find|match)|SDF file .*not found",
                line,
                re.I,
            )
        ]
        unsupported = [
            line for line in annotation if line.endswith("TIMINGCHECK not supported.")
        ]
        report["unsupported_timingcheck_sections"] = len(unsupported)
        report["expected_timingcheck_sections"] = (
            a.sdf.read_text().count("(TIMINGCHECK") if a.sdf else 0
        )
        report["other_annotation_diagnostics"] = len(annotation) - len(unsupported)
        compiler_log = (out / "compile.log").read_text(errors="replace")
        report["compiler_limitations"] = dict(
            Counter(
                line.split(": sorry: ", 1)[1]
                for line in compiler_log.splitlines()
                if ": sorry: " in line
            )
        )
        lines = re.findall(r"^(?:TIMING|RESULT|SAMPLES) .+$", text, re.M)
        if len(lines) != 1:
            raise RuntimeError("simulation did not produce a unique timing observation")
        values = dict(item.split("=") for item in lines[0].split()[1:])
        report["measurements"] = values
        if hx:
            if (
                int(values["edges"]) != 25 * frames
                or int(values["transitions"]) != 25 * frames
                or int(values["missed_late"]) != 0
            ):
                raise RuntimeError("HX711 transaction or hold check incomplete")
            misses = int(values["missed_100ns"])
            if misses and "target output timing" not in text:
                raise RuntimeError("missing expected timing rejection")
        else:
            if [int(values[k]) for k in ("frames", "bits", "phases")] != [25, 200, 25]:
                raise RuntimeError("SPI transaction incomplete")
            samples = re.findall(
                r"^BYTE phase=(\d+) observed=([a-f0-9]{2})$", text, re.M
            )
            if [int(phase) for phase, _ in samples] != list(range(25)) or sum(
                word != "aa" for _, word in samples
            ) != int(values["bad_bytes"]):
                raise RuntimeError("SPI receiver log disagrees with summary")
            misses = int(
                values["sample_errors"] if a.send_early else values["misses_100ns"]
            )
        if proc.returncode and not (hx and misses and "target output timing" in text):
            raise RuntimeError("unexpected simulation failure")
        report["status"] = "missed_deadline" if misses else "met_sampled_deadlines"
        if a.send_early:
            report["status"] = "corrupt_bytes" if misses else "all_bytes_correct"
        if (
            report["other_annotation_diagnostics"]
            or len(unsupported) != report["expected_timingcheck_sections"]
        ):
            report["status"] = "annotation_incomplete"
        report["full_dynamic_timing_verified"] = False
    except (OSError, subprocess.TimeoutExpired, RuntimeError, ValueError) as err:
        report.update(status="incomplete", detail=str(err))
    (out / "result.json").write_text(json.dumps(report, indent=2) + "\n")
    print(report["status"], report.get("detail", ""), report.get("measurements", {}))
    return int(report["status"] in ("incomplete", "annotation_incomplete"))


if __name__ == "__main__":
    sys.exit(main())
