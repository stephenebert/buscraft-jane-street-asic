#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Public-pin 20/40 MHz screen on frozen RTL, with unchanged/rescaled recipes."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.protocol_program import spi_master_program
from tools.uart_program import uart_program

BASELINE = "39baefd6d366a2acd9d109141b951e8599530738"
RTL = ("src/flex_core.v", "src/flex_loader.v", "src/flex_top.v")
SCENARIOS = (("20mhz", 50000, 32, 128, 8),
             ("40mhz_same_cycles", 25000, 32, 128, 8),
             ("40mhz_rescaled", 25000, 64, 256, 16))
PAYLOADS = (0xA5, 0, 0xFF, 0x3C)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def save(path, obj):
    Path(path).write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n")


def words(path, values):
    path.write_text("".join("%04x\n" % word for word in values))


def decode(data, engine, clock_ps, half, uart_period, units):
    """Decode recorded physical pin samples, independently of program execution."""
    require(len(data) > 6000, "incomplete trace")
    require(all(b["time_ps"] - a["time_ps"] == clock_ps for a, b in zip(data, data[1:])),
            "trace sampling is not the requested clock")
    base, uart_pin = engine*4, (1-engine)*4
    active, transactions, previous = None, [], data[0]
    for row in data[1:]:
        selected = bool(row["oe"] & (1 << (base+3))) and not bool(row["inputs"] & (1 << (base+3)))
        if selected and active is None:
            active = {"mosi": [], "miso": [], "edges": [], "start_ps": row["time_ps"]}
        sclk = (row["inputs"] >> (base+2)) & 1
        old_sclk = (previous["inputs"] >> (base+2)) & 1
        if selected and active is not None and sclk != old_sclk:
            active["edges"].append(row["time_ps"])
            if sclk:
                active["mosi"].append((row["inputs"] >> base) & 1)
                active["miso"].append((row["inputs"] >> (base+1)) & 1)
        if not selected and active is not None:
            require(len(active["mosi"]) == len(active["miso"]) == 8, "SPI bit count")
            active["tx"] = sum(bit << (7-i) for i, bit in enumerate(active.pop("mosi")))
            active["rx"] = sum(bit << (7-i) for i, bit in enumerate(active.pop("miso")))
            edges = active.pop("edges")
            phases = [b-a for a, b in zip(edges, edges[1:])]
            require(len(phases) == 15 and set(phases) == {half*clock_ps}, "SPI clock phase mismatch")
            active.update(half_period_ps=half*clock_ps, end_ps=row["time_ps"])
            transactions.append(active)
            active = None
        previous = row
    require(active is None and len(transactions) == 4, "SPI transaction count")
    require([t["tx"] for t in transactions] == list(PAYLOADS), "SPI MOSI bytes")
    require([t["rx"] for t in transactions] == [x ^ 0x5A for x in PAYLOADS], "SPI MISO bytes")
    samples = [(x["inputs"] >> uart_pin) & 1 for x in data]
    uart = []
    cursor = 1
    while cursor + 10*uart_period < len(samples):
        if samples[cursor-1] and not samples[cursor]:
            require(samples[cursor+uart_period//2] == 0, "UART start")
            value = sum(samples[cursor+uart_period+uart_period//2+bit*uart_period] << bit for bit in range(8))
            require(samples[cursor+9*uart_period+uart_period//2] == 1, "UART stop")
            require(value == 0x55, "UART payload")
            # 0x55 alternates through the data bits; each actual edge interval
            # therefore supplies a separate physical-time check of bit rate.
            edges = [data[j]["time_ps"] for j in range(cursor+1, cursor+9*uart_period+1)
                     if samples[j] != samples[j-1]]
            require(len(edges) == 9, "UART edge count")
            phase = [edges[0]-data[cursor]["time_ps"]] + [b-a for a, b in zip(edges, edges[1:])]
            require(set(phase) == {uart_period*clock_ps}, "UART bit width")
            uart.append({"start_ps": data[cursor]["time_ps"], "value": value})
            cursor += 10*uart_period
        else:
            cursor += 1
    require(len(uart) >= 3, "too few UART frames")
    require(all(b["start_ps"]-a["start_ps"] == (10*uart_period+3)*clock_ps
                for a,b in zip(uart,uart[1:])), "UART interrupted between frames")
    # Last driven-high run on the target's first pin belongs to the watchdog.
    runs, start = [], None
    for row in data:
        high = bool(row["oe"] & row["pins"] & (1 << base))
        if high and start is None:
            start = row["time_ps"]
        elif not high and start is not None:
            runs.append((start, row["time_ps"]))
            start = None
    require(runs and start is None, "watchdog did not release")
    duration = runs[-1][1]-runs[-1][0]
    require(duration == (units*256-1)*clock_ps, "watchdog physical duration")
    return {"spi": transactions, "spi_clock_hz": 10**12/(2*half*clock_ps),
            "uart_frames": len(uart), "uart_baud": 10**12/(uart_period*clock_ps),
            "uart_first_start_ps": uart[0]["start_ps"],
            "uart_frame_spacing_ps": (10*uart_period+3)*clock_ps,
            "watchdog_marker_to_release_ps": duration,
            "watchdog_budget_ps": units*256*clock_ps,
            "trace_cycles": len(data)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--tools", type=Path, required=True, help="directory containing iverilog and vvp")
    args = p.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    report = {"schema": "buscraft-hardware-speed-v1", "status": "in_progress", "baseline": BASELINE,
              "scenarios": [], "limits": ["Frozen RTL public-pin functional simulation, no SDF or analog delays.",
                "This is a speed screen, not firmware/adapter/board release qualification.",
                "New hardware extensions are not covered; no production RTL changed.",
                "The faster unscaled watchdog is deliberately observed expiring sooner."]}
    try:
        manifest = {}
        sources = (*RTL, "tools/uart_program.py", "tools/protocol_program.py", "tools/hardware_profile.py",
                   "experiments/hardware_speed/run.py", "experiments/hardware_speed/testbench.v")
        for name in sources:
            src = ROOT/name
            if name in RTL:
                baseline_bytes = subprocess.check_output(["git", "show", BASELINE+":"+name], cwd=ROOT)
                require(src.read_bytes() == baseline_bytes, "source differs from frozen baseline: "+name)
            dest = out/"sources"/name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
            manifest[name] = sha(dest)
        save(out/"source-manifest.json", manifest)
        report["source_sha256"] = manifest
        tool_files = [args.tools/name for name in ("iverilog", "vvp")]
        tool_files += [args.tools.parent/"libexec"/name for name in ("iverilog", "vvp")
                       if (args.tools.parent/"libexec"/name).is_file()]
        report["tool_sha256"] = {str(path.resolve()): sha(path) for path in tool_files}
        for name in ("iverilog", "vvp"):
            version = subprocess.run([str(args.tools/name), "-V"], capture_output=True, text=True)
            (out/(name+"-version.log")).write_text(version.stdout+version.stderr)
            require(version.returncode == 0, "cannot read simulator version")
        compile_cmd = [str(args.tools/"iverilog"), "-g2012", "-s", "hardware_speed_tb", "-o", str(out/"sim.vvp")]
        compile_cmd += [str(out/"sources"/name) for name in RTL]
        compile_cmd += [str(out/"sources/experiments/hardware_speed/testbench.v")]
        save(out/"compile-command.json", compile_cmd)
        cp = subprocess.run(compile_cmd, capture_output=True, text=True)
        (out/"compile.log").write_text(cp.stdout+cp.stderr)
        require(cp.returncode == 0, "compile failed")
        for label, clock_ps, half, uart_period, units in SCENARIOS:
            for engine in (0, 1):
                folder = out/(label+"-e%d" % engine)
                folder.mkdir()
                for i, tx in enumerate(PAYLOADS):
                    spi = spi_master_program(tx, half_period=half, profile="flex-v3")
                    words(folder/("spi-%d.hex" % i), spi)
                uart = uart_program([0x55], uart_period, "flex-v3")
                uart[-1] = 0x3001
                words(folder/"uart.hex", uart)
                words(folder/"watchdog.hex", [0x1000, 0xB001, 0xE000|units, 0x1001, 0xD000])
                command = [str(args.tools/"vvp"), str(out/"sim.vvp"), "+OUT="+str(folder),
                           "+CLOCK_PS=%d" % clock_ps, "+ENGINE=%d" % engine, "+SPI_WORDS=%d" % len(spi),
                           "+UART_WORDS=%d" % len(uart), "+UNITS=%d" % units]
                save(folder/"command.json", command)
                cp = subprocess.run(command, capture_output=True, text=True, timeout=30)
                (folder/"simulation.log").write_text(cp.stdout+cp.stderr)
                require(cp.returncode == 0 and "SPEED_SCREEN_COMPLETE" in cp.stdout, "simulation failed: "+label)
                with (folder/"pins.csv").open() as stream:
                    data = [{key: int(value, 10 if key=="time_ps" else 16) for key,value in row.items()}
                            for row in csv.DictReader(stream)]
                decoded = decode(data, engine, clock_ps, half, uart_period, units)
                # A corrupted MOSI sample must fail the same independent checker.
                corrupted = [dict(row) for row in data]
                first_edge = next(i for i in range(1,len(data))
                    if data[i]["oe"] & (1<<(engine*4+3)) and not data[i]["inputs"] & (1<<(engine*4+3))
                    and data[i]["inputs"] & (1<<(engine*4+2)) and not data[i-1]["inputs"] & (1<<(engine*4+2)))
                corrupted[first_edge]["inputs"] ^= 1<<(engine*4)
                try:
                    decode(corrupted, engine, clock_ps, half, uart_period, units)
                except ValueError as error:
                    require(str(error)=="SPI MOSI bytes", "negative control failed for unrelated reason")
                else:
                    raise ValueError("corrupted MOSI was accepted")
                record = {"name": label, "engine": engine, "clock_period_ps": clock_ps,
                          "spi_half_clocks": half, "uart_bit_clocks": uart_period, "watchdog_units": units,
                          "observed": decoded, "negative_control": "corrupted SPI MOSI rejected",
                          "files_sha256": {f.name:sha(f) for f in sorted(folder.iterdir()) if f.is_file()}}
                report["scenarios"].append(record)
                save(out/"report.json", report)
        require(all(sha(ROOT/name)==digest for name,digest in manifest.items()), "source changed during run")
        require(all(sha(path)==digest for path,digest in report["tool_sha256"].items()), "tool changed during run")
        comparisons = []
        for engine in (0,1):
            observed = {s["name"]:s["observed"] for s in report["scenarios"] if s["engine"]==engine}
            base, fast, scaled = [observed[label] for label in ("20mhz","40mhz_same_cycles","40mhz_rescaled")]
            ratios = {name:fast[name]/base[name] for name in ("spi_clock_hz","uart_baud")}
            require(set(ratios.values())=={2}, "measured wire rates did not double")
            require(all(scaled[name]==base[name] for name in ("spi_clock_hz","uart_baud","watchdog_budget_ps")),
                    "rescaling did not preserve wire rates and timeout budget")
            require(fast["watchdog_budget_ps"]*2==base["watchdog_budget_ps"], "unscaled watchdog budget")
            comparisons.append({"engine":engine,"measured_wire_rate_ratios":ratios,
                                "rescaled_wire_rates_and_watchdog_budget_match":True})
        report.update(status="pass", production_rtl_unchanged=True, simulated_spi_transfers=24,
                      expected_unscaled_early_expiry_cases=2,
                      negative_controls_rejected=6,
                      measured_speedup=comparisons[0]["measured_wire_rate_ratios"]["spi_clock_hz"],
                      comparisons=comparisons,
                      rescaled_wire_rate_preserved=True)
    except Exception as error:
        report.update(status="fail", error=str(error))
        save(out/"report.json", report)
        raise
    save(out/"report.json", report)
    print(json.dumps({k:report[k] for k in ("status","simulated_spi_transfers","measured_speedup","expected_unscaled_early_expiry_cases")}))


if __name__ == "__main__":
    main()
