#!/usr/bin/env python3
"""Offline ULX3S v3.1.7/85F MCP23017 effect build; never opens or programs hardware."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import platform
import re
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
SOURCES = [ROOT / name for name in (
    "src/programmable_output.v", "src/project.v", "fpga/ulx3s-mcp/ulx3s_mcp_io.v",
    "fpga/ulx3s/ulx3s_pll.v", "fpga/ulx3s-mcp/ulx3s_mcp_top.v",
)]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def suite_inventory(suite):
    # Bytecode and Finder metadata are generated locally, not tool inputs.
    entries = {}
    for path in sorted(suite.rglob("*")):
        rel = path.relative_to(suite)
        if "__pycache__" in rel.parts or path.suffix == ".pyc" or path.name == ".DS_Store":
            continue
        if path.is_symlink():
            entries[str(rel)] = {"link": str(path.readlink())}
        elif path.is_file():
            entries[str(rel)] = {"sha256": digest(path)}
    data = json.dumps(entries, sort_keys=True, separators=(",", ":")).encode()
    return entries, hashlib.sha256(data).hexdigest()


def source_inventory():
    paths = SOURCES + [ROOT / "LICENSE", ROOT / "NOTICE", ROOT / "experiments/mcp23017_effect_firmware.py", ROOT / "tools/protocol_program.py"] + [p for p in HERE.iterdir() if p.is_file()]
    return {str(p.relative_to(ROOT)): digest(p) for p in sorted(set(paths))}


def expanded_ports(module):
    answer = {}
    for name, port in module["ports"].items():
        for index, bit in enumerate(port["bits"]):
            full = name if len(port["bits"]) == 1 else f"{name}[{index}]"
            answer[full] = (port["direction"], bit)
    return answer


def check_reports(output, pin_map, package_map):
    """Reject missing/weak timing evidence, wrong pins and push-pull bus pads."""
    synth = json.loads((output / "synth.json").read_text())["modules"]["ulx3s_mcp_top"]
    routed = json.loads((output / "routed.json").read_text())["modules"]["top"]
    timing = json.loads((output / "timing.json").read_text())
    pins = pin_map["signals"]
    expected = {p["signal"]: p for p in pins}
    require(len(pins) == len(expected) == 32 and len({p["ball"] for p in pins}) == 32,
            "Expected 32 uniquely assigned pins")
    for module in (synth, routed):
        ports = expanded_ports(module)
        require({n: d for n, (d, _) in ports.items()} ==
                {n: p["direction"] for n, p in expected.items()}, "Port inventory mismatch")
    require(sum(c["type"] == "$_TBUF_" for c in synth["cells"].values()) == 3,
            "Expected exactly three synthesized tristates")
    require(not any("LATCH" in c["type"].upper() for c in synth["cells"].values()),
            "Unexpected latch")
    cells = routed["cells"]
    ios = {n.removesuffix("$tr_io"): c for n, c in cells.items() if c["type"] == "TRELLIS_IO"}
    require(set(ios) == set(expected), "Routed IO inventory mismatch")
    ports = expanded_ports(routed)
    gnd, vcc = cells["$PACKER_GND"], cells["$PACKER_VCC"]
    require(gnd["parameters"]["INITVAL"] == "0" * 16 and
            vcc["parameters"]["INITVAL"] == "1" * 16, "Unexpected constant drivers")
    constants = {0: gnd["connections"]["F"], 1: vcc["connections"]["F"]}
    audit = {}
    for name, pin in expected.items():
        cell = ios[name]
        a, c, p = cell["attributes"], cell["connections"], cell["parameters"]
        require(a["LOC"] == pin["ball"] and a["IO_TYPE"] == "LVCMOS33",
                f"Wrong package pin or voltage type: {name}")
        require(a["PULLMODE"] == ("DOWN" if name in ("reset_n", "shutdown", "policy") else "NONE"),
                f"Unexpected pull: {name}")
        require(p["DIR"] == {"input": "INPUT", "output": "OUTPUT", "inout": "BIDIR"}[pin["direction"]],
                f"Wrong IO direction: {name}")
        require(c["B"] == [ports[name][1]] and a.get("NEXTPNR_BEL"), f"Unplaced/disconnected pad: {name}")
        site = package_map[pin["ball"]]
        require(a["NEXTPNR_BEL"] == f"X{site['col']}/Y{site['row']}/PIO{site['pio']}",
                f"Routed BEL disagrees with package database: {name}")
        if pin["direction"] != "input":
            require(a["DRIVE"] == "4" and a["SLEWRATE"] == "SLOW", f"Wrong pad drive: {name}")
        if "constant" in pin:
            require(c["I"] == constants[pin["constant"]], f"Peripheral disable mismatch: {name}")
        if name in ("sda", "scl"):
            require(c["I"] == constants[0] and len(c["T"]) == len(c["O"]) == 1 and
                    c["T"] not in constants.values(),
                    f"Bus pad must have constant-low data, tristate enable and input feedback: {name}")
        if name == "irq_n":
            require(len(c["I"]) == len(c["T"]) == len(c["O"]) == 1 and
                    c["I"] not in constants.values() and c["T"] not in constants.values(),
                    "IRQ must expose core data, tristate gating and resolved feedback")
        if name == "policy":
            require(c.get("I", []) == [] and c.get("T", []) == [] and len(c["O"]) == 1,
                    "Policy must be input-only with no output driver")
        audit[name] = {"ball": a["LOC"], "bel": a["NEXTPNR_BEL"], "direction": p["DIR"]}
    plls = [c for c in cells.values() if c["type"] == "EHXPLLL"]
    require(len(plls) == 1, "Expected one PLL")
    pll = plls[0]
    for key, value in {"CLKI_DIV": 5, "CLKFB_DIV": 4, "CLKOP_DIV": 30, "CLKOP_CPHASE": 15, "CLKOP_FPHASE": 0}.items():
        require(int(pll["parameters"][key], 2) == value, f"Wrong PLL {key}")
    require(pll["parameters"]["FEEDBK_PATH"] == "INT_OP" and
            pll["parameters"]["CLKOP_ENABLE"] == "ENABLED", "Wrong PLL feedback/output")
    require(pll["connections"]["RST"] == constants[0] and
            pll["connections"]["CLKFB"] == pll["connections"]["CLKINTFB"], "Wrong PLL reset/feedback wiring")
    require(pll["connections"]["CLKI"] == ios["clk25"]["connections"]["O"],
            "PLL input is not connected to the oscillator pad")
    log = (output / "nextpnr.log").read_text()
    require("Input frequency of PLL 'clock_source.pll_i' is constrained to 25.0 MHz" in log and
            "Derived frequency constraint of 20.0 MHz for net clock_source.clk20" in log,
            "Missing actual 25-to-20 MHz derived constraint")
    require("Info: Program finished normally." in log, "Missing successful routing termination")
    require(not re.search(r"(?im)^\s*(warning|error):", log), "Review unexpected nextpnr warning/error")
    require(set(timing["fmax"]) == {"$glbnet$clock_source.clk20"}, "Unexpected/missing timed clock")
    fmax = timing["fmax"]["$glbnet$clock_source.clk20"]
    require(math.isfinite(fmax["achieved"]) and fmax["achieved"] >= 20 and
            abs(fmax["constraint"] - 20) < 1e-6, "Internal 20 MHz timing not met")
    groups = {(p["from"], p["to"]) for p in timing["critical_paths"]}
    clk = "posedge $glbnet$clock_source.clk20"
    require({(clk, clk), ("<async>", clk), (clk, "<async>"), ("<async>", "<async>")} <= groups,
            "Timing report omitted expected asynchronous paths")
    require(len(timing["detailed_net_timings"]) > 0, "Missing detailed net timing")
    for resource in timing["utilization"].values():
        require(0 <= resource["used"] <= resource["available"], "Device capacity exceeded")
    require(timing["utilization"]["TRELLIS_IO"]["used"] == 32 and
            timing["utilization"]["EHXPLLL"]["used"] == 1, "Wrong physical resource inventory")
    config = (output / "routed.config").read_text()
    for line in (".device LFE5U-85F", ".comment Part: LFE5U-85F-6CABGA381", ".sysconfig CONFIG_IOVOLTAGE 3.3",
                 "enum: SYSCONFIG.SLAVE_SPI_PORT DISABLE", "enum: SYSCONFIG.MASTER_SPI_PORT ENABLE",
                 "enum: SYSCONFIG.SLAVE_PARALLEL_PORT DISABLE"):
        require(line in config.splitlines(), f"Missing device/configuration setting: {line}")
    return {"pins": audit, "fmax_mhz": fmax, "pll_vco_mhz": 25 / 5 * 4 * 30,
            "utilization": timing["utilization"], "timing_groups": sorted(groups),
            "detailed_net_count": len(timing["detailed_net_timings"])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", type=Path, default=ROOT / "build/tools/oss-cad-suite")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--board-sources", type=Path, default=ROOT / "build/ulx3s-research/v3.1.7")
    args = parser.parse_args()
    output, suite = args.output_dir.resolve(), args.suite.resolve()
    require(not output.exists(), "Output exists; choose a fresh directory. Nothing overwritten.")
    lock = json.loads((HERE / "runtime-lock.json").read_text())
    require(platform.system() == lock["system"] and platform.machine() == lock["machine"],
            "This preparation build pins macOS ARM64 tools; other hosts need a separately reviewed tool lock.")
    initial = source_inventory()
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    # New preparation work is explicitly a working-tree snapshot, not a
    # claim these bytes were part of the baseline commit.
    output.mkdir(parents=True)
    started = time.monotonic()
    save(output / "inputs.json", {"commit": head, "source_sha256": initial, "runtime_lock": lock})
    for name in initial:
        target = output / "source" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / name).read_bytes())
    from verify_sources import verify_sources
    save(output / "board-source-checks.json", verify_sources(args.board_sources.resolve()))
    import sys
    sys.path.insert(0, str(ROOT))
    from experiments.mcp23017_effect_firmware import firmware
    program = firmware()
    require(len(program.words) == 63, "Expected63word demonstrated effect program")
    (output / "firmware.hex").write_text("".join(f"{word:04x}\n" for word in program.words))
    (output / "firmware_params.vh").write_text(
        f"localparam PC_STAGE_IRQ = 8'd{program.labels['stage_irq']};\n"
        f"localparam PC_TRANSMIT = 8'd{program.labels['transmit']};\n")
    save(output / "firmware.json", {"words":program.words,"labels":program.labels})
    entries, tree_hash = suite_inventory(suite)
    save(output / "suite-files.json", entries)
    require(tree_hash == lock["installed_tree_sha256"], "Installed tool bytes differ from the pinned runtime")
    commands = []

    def run(name, command):
        commands.append({"stage": name, "argv": [str(v) for v in command]})
        save(output / "commands.json", commands)
        with (output / (name + ".log")).open("w") as stream:
            result = subprocess.run(command, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT)
        require(result.returncode == 0, f"{name} failed ({result.returncode}); inspect preserved log")
        print(f"PASS: {name}", flush=True)

    binary = output / "simulation.vvp"
    run("compile", [suite / "bin/iverilog", "-g2012", "-s", "tb_mcp_wrapper_gate", "-I", output, "-o", binary,
                    *SOURCES[:3], HERE / "tb_mcp_wrapper_gate.v"])
    run("simulation", [suite / "libexec/vvp", binary, "+PROGRAM="+str(output / "firmware.hex")])
    match = re.search(r"PASS: MCP wrapper public integration \((\d+) checks\)", (output / "simulation.log").read_text())
    require(match is not None and int(match[1]) == 979, "Missing complete integration checks")
    simulation_text = (output / "simulation.log").read_text()
    expected_stages = ["two_byte_mode_0", "two_byte_mode_1", "two_byte_mode_2",
                       "policy_0", "policy_1", "async_cut_1", "async_cut_0"]
    require(re.findall(r"MCP_STAGE (\w+)", simulation_text) == expected_stages,
            "Missing wrapper behavior scenario")
    clear_latencies = [int(x) for x in re.findall(r"MCP_IRQ_CLEAR cycles=\d+ latency=(\d+)", simulation_text)]
    require(clear_latencies == [9, 9], "Missing exact byte A/B IRQ timing observations")
    quote = lambda p: '"' + str(p).replace("\\", "\\\\").replace('"', '\\"') + '"'
    script = output / "synth.ys"
    script.write_text("read_verilog " + " ".join(map(quote, SOURCES)) + "\n"
                      "synth_ecp5 -top ulx3s_mcp_top -json " + quote(output / "synth.json") + "\ncheck -assert\nstat\n")
    run("synthesis", [suite / "bin/yosys", "-s", script])
    run("nextpnr", [suite / "bin/nextpnr-ecp5", "--85k", "--package", "CABGA381", "--speed", "6",
                    "--json", output / "synth.json", "--lpf", HERE / "ulx3s_mcp.lpf", "--freq", "20", "--seed", "1",
                    "--textcfg", output / "routed.config", "--write", output / "routed.json",
                    "--report", output / "timing.json", "--detailed-timing-report"])
    package_map = json.loads((suite / "share/trellis/database/ECP5/LFE5U-85F/iodb.json").read_text())["packages"]["CABGA381"]
    audit = check_reports(output, json.loads((HERE / "pin-map.json").read_text()), package_map)
    run("ecppack", [suite / "bin/ecppack", "--compress", output / "routed.config", output / "mcp-effect-ulx3s.bit"])
    require((output / "mcp-effect-ulx3s.bit").stat().st_size > 1000, "Missing/empty bitstream")
    for name in ("THIRD_PARTY.md", "README.md", "pin-map.json", "board-sources.json"):
        (output / name).write_bytes((HERE / name).read_bytes())
    (output / "LICENSE").write_bytes((ROOT / "LICENSE").read_bytes())
    require(initial == source_inventory(), "Build sources changed during execution")
    _, final_tree = suite_inventory(suite)
    require(tree_hash == final_tree, "Runtime changed during execution")
    artifacts = {str(p.relative_to(output)): digest(p) for p in sorted(output.rglob("*")) if p.is_file()}
    save(output / "result.json", {
        "status": "pass", "baseline_commit": head, "source_state": "working-tree snapshot", "source_sha256": initial,
        "runtime_tree_sha256": tree_hash, "simulation_checks": int(match[1]),
        "simulation_stages": expected_stages, "irq_clear_cycles": clear_latencies,
        "audit": audit, "artifact_sha256": artifacts, "elapsed_seconds": time.monotonic() - started,
        "scope": "Routed FPGA preparation image plus digital public-interface simulation. Internal clock timing only. No physical board, external GPIO timing, analog PLL, CDC/MTBF or Pico firmware validation. IRQ/policy are exposed only in this separate profile.",
    })
    print(f"PASS: 20 MHz internal timing; report: {output / 'result.json'}", flush=True)


if __name__ == "__main__":
    main()
