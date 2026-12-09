"""Bounded completing-frontier feasibility check with a common public readout.

Uses existing kernels and independent deadline reference unchanged. All new
artifacts stay in build/frontier-readout-gate and results/frontier_readout_gate.json.
The public wrapper is a standalone feasibility experiment, not main-chip RTL.
"""

import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import gzip
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import time

from byte_population_reference import fixtures, unpack
from check_byte_population import first_fault, write_fixture
from measure_byte_population import liberty_cells, PDK_REV
import analyze_byte_population as old_analysis

ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "experiments/rtl"
BUILD = ROOT / "build/frontier-readout-gate"
OUTPUT = ROOT / "results/frontier_readout_gate.json"
TOOLS = ROOT / "build/tools"
BIN = TOOLS / "oss-cad-suite/bin"
LIB = TOOLS / "sg13cmos5l_stdcell_typ_1p20V_25C.lib"
STA = TOOLS / "opensta-build/sta"
WRAPPER = RTL / "population_readout.v"
TB = RTL / "population_readout_tb.v"
NAMES = ("glitch_diverge_recover", "clean_xor_a5")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rel(path):
    return str(path.resolve().relative_to(ROOT))


def artifact(path):
    return {"path": rel(path), "sha256": sha(path)}


def run(command, log=None):
    result = subprocess.run([str(x) for x in command], cwd=ROOT,
                            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if log:
        log.write_text(result.stdout)
    if result.returncode or re.search(r"(?m)^(?:Error \d+:|FATAL:)", result.stdout):
        raise RuntimeError("command failed %r\n%s" % (command, result.stdout[-5000:]))
    return result.stdout


def sources():
    paths = [Path(__file__), WRAPPER, TB, RTL / "byte_callback.vh",
             ROOT / "experiments/byte_population_reference.py",
             ROOT / "experiments/check_byte_population.py",
             ROOT / "experiments/measure_byte_population.py",
             ROOT / "experiments/analyze_byte_population.py",
             RTL / "byte_population_tb.v",
             ROOT / "docs/independent-originality-experiment-plan.md"]
    paths += [RTL / (k + ".v") for k in ("byte_frontier", "byte_interned", "byte_indexed")]
    return {rel(p): sha(p) for p in paths}


def reference():
    selected = {f["name"]: f for f in fixtures(64, d=2, l=2) if f["name"] in NAMES}
    f = selected[NAMES[0]]
    e = f["expected"]
    minimum_r = max(row["regions"] for row in e if row["sample_changed"])
    minimum_p = max(len(set(row["contexts"])) for row in e)
    report = {}
    for name, fixture in selected.items():
        write_fixture(fixture, BUILD / "fixtures" / name)
        expected = fixture["expected"]
        report[name] = {
            "ticks": len(expected), "peak_instantaneous_context_runs": max(r["regions"] for r in expected),
            "peak_materialized_regions_on_raw_change": max(r["regions"] for r in expected if r["sample_changed"]),
            "peak_distinct_contexts": max(len(set(r["contexts"])) for r in expected),
            "reference_checks": fixture["checks"],
            "fixture_artifacts": {p.name: artifact(p) for p in (BUILD / "fixtures" / name).iterdir()},
        }
    groups = []
    for theta, context in enumerate(e[1400]["contexts"], 1):
        saved = context >> 18
        if groups and groups[-1]["saved_byte"] == saved:
            groups[-1]["theta_last"] = theta
        else:
            groups.append({"theta_first": theta, "theta_last": theta, "saved_byte": saved})
    report[NAMES[0]]["saved_byte_cohorts_at_tick_1400"] = groups
    report[NAMES[0]]["first_tick_all_saved_0x69"] = next(
        r["tick"] for r in e if {c >> 18 for c in r["contexts"]} == {105})
    report[NAMES[0]]["first_tick_saved_disagreement"] = next(
        r["tick"] for r in e if len({c >> 18 for c in r["contexts"]}) > 1)
    return selected, report, minimum_r, minimum_p


def variant(kernel, capacity):
    key = kernel + ("-r%d" % capacity if kernel == "byte_frontier" else
                    "-p%d" % capacity if kernel == "byte_interned" else "")
    return {"id": key, "kernel": kernel, "region_capacity": capacity if kernel == "byte_frontier" else 5,
            "pool_capacity": capacity if kernel == "byte_interned" else 8}


def compile_flags(v):
    flags = ["-D", "DUT_MODULE=" + v["kernel"]]
    if v["kernel"] == "byte_interned":
        flags += ["-D", "INTERNED"]
    return flags


def functional(v, selected):
    folder = BUILD / "functional" / v["id"]
    folder.mkdir(parents=True, exist_ok=True)
    r, p = v["region_capacity"], v["pool_capacity"]
    wrapper_bin = folder / "wrapper.vvp"
    flags = compile_flags(v)
    run([BIN / "iverilog", "-g2012", "-I", RTL, "-s", "tb", *flags,
         "-P", "tb.N=64", "-P", "tb.R=%d" % r, "-P", "tb.P=%d" % p,
         "-o", wrapper_bin, RTL / (v["kernel"] + ".v"), WRAPPER, TB], folder / "compile-wrapper.log")
    kernel_tb = RTL / "byte_population_tb.v"
    if v["kernel"] == "byte_interned":
        # Capacity parameter only; all checking and stimulus logic remain the
        # existing independent testbench, preserved in its original file.
        kernel_tb = folder / "kernel_tb.v"
        kernel_tb.write_text((RTL / "byte_population_tb.v").read_text()
                             .replace("parameter N=8", "parameter P=8, N=8")
                             .replace("#(.N(N)", "#(.P(P),.N(N)"))
    kernel_bin = folder / "kernel.vvp"
    options = ["-P", "tb.P=%d" % p] if v["kernel"] == "byte_interned" else []
    run([BIN / "iverilog", "-g2012", "-I", RTL, "-s", "tb", *flags,
         "-P", "tb.N=64", "-P", "tb.R=%d" % r, "-P", "tb.D=2", "-P", "tb.L=2", *options,
         "-o", kernel_bin, RTL / (v["kernel"] + ".v"), kernel_tb], folder / "compile-kernel.log")
    results = []
    for name in NAMES:
        fixture = selected[name]
        fault_tick, fault_kind = first_fault(fixture["expected"], v["kernel"], r, p)
        fdir = BUILD / "fixtures" / name
        args = ["+PROGRAM=" + str(fdir / "program.hex"), "+HOST=" + str(fdir / "host.hex"),
                "+EXPECTED=" + str(fdir / "expected.hex"), "+TICKS=%d" % len(fixture["host"]),
                "+XOR=%d" % fixture["xor"], "+FAULT_AT=%d" % fault_tick, "+FAULT_KIND=%d" % fault_kind]
        kernel_log = folder / (name + "-kernel.log")
        result_kernel = run([BIN / "vvp", kernel_bin, *args], kernel_log)
        public_log = folder / (name + "-public.log")
        result_public = run([BIN / "vvp", wrapper_bin, *args], public_log)
        if "PASS N=64" not in result_kernel or "PASS wrapper" not in result_public:
            raise AssertionError("missing completion")
        snapshots = [{"tick": int(t), "theta": int(theta), "context": int(ctx),
                      "decoded": unpack(int(ctx))} for t, theta, ctx in re.findall(
                          r"SNAP tick=(\d+) theta=(\d+) context=(\d+)", result_public)]
        valid_ticks = fault_tick if fault_tick >= 0 else len(fixture["host"])
        row = {"fixture": name, "completed": fault_tick < 0, "expected_fault_tick": fault_tick,
               "expected_fault_kind": fault_kind, "kernel_context_comparisons": valid_ticks * 64,
               "public_pin_ticks": len(fixture["host"]), "snapshots": snapshots,
               "snapshot_count": len(snapshots), "kernel_result": result_kernel.strip(),
               "public_result": next(line for line in result_public.splitlines() if line.startswith("PASS wrapper")),
               "capture_tick_checked_independently": True,
               "live_program_and_xor_write_rejection_checked": True,
               "logs": [artifact(kernel_log), artifact(public_log)]}
        results.append(row)
        print("PASS functional %s %s contexts=%d snapshots=%d fault=%d" %
              (v["id"], name, row["kernel_context_comparisons"], len(snapshots), fault_tick), flush=True)
    return dict(v, fixtures=results, artifacts={"kernel_testbench": artifact(kernel_tb)})


def mapping(v, library):
    started = time.monotonic()
    folder = BUILD / "mapping" / v["id"]
    folder.mkdir(parents=True, exist_ok=True)
    constr = folder / "abc.constr"
    constr.write_text("set_driving_cell sg13cmos5l_buf_4\nset_load 5\n")
    netlist, verilog, log, script = (folder / name for name in ("mapped.json", "mapped.v", "yosys.log", "map.ys"))
    defines = "-D DUT_MODULE=%s" % v["kernel"] + (" -D INTERNED" if v["kernel"] == "byte_interned" else "")
    script.write_text("\n".join([
        'read_verilog -sv %s -I"%s" "%s" "%s"' % (defines, RTL, RTL / (v["kernel"] + ".v"), WRAPPER),
        "chparam -set N 64 -set R %d -set P %d population_readout" % (v["region_capacity"], v["pool_capacity"]),
        "synth -top population_readout -flatten", "delete t:$scopeinfo", "check -assert",
        "select -assert-none t:$dlatch t:$adlatch t:$_DLATCH_*",
        'dfflibmap -liberty "%s"' % LIB,
        'abc -liberty "%s" -constr "%s" -D 50000' % (LIB, constr), "clean",
        'read_liberty -lib "%s"' % LIB, "check -assert", 'stat -liberty "%s"' % LIB,
        'write_json "%s"' % netlist, 'write_verilog -noattr -noexpr -nodec "%s"' % verilog, ""]))
    print("Mapping " + v["id"], flush=True)
    run([BIN / "yosys", "-Q", "-T", "-q", "-l", log, "-s", script])
    top = json.loads(netlist.read_text())["modules"]["population_readout"]
    counts = defaultdict(int)
    ff_outputs = set()
    for cell in top["cells"].values():
        kind = cell["type"]
        if kind not in library or library[kind]["latch"]:
            raise AssertionError("unmapped or latch cell " + kind)
        counts[kind] += 1
        if library[kind]["ff"]:
            ff_outputs.update(bit for port, bits in cell["connections"].items()
                              if cell["port_directions"].get(port) == "output" for bit in bits)
    program_bits = set()
    for address in range(64):
        bits = top["netnames"].get("engine.program_mem[%d]" % address, {}).get("bits", [])
        if address % 8 < 5 and (len(bits) != 16 or not set(bits).issubset(ff_outputs)):
            raise AssertionError("reachable writable program word missing %d" % address)
        program_bits.update(set(bits) & ff_outputs)
    snapshot_bits = set(top["netnames"]["snapshot_q"]["bits"]) & ff_outputs
    # Fault/debug-valid bits may coincide after synthesis; theta/context/time
    # are required live state. Aliases can share a FF without losing behavior.
    if not snapshot_bits:
        raise AssertionError("readout storage removed")
    area = sum(library[k]["area"] * n for k, n in counts.items())
    text = log.read_text()
    logged = re.findall(r"Chip area for module .*?:\s+([0-9.]+)", text)
    if not logged or abs(area - float(logged[-1])) > 0.02:
        raise AssertionError("area mismatch")
    abc_lines = [x.strip() for x in text.splitlines() if "ABC:" in x and "Delay" in x and "Area" in x]
    result = dict(v, mapped_cells=sum(counts.values()), cell_area_um2=round(area, 6),
                  flip_flop_cells=sum(n for k, n in counts.items() if library[k]["ff"]),
                  retained_program_bits=len(program_bits), retained_snapshot_ff_outputs=len(snapshot_bits),
                  reachable_program_bits_verified=640, declared_program_bits=1024,
                  includes_public_configuration_and_live_readout=True,
                  abc_stime_output=abc_lines, fits_rough_24000_cell_planning_gate=sum(counts.values()) <= 24000,
                  cell_types=dict(sorted(counts.items())), elapsed_seconds=round(time.monotonic() - started, 3),
                  artifacts={p.name: artifact(p) for p in (constr, script, log, netlist, verilog)})
    (folder / "measurement.json").write_text(json.dumps(result, indent=2) + "\n")
    print("MAPPED %s cells=%d area=%.3f" % (v["id"], result["mapped_cells"], area), flush=True)
    return result


def common_tcl(mapped):
    path = old_analysis.tcl_path
    return "\n".join([
        "read_liberty " + path(LIB), "read_verilog " + path(mapped), "link_design population_readout",
        "create_clock -name clk -period 50 [get_ports clk]", "set_clock_transition 0.1 [get_clocks clk]",
        "set data_inputs [lsearch -all -inline -not -exact [all_inputs] [get_ports clk]]",
        "set_input_delay -clock clk 0 $data_inputs", "set_output_delay -clock clk 0 [all_outputs]",
        "set_input_transition 0.1 [all_inputs]", "set_load 0.01 [all_outputs]",
        "set_case_analysis 1 [get_ports rst_n]", ""])


def timing_and_power(v, selected, model, sequential, estimate_power):
    folder = BUILD / "analysis" / v["id"]
    folder.mkdir(parents=True, exist_ok=True)
    mapped = BUILD / "mapping" / v["id"] / "mapped.v"
    sta_mapped = old_analysis.sta_netlist_copy(mapped, folder)
    # write_verilog renames private Yosys cell names. Re-read the emitted
    # netlist so both STA endpoints and VCD probes use its actual identifiers.
    simulation_json = folder / "simulation_netlist.json"
    run([BIN / "yosys", "-Q", "-T", "-p",
         'read_liberty -lib %s; read_verilog %s; hierarchy -check -top population_readout; write_json %s'
         % (LIB, mapped, simulation_json)], folder / "simulation_netlist.log")
    top = json.loads(simulation_json.read_text())["modules"]["population_readout"]
    snapshot_bits = set(top["netnames"]["snapshot_q"]["bits"])
    snapshot_d = sorted(name + "/D" for name, cell in top["cells"].items()
                        if "D" in cell["connections"] and
                        any(bit in snapshot_bits for port, bits in cell["connections"].items()
                            if cell["port_directions"].get(port) == "output" for bit in bits))
    if not snapshot_d or any(not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*/D", pin) for pin in snapshot_d):
        raise AssertionError("snapshot register timing endpoints missing or unsupported")
    script = folder / "timing.tcl"
    script.write_text(common_tcl(sta_mapped) + "\n".join([
        'puts "SETUP_CHECK_BEGIN"', "check_setup -verbose", 'puts "SETUP_CHECK_END"',
        "report_clock_min_period -include_port_paths", "report_worst_slack -max",
        "report_checks -path_delay max -fields {slew cap fanout} -group_path_count 5 -digits 4",
        'puts "SNAPSHOT_PATH_BEGIN"',
        "report_checks -to [get_pins {%s}] -path_delay max -group_path_count 1 -digits 4" % " ".join(snapshot_d),
        'puts "SNAPSHOT_PATH_END"', ""]))
    text = run([STA, "-exit", script], folder / "timing.log")
    diagnostics = text.split("SETUP_CHECK_BEGIN\n", 1)[1].split("SETUP_CHECK_END", 1)[0].strip()
    if diagnostics:
        raise AssertionError("STA setup diagnostics: " + diagnostics)
    snapshot_path = text.split("SNAPSHOT_PATH_BEGIN\n", 1)[1].split("SNAPSHOT_PATH_END", 1)[0]
    snapshot_slack = re.search(r"([-+\d.eE]+)\s+slack \((?:MET|VIOLATED)\)", snapshot_path)
    if not snapshot_slack:
        raise AssertionError("snapshot capture path was not timed")
    period = re.search(r"clk period_min = ([\d.eE+-]+) fmax = ([\d.eE+-]+)", text)
    slack = re.search(r"worst slack(?: max)? ([-+\d.eE]+)", text)
    if not period or not slack or "black box" in text.lower():
        raise AssertionError("unusable timing report")
    result = dict(v, timing={"minimum_period_ns": float(period[1]), "maximum_frequency_mhz": float(period[2]),
                           "worst_slack_ns_at_20mhz": float(slack[1]),
                           "setup_met_20mhz_unrouted": float(slack[1]) >= 0,
                           "setup_diagnostics": diagnostics,
                           "snapshot_capture_endpoints": len(snapshot_d),
                           "snapshot_worst_setup_slack_ns": float(snapshot_slack[1]),
                           "artifacts": [artifact(script), artifact(folder / "timing.log"), artifact(sta_mapped)]},
                  power={"measured": False})
    if not estimate_power:
        return result
    aliases = defaultdict(list)
    for name, net in top["netnames"].items():
        for bit in net["bits"]:
            if isinstance(bit, int):
                aliases[bit].append(name)
    pins = {}
    initialization = []
    for name, cell in top["cells"].items():
        if cell["type"] not in sequential:
            continue
        if sequential[cell["type"]] != "flip_flop" or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name):
            raise AssertionError("unsupported sequential cell")
        q = "Q" if "Q" in cell["connections"] else "Q_N"
        bit = cell["connections"][q][0]
        pins["tb/dut/%s/%s" % (name, q)] = {"category": old_analysis.classify_register(aliases[bit]),
                                           "cell": cell["type"], "aliases": sorted(aliases[bit])}
        initialization.append("dut.%s.Q = powerup_pattern==0 ? 1'b0 : powerup_pattern==1 ? 1'b1 : $random(powerup_seed);" % name)
    (folder / "flop_initialization.vh").write_text("\n".join(initialization) + "\n")
    binary = folder / "gate.vvp"
    run([BIN / "iverilog", "-g2012", "-I", folder, "-D", "MAPPED", "-s", "tb", "-o", binary,
         TB, mapped, model], folder / "compile.log")
    scenarios = []
    # One completed corrupted/recovery waveform is the predeclared energy gate.
    name = NAMES[0]
    fixture = selected[name]
    fdir = BUILD / "fixtures" / name
    vcd = folder / (name + ".vcd")
    text = run([BIN / "vvp", binary, "+PROGRAM=" + str(fdir / "program.hex"),
                "+HOST=" + str(fdir / "host.hex"), "+EXPECTED=" + str(fdir / "expected.hex"),
                "+TICKS=%d" % len(fixture["host"]), "+XOR=%d" % fixture["xor"],
                "+VCD=" + str(vcd)], folder / "gate-simulation.log")
    if "PASS wrapper" not in text:
        raise AssertionError("gate replay did not complete")
    snapshot_sequence = [line for line in text.splitlines() if line.startswith("SNAP ")]
    with vcd.open() as stream:
        timestamps = [int(line[1:]) for line in stream if line.startswith("#")]
    duration = timestamps[-1] - timestamps[0]
    if duration % 50000:
        raise AssertionError("activity interval not integer 20MHz clocks")
    measured_ticks = duration // 50000
    activity = old_analysis.count_register_activity(vcd, pins, measured_ticks)
    if activity["unknown_q_values"]:
        raise AssertionError("unknown mapped registers during measurement")
    compressed = vcd.with_suffix(".vcd.gz")
    with vcd.open("rb") as source, gzip.open(compressed, "wb", compresslevel=3) as destination:
        shutil.copyfileobj(source, destination)
    vcd.unlink()
    script = folder / "power.tcl"
    script.write_text(common_tcl(sta_mapped) + "\n".join([
        "read_vcd -scope tb/dut " + old_analysis.tcl_path(compressed), "report_activity_annotation",
        'puts "POWER_JSON_BEGIN"', "report_power -format json -digits 9", 'puts "POWER_JSON_END"', ""]))
    text = run([STA, "-exit", script], folder / "power.log")
    annotation = {key: int(value) for key, value in re.findall(r"(?m)^(vcd|unannotated)\s+(\d+)\s*$", text)}
    if not annotation.get("vcd") or annotation.get("unannotated") != 0:
        raise AssertionError("incomplete gate activity annotation")
    powers = json.loads(text.split("POWER_JSON_BEGIN\n", 1)[1].split("POWER_JSON_END", 1)[0])
    scenarios.append({"fixture": name, "fixture_ticks": len(fixture["host"]),
                      "vcd_start_ps": timestamps[0], "vcd_end_ps": timestamps[-1],
                      "snapshot_sequence_sha256": hashlib.sha256("\n".join(snapshot_sequence).encode()).hexdigest(),
                      "snapshot_count": len(snapshot_sequence),
                      "measured_ticks_including_snapshot_completion_and_stop": measured_ticks,
                      "duration_seconds": duration * 1e-12,
                      "power_watts": powers, "energy_joules": powers["Total"]["total"] * duration * 1e-12,
                      "register_activity": activity, "annotation": annotation,
                      "gate_replay_passed": True,
                      "gate_public_result": next(line for line in (folder / "gate-simulation.log").read_text().splitlines()
                                                 if line.startswith("PASS wrapper")),
                      "artifacts": [artifact(compressed), artifact(script), artifact(folder / "power.log"),
                                    artifact(folder / "gate-simulation.log"), artifact(folder / "flop_initialization.vh")]})
    result["power"] = {"measured": True, "scenarios": scenarios,
                       "powerup_policy": "Deterministic Boolean initialization at time zero only; public reset and loading thereafter. One pattern, no complementary powerup control in this experiment."}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--functional-only", action="store_true")
    parser.add_argument("--skip-power", action="store_true")
    parser.add_argument("--reuse-mapping", action="store_true")
    args = parser.parse_args()
    BUILD.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    hashes = sources()
    selected, refs, r, p = reference()
    report = {"scope": "Standalone N64 D2 L2 TW16 exact existing byte kernels, common public loading and coherent selected-context readout",
              "source_sha256": hashes, "reference": refs, "minimum_frontier_capacity_predicted": r,
              "minimum_interner_capacity_predicted": p, "configuration": {"n": 64, "d": 2, "l": 2, "tw": 16},
              "physical_port_count": {"dedicated_inputs": 8, "dedicated_outputs": 8, "bidirectional": 8},
              "limitations": ["Selected receiver snapshots occur at different timestamps, not a population-wide atomic snapshot.",
                              "Mapped area and ideal-clock STA exclude place-and-route, pads, clock tree, metastability and analog effects.",
                              "Power uses zero-delay cell activity and excludes physical glitch and routing power.",
                              "Rough 24000-cell criterion is a planning gate, not the actual geometric area limit."],
              "pdk_revision": PDK_REV, "liberty": artifact(LIB),
              "tools": {"yosys_version": run([BIN / "yosys", "-V"]).strip(),
                        "iverilog_version": run([BIN / "iverilog", "-V"]).splitlines()[0],
                        "yosys_binary": artifact(TOOLS / "oss-cad-suite/libexec/yosys"),
                        "iverilog_binary": artifact(TOOLS / "oss-cad-suite/libexec/iverilog"),
                        "vvp_binary": artifact(TOOLS / "oss-cad-suite/libexec/vvp")},
              "requested_stages": (["functional"] if args.functional_only else
                                   ["functional", "mapping", "timing"] + ([] if args.skip_power else ["power"])),
              "functional": [], "mapping": [], "timing_and_power": [], "errors": [], "complete": False}

    def save():
        report["elapsed_seconds"] = round(time.monotonic() - start, 3)
        OUTPUT.write_text(json.dumps(report, indent=2) + "\n")

    variants = [variant("byte_frontier", r), variant("byte_frontier", r - 1),
                variant("byte_interned", p), variant("byte_interned", p - 1),
                variant("byte_interned", 8), variant("byte_indexed", 0)]
    completing = [v for v in variants if (v["kernel"] != "byte_frontier" or v["region_capacity"] == r)
                  and (v["kernel"] != "byte_interned" or v["pool_capacity"] == p)]
    save()
    try:
        for v in variants:
            report["functional"].append(functional(v, selected)); save()
        if not args.functional_only:
            library = liberty_cells(LIB)
            if args.reuse_mapping:
                for v in completing:
                    result = json.loads((BUILD / "mapping" / v["id"] / "measurement.json").read_text())
                    for value in result["artifacts"].values():
                        if sha(ROOT / value["path"]) != value["sha256"]:
                            raise AssertionError("mapping artifact changed")
                    # Reuse only if the exact synthesis input wrapper/kernel and
                    # library are unchanged from the input hashes saved below.
                    provenance = json.loads((BUILD / "mapping" / v["id"] / "source_hashes.json").read_text())
                    if provenance != {"wrapper": sha(WRAPPER), "kernel": sha(RTL / (v["kernel"] + ".v")),
                                      "callback": sha(RTL / "byte_callback.vh"), "liberty": sha(LIB)}:
                        raise AssertionError("mapping inputs changed")
                    report["mapping"].append(result)
            else:
                with ThreadPoolExecutor(max_workers=2) as pool:
                    tasks = {pool.submit(mapping, v, library): v for v in completing}
                    for future in as_completed(tasks):
                        v = tasks[future]
                        report["mapping"].append(future.result())
                        (BUILD / "mapping" / v["id"] / "source_hashes.json").write_text(json.dumps(
                            {"wrapper": sha(WRAPPER), "kernel": sha(RTL / (v["kernel"] + ".v")),
                             "callback": sha(RTL / "byte_callback.vh"), "liberty": sha(LIB)}, indent=2) + "\n")
                        save()
            report["tools"]["opensta_binary"] = artifact(STA)
            report["tools"]["opensta_version"] = run([STA, "-version"]).strip()
            model, sequential = (None, None) if args.skip_power else old_analysis.make_cell_models(BUILD / "analysis")
            for v in completing:
                report["timing_and_power"].append(timing_and_power(v, selected, model, sequential, not args.skip_power)); save()
            if not args.skip_power:
                scenarios = [row["power"]["scenarios"][0] for row in report["timing_and_power"]]
                keys = ("fixture", "fixture_ticks", "vcd_start_ps", "vcd_end_ps",
                        "measured_ticks_including_snapshot_completion_and_stop",
                        "snapshot_sequence_sha256", "snapshot_count")
                if len({tuple(row[key] for key in keys) for row in scenarios}) != 1:
                    raise AssertionError("energy comparators did not perform identical observed work")
                report["energy_comparison_equal_work"] = {key: scenarios[0][key] for key in keys}
        if sources() != hashes:
            raise AssertionError("source changed during experiment")
        report["complete"] = True
    except Exception as error:
        report["errors"].append(str(error)); save(); raise
    save()
    print("Wrote " + str(OUTPUT), flush=True)


if __name__ == "__main__":
    main()
