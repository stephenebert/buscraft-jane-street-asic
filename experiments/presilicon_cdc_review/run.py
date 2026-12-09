#!/usr/bin/env python3
"""Inspect five mapped input synchronizers using frozen hosted physical views.

This is a structural and nominal-RC timing review, not metastability/MTBF proof.
It never changes the design, constraints, placement or timing exceptions.
"""
import argparse
import hashlib
import json
import math
import itertools
from pathlib import Path
import re
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[2]
TOP = "tt_um_stephen_ebert_protocol"
IMAGE = "sha256:d109140b8f17fc54f4fca998beb8124f4949404ec52e339eebd2250854a18b5a"
BASE = ROOT / "build/hosted-ci-retry-20261001/gds"
FLOW = BASE / "GDS_logs/runs/wokwi"
PDK = ROOT / "build/physical-closure-tools/pdk/ihp-sg13cmos5l"
CORNERS = ("fast_1p32V_m40C", "slow_1p08V_125C", "typ_1p20V_25C")
PAIRS = [("request", "request_meta", "request_sync")] + [
    ("input%d" % i, "core.input_meta[%d]" % i, "core.input_sync[%d]" % i)
    for i in range(4)]
SAFE_CHAIN_CELLS = {"sg13cmos5l_dlygate4sd3_1", "sg13cmos5l_dlygate4sd2_1",
                    "sg13cmos5l_buf_1", "sg13cmos5l_buf_2", "sg13cmos5l_and2_1",
                    "sg13cmos5l_or2_1"}


def need(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def bound(path, expected):
    need(sha(path) == expected, "SHA256 mismatch: " + str(path))
    return expected


def rel(path):
    return str(Path(path).resolve().relative_to(ROOT))


def quote(text):
    need(not any(c in str(text) for c in "{}\n\r"), "Unsupported Tcl identifier")
    return "{" + str(text) + "}"


def groups(text, pattern):
    for match in re.finditer(pattern, text):
        start = match.end() - 1
        depth = 0
        for end in range(start, len(text)):
            depth += (text[end] == "{") - (text[end] == "}")
            if depth == 0:
                yield match[1], text[start + 1:end]
                break
        else:
            raise ValueError("Unterminated Liberty group")


def library_directions(text):
    result = {}
    for cell, body in groups(text, r"\bcell\s*\(\s*(\S+?)\s*\)\s*\{"):
        directions = {}
        for pin, content in groups(body, r"\bpin\s*\(\s*(\S+?)\s*\)\s*\{"):
            match = re.search(r'\bdirection\s*:\s*"?(\w+)', content)
            need(match is not None, "Missing pin direction")
            directions[pin] = match[1]
        result[cell] = directions
    return result


def parse_netlist(text, directions):
    assignments = re.findall(r"\bassign\s+([^;]+);", text)
    aliases = []
    for assignment in assignments:
        match = re.fullmatch(r"\s*((?:uio_oe|uio_out|uo_out)\[\d+\])\s*=\s*([\w.\[\]\\]+)\s*", assignment)
        need(match is not None, "Unsupported net assignment requires explicit analysis")
        aliases.append(match.groups())
    outputs = re.findall(r"^\s*output\s+\[7:0\]\s+(\w+)\s*;", text, re.M)
    need(sorted(outputs) == ["uio_oe", "uio_out", "uo_out"], "Unexpected top-level output inventory")
    cells, sinks, drivers = {}, {}, {}
    for match in re.finditer(r"^\s+(sg13cmos5l_\w+)\s+(\S+)\s*\((.*?)\);", text, re.M | re.S):
        kind, name, body = match.groups()
        need(kind in directions, "Unknown mapped cell: " + kind)
        pins = {p: n.strip().lstrip("\\") for p, n in re.findall(r"\.(\w+)\s*\(([^)]+)\)", body)}
        need(name not in cells, "Duplicate cell: " + name)
        cells[name] = {"type": kind, "pins": pins}
        for pin, net in pins.items():
            direction = directions[kind].get(pin)
            need(direction in ("input", "output", "inout"), "Unknown pin direction")
            if direction == "output":
                drivers.setdefault(net, []).append((name, pin))
            elif direction == "input":
                sinks.setdefault(net, []).append((name, pin))
    for port, signal in aliases:
        sinks.setdefault(signal.lstrip("\\"), []).append(("@output:" + port, "alias"))
    need(len(cells) > 1000, "Truncated/empty mapped netlist")
    return cells, sinks, drivers


def trace_chain(first_net, second_net, cells, sinks, drivers, directions):
    def stage(net):
        found = drivers.get(net, [])
        need(len(found) == 1 and found[0][1] == "Q", "Expected one Q driver: " + net)
        cell = cells[found[0][0]]
        need(cell["type"] == "sg13cmos5l_dfrbpq_1", "Synchronizer is not retained flip-flop")
        return found[0][0]
    first, second = stage(first_net), stage(second_net)
    need(first != second, "Merged synchronizer stages")
    net, path, seen = first_net, [], set()
    while True:
        need(not re.fullmatch(r"(?:uio_oe|uio_out|uo_out)\[\d+\]", net), "Synchronizer cone drives a top output")
        need(net not in seen, "Cycle in synchronizer cone")
        seen.add(net)
        users = sinks.get(net, [])
        need(len(users) == 1, "First-stage/intermediate fanout is not one: " + net)
        name, pin = users[0]
        if name == second:
            need(pin == "D", "Chain does not terminate at second-stage D")
            break
        need(name in cells, "Synchronizer cone reaches output alias")
        cell = cells[name]
        need(cell["type"] in SAFE_CHAIN_CELLS, "Unexpected chain logic: " + cell["type"])
        outputs = [(p, n) for p, n in cell["pins"].items() if directions[cell["type"]][p] == "output"]
        need(len(outputs) == 1, "Ambiguous chain output")
        path.append({"cell": name, "input_pin": pin, **cell})
        net = outputs[0][1]
    return {"first": {"cell": first, **cells[first]}, "second": {"cell": second, **cells[second]},
            "first_stage_sink_count": len(sinks[first_net]), "intervening_cells": path}


def check_control_cone(net, expected, cells, drivers, directions):
    roots, used = set(), {}
    def evaluate(signal, values, seen):
        need(signal not in seen, "Cycle in gating cone")
        if signal in ("ena", "rst_n", "reset_release[1]"):
            roots.add(signal)
            return values[signal]
        need(len(drivers.get(signal, [])) == 1, "Gating cone reaches unexpected asynchronous/state input: " + signal)
        name, _ = drivers[signal][0]
        cell = cells[name]
        used[name] = cell
        typ = cell["type"]
        need(typ.startswith(("sg13cmos5l_buf_", "sg13cmos5l_inv_", "sg13cmos5l_dlygate", "sg13cmos5l_nand2_", "sg13cmos5l_nand3_")),
             "Unexpected reset/enable cone logic: " + typ)
        args = [evaluate(n, values, seen | {signal}) for p, n in cell["pins"].items() if directions[typ][p] == "input"]
        if "nand" in typ:
            return not all(args)
        need(len(args) == 1, "Unexpected control buffer/inverter arity")
        return not args[0] if "_inv_" in typ else args[0]
    table = []
    for bits in itertools.product((False, True), repeat=3):
        values = dict(zip(("ena", "rst_n", "reset_release[1]"), bits))
        actual = evaluate(net, values, set())
        wanted = all(bits) if expected == "enabled_qualified_reset" else not (bits[1] and bits[2])
        need(actual == wanted, "Mapped gating function differs from RTL contract")
        table.append({"inputs": values, "output": actual})
    need(roots == ({"ena", "rst_n", "reset_release[1]"} if expected == "enabled_qualified_reset" else {"rst_n", "reset_release[1]"}),
         "Unexpected gating cone roots")
    return {"net": net, "function": expected, "root_signals": sorted(roots), "cells": used, "truth_table": table}


def parse_placement(text):
    match = re.search(r"UNITS DISTANCE MICRONS (\d+)\s*;", text)
    need(match is not None, "Missing DEF units")
    units = int(match[1])
    block = text.split("COMPONENTS ", 1)[1].split("END COMPONENTS", 1)[0]
    result = {}
    for match in re.finditer(r"-\s+(\S+)\s+(\S+)([^;]*);", block):
        place = re.search(r"\+\s+(PLACED|FIXED)\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)\s+(\w+)", match[3])
        need(place is not None, "Unplaced mapped cell")
        result[match[1]] = {"type": match[2], "x_um": int(place[2]) / units,
                            "y_um": int(place[3]) / units, "orientation": place[4]}
    return result


def validate_sdc(text):
    active = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    forbidden = ("set_false_path", "set_multicycle_path", "set_disable_timing", "set_case_analysis",
                 "set_clock_groups", "set_max_delay", "set_min_delay")
    need(not any(re.search(r"\b" + name + r"\b", active) for name in forbidden), "Unexpected timing exception")
    need(len(re.findall(r"^create_clock ", active, re.M)) == 1, "Expected single clock")
    need("create_clock -name clk -period 50.0000 [get_ports {clk}]" in active, "Changed clock constraint")
    need("set_propagated_clock [get_clocks {clk}]" in active, "Clock is not propagated")
    need("set_clock_uncertainty 0.2500 clk" in active, "Changed uncertainty")
    need("set_input_delay 10.0000 -clock [get_clocks {clk}] -add_delay [get_ports {rst_n}]" in active,
         "Changed reset timing assumption")
    for command, expected_count, expected_value in (("set_input_delay", 18, 10), ("set_output_delay", 24, 10)):
        values = re.findall(r"^" + command + r"\s+([\d.]+)", active, re.M)
        need(len(values) == expected_count and all(float(v) == expected_value for v in values), "Changed IO delay inventory")
    loads = re.findall(r"^set_load -pin_load ([\d.]+)", active, re.M)
    need(len(loads) == 24 and all(float(v) == 0.006 for v in loads), "Changed load inventory")
    need(re.findall(r"^set_timing_derate -(early|late) ([\d.]+)", active, re.M) == [("early", "0.9500"), ("late", "1.0500")],
         "Changed derates")
    need(len(re.findall(r"^set_driving_cell -lib_cell sg13cmos5l_buf_4 -pin \{X\} -input_transition_rise 0.0000 -input_transition_fall 0.0000", active, re.M)) == 19,
         "Changed driver inventory")
    return {"exceptions_found": [], "clock_period_ns": 50, "clock_uncertainty_ns": 0.25,
            "reset_input_delay_ns": 10, "interconnect": "nominal RC only",
            "early_late_derates": [0.95, 1.05], "input_output_delay_ns": 10,
            "output_load_pf": 0.006, "input_driver": "sg13cmos5l_buf_4"}


def run(output, native_sta=None):
    output = output.resolve()
    need(output.is_relative_to(ROOT / "build"), "Output must be within local build directory")
    output.mkdir(parents=True, exist_ok=False)
    report = {"schema": "mapped-input-synchronizer-review-v1", "status": "incomplete",
              "inputs": {}, "commands": [], "chains": {}, "corners": {},
              "limits": ["Structural and STA review, not a metastability probability or MTBF calculation.",
                         "Three Liberty PVT corners with one nominal RC extraction, not RC min/max signoff.",
                         "Bundled loader data is intentionally unsynchronized and requires the documented stable-data handshake.",
                         "Raw asynchronous input phases and arbitrary reset release are not bounded by clock-related SDC input delays.",
                         "Block views omit final shuttle pads, package, board timing and workload-qualified power integrity."]}
    def save():
        (output / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    def bind(path, digest=None):
        value = bound(path, digest) if digest else sha(path)
        report["inputs"][rel(path)] = value
        return path
    save()
    try:
        bind(Path(__file__))
        (output / "run-snapshot.py").write_bytes(Path(__file__).read_bytes())
        receipt = json.loads(bind(ROOT / "results/hosted_ci_retry_20261001.json").read_text())
        need(receipt["status"] == "passed", "Hosted evidence is not passed")
        audit_path = ROOT / receipt["physical_audit"]["path"]
        audit = json.loads(bind(audit_path, receipt["physical_audit"]["sha256"]).read_text())
        need(audit == receipt["physical_audit"]["results"], "Embedded physical audit differs")
        for item in audit["inputs"]:
            bind(ROOT / item["path"], item["tested_sha256"])
        views = {item["kind"]: bind(ROOT / item["flow"]["path"], item["flow"]["sha256"])
                 for item in audit["layout_product_comparisons"]}
        for item in audit["key_evidence_files"]:
            bind(ROOT / item["path"], item["sha256"])
        netlist, spef = views["netlist"], views["nominal_spef"]
        sdc = bind(FLOW / "final/sdc" / (TOP + ".sdc"), "3fe3e591bc85489e96284d687bb37f508c859a21924aa0fc6cb7cce51797628e")
        placement = FLOW / "final/def" / (TOP + ".def")
        archive = next(x for x in receipt["physical_downloads"]["results"]["artifacts"] if x["file"].endswith("/GDS_logs.zip"))
        bind(ROOT / archive["file"], archive["sha256"])
        with zipfile.ZipFile(ROOT / archive["file"]) as z:
            members = [n for n in z.namelist() if n.endswith("/final/def/" + TOP + ".def")]
            need(len(members) == 1, "Ambiguous archived placement")
            bind(placement, hashlib.sha256(z.read(members[0])).hexdigest())
        resolved = json.loads((FLOW / "resolved.json").read_text())
        need(resolved["STA_CORNERS"] == ["nom_" + c for c in CORNERS], "Unexpected corner set")
        need(set(resolved["RCX_RULESETS"]) == {"nom_*"}, "Unexpected extraction scope")
        report["constraints"] = validate_sdc(sdc.read_text())
        old = json.loads(bind(ROOT / "build/reset-timing-03/report.json").read_text())
        libs = {}
        for corner in CORNERS:
            paths = [p for p in old["input_sha256"] if p.endswith(".lib") and (corner in p or
                     {"fast_1p32V_m40C": "fast_1p32V_3p6V_m40C", "slow_1p08V_125C": "slow_1p08V_3p0V_125C",
                      "typ_1p20V_25C": "typ_1p2V_3p3V_25C"}[corner] in p)]
            need(len(paths) == 2, "Expected standard-cell and IO libraries")
            libs[corner] = [bind(ROOT / p, old["input_sha256"][p]) for p in paths]
        std = next(p for p in libs[CORNERS[2]] if "stdcell" in str(p))
        directions = library_directions(std.read_text())
        cells, sinks, drivers = parse_netlist(netlist.read_text(), directions)
        positions = parse_placement(placement.read_text())
        for name, first_net, second_net in PAIRS:
            chain = trace_chain(first_net, second_net, cells, sinks, drivers, directions)
            for stage in (chain["first"], chain["second"], *chain["intervening_cells"]):
                pos = positions[stage["cell"]]
                need(stage["type"] == pos["type"], "Placement cell type differs")
                stage["placement"] = pos
            a, b = chain["first"]["placement"], chain["second"]["placement"]
            chain["stage_distance_um"] = math.hypot(a["x_um"] - b["x_um"], a["y_um"] - b["y_um"])
            chain["same_clock_leaf"] = chain["first"]["pins"]["CLK"] == chain["second"]["pins"]["CLK"]
            gates = [s for s in chain["intervening_cells"] if s["type"] in ("sg13cmos5l_and2_1", "sg13cmos5l_or2_1")]
            need(len(gates) == 1, "Expected one synchronous reset/enable gate")
            gate = gates[0]
            expected_gate = "sg13cmos5l_and2_1" if name == "request" else "sg13cmos5l_or2_1"
            need(gate["type"] == expected_gate, "Wrong synchronizer gating polarity")
            other = [n for p, n in gate["pins"].items() if p != gate["input_pin"] and directions[gate["type"]][p] == "input"]
            need(len(other) == 1, "Unexpected gating input count")
            chain["control_cone"] = check_control_cone(other[0], "enabled_qualified_reset" if name == "request" else "reset_asserted",
                                                        cells, drivers, directions)
            report["chains"][name] = chain
        report["mapped_cell_count"] = len(cells)
        if native_sta:
            native_sta = native_sta.resolve()
            bind(native_sta, "bb94bf071d4b0df570ccc5815f321aa9c1bd80982facd2afe0297c230223ef13")
            report["runtime"] = {"mode": "existing_local_native", "path": rel(native_sta),
                                 "version": subprocess.check_output([str(native_sta), "-version"], text=True).strip(),
                                 "difference": "Native OpenSTA; not the prior reset supplement's Linux container runtime."}
        else:
            endpoint = json.loads(subprocess.check_output(["docker", "context", "inspect", "desktop-linux"], text=True))[0]["Endpoints"]["docker"]["Host"]
            need(endpoint.startswith("unix://"), "Docker context must use local Unix socket")
            report["runtime"] = {"context": "desktop-linux", "endpoint": endpoint, "image": IMAGE}
            inspect = json.loads(subprocess.check_output(["docker", "--context", "desktop-linux", "image", "inspect", IMAGE], text=True))[0]
            need(inspect["Id"] == IMAGE, "Pinned image differs")
            report["runtime"]["architecture"] = inspect["Architecture"]
        for corner in CORNERS:
            folder = output / corner
            folder.mkdir()
            lines = ["read_liberty " + quote("/work/" + rel(p)) for p in libs[corner]]
            lines += ["read_verilog " + quote("/work/" + rel(netlist)), "link_design " + TOP,
                      "read_sdc " + quote("/work/" + rel(sdc)), "read_spef " + quote("/work/" + rel(spef)),
                      "set_propagated_clock [all_clocks]"]
            for name, chain in report["chains"].items():
                for delay in ("min", "max"):
                    lines.append("report_checks -from [get_pins " + quote(chain["first"]["cell"] + "/Q") +
                                 "] -to [get_pins " + quote(chain["second"]["cell"] + "/D") + "] -path_delay " + delay +
                                 " -format full_clock_expanded -fields {slew cap fanout input} -digits 6 > /audit/" + corner + "/" + name + "-" + delay + ".rpt")
            lines += ["check_setup -verbose -unconstrained_endpoints -multiple_clock -no_clock -no_input_delay -loops -generated_clocks > /audit/" + corner + "/coverage.rpt",
                      "report_clock_properties > /audit/" + corner + "/clock.rpt",
                      "report_clock_latency >> /audit/" + corner + "/clock.rpt",
                      "report_parasitic_annotation -report_unannotated > /audit/" + corner + "/annotation.rpt", "exit"]
            script = "\n".join(lines) + "\n"
            if native_sta:
                script = script.replace("/work/", str(ROOT) + "/").replace("/audit/", str(output) + "/")
            (folder / "audit.tcl").write_text(script)
            command = ["docker", "--context", "desktop-linux", "run", "--rm", "--pull", "never", "--network", "none",
                       "--mount", "type=bind,source=" + str(ROOT) + ",target=/work,readonly",
                       "--mount", "type=bind,source=" + str(output) + ",target=/audit", "--entrypoint", "bash", IMAGE,
                       "-lc", "exec sta -exit /audit/" + corner + "/audit.tcl"]
            if native_sta:
                command = [str(native_sta), "-exit", str(folder / "audit.tcl")]
            report["commands"].append(command)
            save()
            with (folder / "sta.log").open("x") as stream:
                result = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT, timeout=120)
            log = (folder / "sta.log").read_text()
            need(result.returncode == 0 and not re.search(r"(?im)^\s*(error|warning|invalid command)", log), "STA failed or warned: " + log[-2000:])
            need(not (folder / "coverage.rpt").read_text().strip(), "Unresolved timing coverage findings")
            corner_record = {"paths": {}, "files": {p.name: sha(p) for p in folder.iterdir()}}
            for name, chain in report["chains"].items():
                corner_record["paths"][name] = {}
                for delay in ("min", "max"):
                    text = (folder / (name + "-" + delay + ".rpt")).read_text()
                    values = re.findall(r"([-+]?\d+\.\d+)\s+slack \((MET|VIOLATED)\)", text)
                    need(len(values) == 1 and values[0][1] == "MET", "Missing/failed synchronizer timing path")
                    need("Startpoint: " + chain["first"]["cell"] in text and "Endpoint: " + chain["second"]["cell"] in text,
                         "Unexpected timing endpoints")
                    need(text.count("clkbuf_0_clk/X") == 2 and chain["first"]["cell"] + "/CLK" in text
                         and chain["second"]["cell"] + "/CLK" in text,
                         "Missing expanded launch/capture clock tree")
                    need(all(stage["cell"] + "/" in text for stage in chain["intervening_cells"]),
                         "Reported path omits mapped chain logic")
                    corner_record["paths"][name][delay + "_slack_ns"] = float(values[0][0])
            annotation = (folder / "annotation.rpt").read_text()
            need("Found 10 unannotated drivers." in annotation and "Found 0 partially unannotated drivers." in annotation,
                 "Unexpected parasitic annotation counts")
            nets = [n.strip() for n in annotation.split("Found 10 unannotated drivers.", 1)[1].split("Found 0 partially", 1)[0].splitlines() if n.strip()]
            need(set(nets) == {"uio_in[3]", *["clkload%d/%s" % (i, "Y" if i == 0 else "X") for i in range(9)]},
                 "Unexpected unannotated driver identities")
            for driver in nets:
                if "/" in driver:
                    name, pin = driver.split("/")
                    need(directions[cells[name]["type"]][pin] == "output", "Unannotated pin is not an output")
                    need(pin not in cells[name]["pins"], "Unannotated clock-load output is connected")
                else:
                    need(not sinks.get(driver), "Unannotated input port has a mapped sink")
            corner_record["unannotated_drivers"] = {"count": len(nets), "all_have_zero_mapped_sinks": True, "identities": nets}
            report["corners"][corner] = corner_record
            save()
        for path, digest in report["inputs"].items():
            bound(ROOT / path, digest)
        report["status"] = "passed_structural_and_nominal_rc_sta_review"
        return report
    except Exception as error:
        report["status"] = "failed"
        report["error"] = str(error)
        raise
    finally:
        save()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--native-sta", type=Path, help="Use the separately hash-pinned existing native OpenSTA binary")
    args = parser.parse_args()
    run(args.output, args.native_sta)
