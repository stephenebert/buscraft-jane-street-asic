"""Mapped timing, gate replay, and activity-based power for byte populations.

Requires measure_byte_population.py's six mapping directories and OpenSTA.
All gate outputs are replayed against the independent deadline reference.
Power uses zero-delay gate simulation, Liberty cell models and ideal clocks.
It excludes routing capacitance, a clock tree, and physical glitch power.
"""

import argparse
from collections import Counter, defaultdict
import gzip
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import time

from byte_population_reference import fixtures


ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build/byte-population"
TOOLS = ROOT / "build/tools"
LIB = TOOLS / "sg13cmos5l_stdcell_typ_1p20V_25C.lib"
OSS = TOOLS / "oss-cad-suite/bin"
STA = TOOLS / "opensta-build/sta"
TB = ROOT / "experiments/rtl/byte_population_gate_tb.v"
SCENARIOS = ("clean_xor_00", "clean_xor_a5", "cancel_and_recover")
KERNELS = ("byte_indexed", "byte_interned", "byte_frontier")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(command, log, cwd=ROOT):
    result = subprocess.run([str(part) for part in command], cwd=cwd,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True)
    log.write_text(result.stdout)
    if result.returncode or re.search(r"(?m)^(?:Error \d+:|FATAL:)", result.stdout):
        raise RuntimeError("command failed; see %s\n%s" % (log, result.stdout[-4000:]))
    return result.stdout


def tcl_path(path):
    value = str(path)
    if any(char in value for char in "{}\n"):
        raise ValueError("unsupported Tcl path")
    return "{" + value + "}"


def make_cell_models(directory):
    directory.mkdir(parents=True, exist_ok=True)
    model = directory / "cells.v"
    model_json = directory / "cells.json"
    commands = "read_liberty -ignore_miss_func -ignore_miss_dir %s; proc; opt; " \
               "write_verilog -noattr %s; write_json %s" % (LIB, model, model_json)
    run([OSS / "yosys", "-Q", "-T", "-p", commands], directory / "cells.log")
    modules = json.loads(model_json.read_text())["modules"]
    sequential = {}
    for name, module in modules.items():
        kinds = [cell["type"].lower() for cell in module.get("cells", {}).values()]
        if any("dff" in kind or "latch" in kind for kind in kinds):
            if any("latch" in kind for kind in kinds):
                sequential[name] = "latch"
            else:
                sequential[name] = "flip_flop"
    return model, sequential


def classify_register(names):
    """Classify mapped Q nets using preserved source aliases, never omit a bit."""
    text = " ".join(names)
    checks = [
        ("program_and_configuration", ("program_mem", "cfg_xor_q")),
        ("receiver_ids", ("id_mem",)),
        ("operational_context", ("context_mem", "state_mem", "base_q", "first_q",
                                 "second_q", "pool_mem")),
        ("population_counts", ("count_mem", "low0_q", "low1_q")),
        ("region_metadata", ("low_q", "high_q", "count_q")),
        ("time_counter", ("time_q", "sample_time_q")),
        ("filter_schedule", ("edge_q", "age0_q", "age1_q", "armed_q")),
        ("transport_and_samples", ("pipeline", "applied_q", "raw_q", "sampled_pins")),
        ("faults", ("fault",)),
    ]
    for category, keys in checks:
        if any(key in text for key in keys):
            return category
    return "other_registers"


def sequential_pins(mapped_json, sequential):
    module = json.loads(mapped_json.read_text())["modules"]["kernel_area"]
    aliases = defaultdict(list)
    for name, net in module["netnames"].items():
        for bit in net["bits"]:
            if isinstance(bit, int):
                aliases[bit].append(name)
    pins = {}
    for name, cell in module["cells"].items():
        if cell["type"] not in sequential:
            continue
        if sequential[cell["type"]] != "flip_flop":
            raise AssertionError("unexpected mapped latch: " + name)
        # Choose only Q, not both Q and its complement, for each physical FF.
        port = "Q" if "Q" in cell["connections"] else "Q_N"
        bits = cell["connections"][port]
        if len(bits) != 1:
            raise AssertionError("expected one-bit mapped flip-flop")
        pins["tb/dut/" + name + "/" + port] = {
            "category": classify_register(aliases[bits[0]]),
            "cell": cell["type"], "aliases": sorted(aliases[bits[0]]),
        }
    if not pins:
        raise AssertionError("no mapped flip-flops identified")
    return pins


def count_register_activity(vcd_path, pins, ticks):
    """Count known Q transitions once per mapped physical FF, including metadata.

    A cycle with multiple delta changes contributes multiple transitions. This
    counts value changes, not clock enables or register write attempts. Constant
    program FFs still contribute storage and clock power to OpenSTA.
    """
    scope, identifiers = [], defaultdict(list)
    values, initial_values, counts, unknown = {}, {}, Counter(), Counter()
    matched = set()
    start_time = end_time = None
    timescale = None
    with vcd_path.open() as stream:
        for line in stream:
            if line.startswith("$timescale"):
                content = line[len("$timescale"):]
                while "$end" not in content:
                    content += next(stream)
                timescale = content.split("$end", 1)[0].strip().replace(" ", "")
            elif line.startswith("$scope"):
                scope.append(line.split()[2])
            elif line.startswith("$upscope"):
                scope.pop()
            elif line.startswith("$var"):
                fields = line.split()
                path = "/".join(scope + [fields[4].lstrip("\\")])
                if path in pins:
                    if fields[2] != "1":
                        raise AssertionError("FF Q is not scalar")
                    identifiers[fields[3]].append(path)
                    matched.add(path)
            elif line.startswith("$enddefinitions"):
                break
        for line in stream:
            line = line.strip()
            if not line:
                continue
            if line[0] == "#":
                end_time = int(line[1:])
                if start_time is None:
                    start_time = end_time
            elif line[0] in "01xz" and line[1:] in identifiers:
                identifier, value = line[1:], line[0]
                old = values.get(identifier)
                for path in identifiers[identifier]:
                    if path not in initial_values:
                        initial_values[path] = value
                    if value in "xz":
                        unknown[path] += 1
                    if old in ("0", "1") and value in "01" and old != value:
                        counts[path] += 1
                values[identifier] = value
    if matched != set(pins):
        raise AssertionError("unobserved mapped FF outputs: %s" %
                             sorted(set(pins) - matched)[:12])
    if timescale != "1ps" or end_time - start_time != ticks * 50000:
        raise AssertionError("unexpected VCD units or measured duration")
    groups = defaultdict(lambda: {"flip_flops": 0, "q_bit_transitions": 0})
    for path, info in pins.items():
        group = groups[info["category"]]
        group["flip_flops"] += 1
        group["q_bit_transitions"] += counts[path]
    total = sum(counts.values())
    return {"mapped_flip_flops": len(pins), "observed_flip_flops": len(matched),
            "q_bit_transitions": total, "q_bit_transitions_per_tick": total / ticks,
            "unknown_q_values": sum(unknown.values()),
            "post_configuration_q_state_sha256": hashlib.sha256(
                json.dumps(initial_values, sort_keys=True).encode()).hexdigest(),
            "groups": dict(sorted(groups.items())),
            "vcd_timescale": timescale,
            "vcd_first_timestamp": start_time, "vcd_last_timestamp": end_time}


def common_tcl(mapped):
    return "\n".join([
        "read_liberty " + tcl_path(LIB),
        "read_verilog " + tcl_path(mapped),
        "link_design kernel_area",
        "create_clock -name clk -period 50 [get_ports clk]",
        "set_clock_transition 0.1 [get_clocks clk]",
        "set data_inputs [lsearch -all -inline -not -exact [all_inputs] [get_ports clk]]",
        "set_input_delay -clock clk 0 $data_inputs",
        "set_output_delay -clock clk 0 [all_outputs]",
        "set_input_transition 0.1 [all_inputs]",
        "set_load 0.01 [all_outputs]",
        "set_case_analysis 1 [get_ports {rst_n enable}]",
        "set_case_analysis 0 [get_ports cfg_we]",
    ]) + "\n"


def sta_netlist_copy(mapped, directory):
    """OpenSTA's structural parser does not accept signed wire qualifiers.

    Signedness affects expression sizing, not a gate's connected bit identity.
    The mapped file has only cells and direct bit/constant assignments. Reject
    behavioral processes and arithmetic before dropping this qualifier.
    """
    text = mapped.read_text()
    if re.search(r"(?m)^\s*(?:always|initial|function|task)\b", text):
        raise AssertionError("behavioral source in mapped gate netlist")
    for assignment in re.findall(r"(?m)^\s*assign\s+(.*?);", text):
        # Direct aliases, concatenations and explicit constants need no signed
        # expression interpretation. Yosys emits all active logic as cells.
        if re.search(r"\s[+*/<>|&^]\s", assignment):
            raise AssertionError("nonstructural expression in mapped netlist")
    compatible = directory / "sta_netlist.v"
    compatible.write_text(re.sub(r"(?m)^(\s*wire)\s+signed\b", r"\1", text))
    return compatible


def timing(mapped, directory):
    script = directory / "timing.tcl"
    script.write_text(common_tcl(mapped) + "\n".join([
        "check_setup",
        "report_clock_min_period -include_port_paths",
        "report_worst_slack -max",
        "report_checks -path_delay max -fields {slew cap fanout} -group_path_count 5 -digits 4",
    ]) + "\n")
    output = run([STA, "-exit", script], directory / "timing.log")
    period = re.search(r"clk period_min = ([\d.eE+-]+) fmax = ([\d.eE+-]+)", output)
    slack = re.search(r"worst slack(?: max)? ([-+\d.eE]+)", output)
    if not period or not slack:
        raise AssertionError("missing timing result: " + output[-1500:])
    if "black box" in output.lower():
        raise AssertionError("unknown cell in timing netlist")
    return {"minimum_period_ns": float(period[1]),
            "maximum_frequency_mhz": float(period[2]),
            "worst_slack_ns_at_20mhz": float(slack[1]),
            "log": str((directory / "timing.log").relative_to(ROOT))}


def replay_and_power(fixture, executable, mapped, directory, pins,
                     powerup_pattern=2, estimate_power=True):
    name = fixture["name"]
    destination = directory / (name if estimate_power else name + "-powerup%d" % powerup_pattern)
    destination.mkdir(parents=True, exist_ok=True)
    program = destination / "program.hex"
    host = destination / "host.hex"
    expected = destination / "expected.hex"
    program.write_text("".join("%04x\n" % word for word in fixture["program"]))
    host.write_text("".join("%x\n" % value for value in fixture["host"]))
    expected.write_text("".join("%x\n" % ((record["pad"] << 2) | record["drive"])
                                for record in fixture["expected"]))
    waveform = destination / "gate.vcd"
    ticks = len(fixture["expected"])
    output = run([OSS / "vvp", executable, "+PROGRAM=" + str(program),
                  "+HOST=" + str(host),
                  "+EXPECTED=" + str(expected), "+VCD=" + str(waveform),
                  "+POWERUP=" + str(powerup_pattern),
                  "+TICKS=" + str(ticks), "+XOR=" + str(fixture["xor"])],
                 destination / "simulation.log")
    if "PASS mapped ticks=%d " % ticks not in output:
        raise AssertionError("mapped replay did not finish")
    activity = count_register_activity(waveform, pins, ticks)
    if activity["unknown_q_values"]:
        raise AssertionError("unknown mapped register values during measured interval")
    compressed = waveform.with_suffix(".vcd.gz")
    with waveform.open("rb") as source, gzip.open(compressed, "wb", compresslevel=3) as dest:
        shutil.copyfileobj(source, dest)
    waveform.unlink()
    if not estimate_power:
        return {"powerup_pattern": powerup_pattern, "fixture": name,
                "ticks": ticks, "gate_replay_passed": True,
                "register_activity": activity}
    script = destination / "power.tcl"
    script.write_text(common_tcl(mapped) + "\n".join([
        "read_vcd -scope tb/dut " + tcl_path(compressed),
        "report_activity_annotation",
        'puts "POWER_JSON_BEGIN"',
        "report_power -format json -digits 9",
        'puts "POWER_JSON_END"',
    ]) + "\n")
    output = run([STA, "-exit", script], destination / "power.log")
    annotation = dict((name, int(count)) for name, count in
                      re.findall(r"(?m)^(vcd|unannotated)\s+(\d+)\s*$", output))
    if not annotation.get("vcd") or "unannotated" not in annotation:
        raise AssertionError("missing VCD annotation coverage")
    if annotation["unannotated"]:
        raise AssertionError("unannotated gate pins in power estimate")
    powers = json.loads(output.split("POWER_JSON_BEGIN\n", 1)[1]
                        .split("POWER_JSON_END", 1)[0])
    return {"fixture": name, "ticks": ticks, "duration_seconds": ticks * 50e-9,
            "gate_replay_passed": True, "register_activity": activity,
            "annotation": annotation, "power_watts": powers,
            "energy_joules": powers["Total"]["total"] * ticks * 50e-9,
            "vcd_sha256": digest(compressed),
            "log": str((destination / "power.log").relative_to(ROOT))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kernels", nargs="+", choices=KERNELS, default=list(KERNELS))
    parser.add_argument("--receivers", nargs="+", type=int, default=[8, 64])
    parser.add_argument("--scenarios", nargs="+", choices=SCENARIOS, default=list(SCENARIOS))
    parser.add_argument("--output", type=Path, default=ROOT / "results/byte_population_timing.json")
    args = parser.parse_args()
    started = time.time()
    analysis = BUILD / "analysis"
    model, sequential = make_cell_models(analysis)
    results = []
    metadata = {
        "clock_period_ns": 50, "frequency_mhz": 20,
        "clock_transition_ns": 0.1,
        "input_transition_ns": 0.1, "output_load_pf": 0.01,
        "input_and_output_delay_ns": 0,
        "active_mode": {"rst_n": 1, "enable": 1, "cfg_we": 0},
        "input_register_stages": 1,
        "post_edge_pad_to_dut_ingestion_delay_ticks": 2,
        "host_update_convention": "After each rising edge, before resolved-pad comparison.",
        "output_transport_ticks": 2,
        "powerup_policy": {
            "time": "Before the first reset clock, with no later force or assignment.",
            "main": "Deterministic random Boolean FF values, Icarus seed 20260920.",
            "controls": "All-zero and all-one FF values, same reset/program load and closed-loop fixture.",
            "reason": "Avoid X-pessimistic reconvergent gate reset muxes; all Q values must be known after configuration.",
        },
        "limitations": [
            "Unrouted standard-cell timing with ideal clock and no wire parasitics.",
            "Power estimated from zero-delay gate VCD and Liberty at 20 MHz.",
            "Configuration loading is excluded; program-register clock loads remain.",
            "No analog pad, metastability, clock-tree or physical glitch-power model.",
            "Q transitions count changed register bits, not writes or clock-enable activity.",
        ],
        "library_sha256": digest(LIB), "gate_bench_sha256": digest(TB),
        "script_sha256": digest(Path(__file__)),
        "reference_sha256": digest(ROOT / "experiments/byte_population_reference.py"),
        "cell_models_sha256": digest(model),
        "opensta_binary_sha256": digest(STA),
        "yosys_binary_sha256": digest(TOOLS / "oss-cad-suite/libexec/yosys"),
        "iverilog_binary_sha256": digest(TOOLS / "oss-cad-suite/libexec/iverilog"),
        "vvp_binary_sha256": digest(TOOLS / "oss-cad-suite/libexec/vvp"),
        "opensta_version": subprocess.check_output([str(STA), "-version"], text=True).strip(),
        "yosys_version": subprocess.check_output([str(OSS / "yosys"), "-V"], text=True).strip(),
        "results": results,
        "complete": False,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(metadata, indent=2) + "\n")
    for n in args.receivers:
        selected = {item["name"]: item for item in fixtures(n, d=2)
                    if item["name"] in args.scenarios}
        for kernel in args.kernels:
            source = BUILD / "map" / ("%s-n%d" % (kernel, n))
            directory = analysis / ("%s-n%d" % (kernel, n))
            directory.mkdir(parents=True, exist_ok=True)
            mapped, mapped_json = source / "mapped.v", source / "mapped.json"
            # write_verilog renames anonymous Yosys cells. Re-read that exact
            # simulator input so VCD paths identify the actual emitted names.
            simulation_json = directory / "simulation_netlist.json"
            run([OSS / "yosys", "-Q", "-T", "-p",
                 "read_liberty -lib %s; read_verilog %s; hierarchy -check -top kernel_area; write_json %s"
                 % (LIB, mapped, simulation_json)], directory / "simulation_netlist.log")
            pins = sequential_pins(simulation_json, sequential)
            sta_mapped = sta_netlist_copy(mapped, directory)
            initialization = []
            for path in sorted(pins):
                cell = path.split("/")[-2]
                if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", cell):
                    raise AssertionError("unsupported gate instance identifier")
                initialization.append("dut.%s.Q = powerup_pattern==0 ? 1'b0 : powerup_pattern==1 ? 1'b1 : $random(powerup_seed);" % cell)
            (directory / "flop_initialization.vh").write_text("\n".join(initialization) + "\n")
            executable = directory / "gate.vvp"
            run([OSS / "iverilog", "-g2012", "-I", directory, "-s", "tb", "-o", executable,
                 TB, mapped, model], directory / "compile.log")
            item = {"kernel": kernel, "n": n, "mapped_sha256": digest(mapped),
                    "mapped_json_sha256": digest(mapped_json),
                    "sta_netlist_sha256": digest(sta_mapped),
                    "timing": timing(sta_mapped, directory), "scenarios": []}
            control_fixture = next(f for f in fixtures(n, d=2)
                                   if f["name"] == "cancel_and_recover")
            item["powerup_controls"] = [
                replay_and_power(control_fixture, executable, sta_mapped,
                                 directory, pins, pattern, False)
                for pattern in (0, 1)
            ]
            a, b = [control["register_activity"] for control in item["powerup_controls"]]
            if a != b:
                raise AssertionError("power-up patterns did not converge in all mapped FFs")
            for name in args.scenarios:
                item["scenarios"].append(replay_and_power(selected[name], executable,
                                                         sta_mapped, directory, pins))
                print("PASS %s n%d %s" % (kernel, n, name), flush=True)
            for scenario in item["scenarios"]:
                if scenario["fixture"] == "cancel_and_recover" and scenario["register_activity"] != a:
                    raise AssertionError("random power-up differs from complementary controls")
            results.append(item)
            metadata["elapsed_seconds"] = round(time.time() - started, 3)
            args.output.write_text(json.dumps(metadata, indent=2) + "\n")
    metadata["complete"] = True
    args.output.write_text(json.dumps(metadata, indent=2) + "\n")
    print("Wrote " + str(args.output), flush=True)


if __name__ == "__main__":
    main()
