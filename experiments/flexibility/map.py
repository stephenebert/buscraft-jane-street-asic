#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare complete flexibility-prototype and baseline standard-cell mappings.

This local, preliminary resource screen does not qualify timing or physical fit.
Every run requires a new output directory and keeps its source and tool receipts.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import time


ROOT = Path(__file__).resolve().parents[2]
CORE_AREA = Decimal("902417.242")
BUDGET_FRACTION = Decimal("0.60")
PORTS = {name: (direction, width) for name, direction, width in (
    ("ui_in", "input", 8), ("uo_out", "output", 8),
    ("uio_in", "input", 8), ("uio_out", "output", 8),
    ("uio_oe", "output", 8), ("ena", "input", 1),
    ("clk", "input", 1), ("rst_n", "input", 1))}
DESIGNS = {
    "baseline": {"top": "tt_um_stephen_ebert_protocol", "words": 64,
                 "engines": 1, "sources": ["src/project.v", "src/programmable_output.v"]},
    "candidate": {"top": "tt_um_stephen_ebert_flex", "words": 128,
                  "engines": 2, "sources": ["experiments/flexibility/rtl/flex_core.v",
                  "experiments/flexibility/rtl/flex_loader.v", "experiments/flexibility/rtl/flex_top.v"]},
}
LIMITS = [
    "Preliminary standard-cell mapping only; not placement, routing or physical fit.",
    "ABC's 50000 ps target is a mapper input, not a verified operating frequency.",
    "No functional equivalence, gate-level replay, power, pad, board or silicon proof.",
    "Liberty sums are library units; known library-versus-LEF discrepancies prevent treating them as certified geometry.",
    "The 60 percent comparison with recorded core area is only the declared preliminary routing-budget screen.",
]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def quote(path):
    value = str(path)
    require(not any(char in value for char in ('"', "\n", "\r", "\\")),
            "unsupported character in synthesis path")
    return '"' + value + '"'


def discover(relative):
    for parent in (ROOT, *ROOT.parents):
        candidate = parent / relative
        if candidate.exists():
            return candidate
    return None


def snapshot(source, destination, records):
    source = Path(source).resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    before = sha(source)
    shutil.copyfile(source, destination)
    require(before == sha(destination) == sha(source), "source changed while copying")
    records.append({"original": str(source), "snapshot": str(destination),
                    "sha256": before, "bytes": destination.stat().st_size})


def liberty_areas(text):
    # Cell-scope token reader adapted from our area_advantage independent auditor.
    # Quoted strings/comments cannot change brace depth; sum with Decimal.
    token = re.compile(r'/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\])*"|'
                       r'[A-Za-z_][A-Za-z0-9_.$]*|[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?|[^\s]', re.S)
    tokens = [match.group() for match in token.finditer(text)
              if not match.group().startswith(("/*", "//"))]
    areas, depth, active, cell_depth, value = {}, 0, None, None, None
    for index, item in enumerate(tokens):
        if item == "cell" and tokens[index + 1] == "(":
            require(active is None and tokens[index + 3:index + 5] == [")", "{"],
                    "unsupported or nested Liberty cell header")
            active = tokens[index + 2].strip('"')
            require(active not in areas, "duplicate Liberty cell")
            cell_depth, value = depth + 1, None
        if item == "{":
            depth += 1
        elif item == "}":
            if active is not None and depth == cell_depth:
                require(value is not None and value.is_finite() and value > 0,
                        "missing/nonpositive Liberty cell area")
                areas[active] = value
                active, cell_depth, value = None, None, None
            depth -= 1
            require(depth >= 0, "unbalanced Liberty braces")
        elif active is not None and depth == cell_depth and item == "area":
            require(tokens[index + 1] == ":" and tokens[index + 3] == ";" and value is None,
                    "malformed/duplicate cell area")
            value = Decimal(tokens[index + 2])
    require(depth == 0 and active is None and areas, "incomplete Liberty file")
    return areas


def port_contract(module):
    actual = {name: (value["direction"], len(value["bits"]))
              for name, value in module["ports"].items()}
    require(actual == PORTS, "complete Tiny Tapeout port contract missing")
    inputs = [bit for port in module["ports"].values() if port["direction"] == "input"
              for bit in port["bits"]]
    require(all(type(bit) is int for bit in inputs) and len(inputs) == len(set(inputs)),
            "constant or aliased public input")
    return {name: {"direction": value[0], "width": value[1]}
            for name, value in actual.items()}


def memory_inventory(module, spec):
    found = []
    for name, cell in module["cells"].items():
        if cell["type"] != "$mem_v2":
            continue
        pars, connections = cell["parameters"], cell["connections"]
        values = {}
        for field in ("WIDTH", "SIZE", "WR_PORTS", "RD_PORTS"):
            require(re.fullmatch("[01]+", pars[field]) is not None,
                    "nonconstant memory parameter")
            values[field.lower()] = int(pars[field], 2)
        require((values["width"], values["size"]) == (16, spec["words"]),
                "unexpected memory dimensions")
        require(values["wr_ports"] > 0 and values["rd_ports"] > 0,
                "instruction memory lacks a read/write port")
        require(set(pars["INIT"]) == {"x"} and len(pars["INIT"]) == 16 * spec["words"],
                "firmware-specialized instruction memory")
        for signal in ("WR_EN", "WR_DATA", "WR_ADDR", "WR_CLK", "RD_ADDR"):
            require(any(type(bit) is int for bit in connections[signal]),
                    "instruction memory signal specialized: " + signal)
        found.append({"name": name, **values})
    require(len(found) == spec["engines"], "wrong number of writable instruction memories")
    total = sum(item["width"] * item["size"] for item in found)
    require(total == spec["words"] * 16 * spec["engines"], "instruction capacity mismatch")
    return {"instruction_memories": found, "instruction_capacity_bits": total}


def record_tools(tool_bin):
    records = {}
    for name, arguments in (("yosys", ["-V"]), ("yosys-abc", ["-c", "version"])):
        launcher = tool_bin / name
        command = [str(launcher), *arguments]
        output = subprocess.check_output(command, text=True, stderr=subprocess.STDOUT)
        executable = tool_bin.parent / "libexec" / name
        records[name] = {"version_command": command, "version": output.strip(),
                         "launcher": str(launcher), "launcher_sha256": sha(launcher)}
        if executable.is_file():
            records[name].update(executable=str(executable), executable_sha256=sha(executable))
    return records


def map_design(output, name, spec, sources, library, tool_bin, areas):
    folder = output / name
    folder.mkdir()
    constraint = folder / "abc.constr"
    constraint.write_text("set_driving_cell sg13cmos5l_buf_4\nset_load 5\n")
    top = spec["top"]
    script = ["read_verilog -sv " + " ".join(quote(path) for path in sources),
              "hierarchy -check -top " + top, "proc", "flatten", "memory_collect",
              "write_json " + quote(folder / "memory.json"),
              "synth -top " + top + " -flatten -noabc", "delete t:$scopeinfo", "check -assert",
              "dfflibmap -liberty " + quote(library),
              "abc -exe " + quote(tool_bin / "yosys-abc") + " -liberty " + quote(library)
              + " -constr " + quote(constraint) + " -D 50000", "clean",
              "read_liberty -lib " + quote(library), "check -assert",
              "tee -o " + quote(folder / "stat.json") + " stat -json -liberty " + quote(library),
              "write_json " + quote(folder / "mapped.json"),
              "write_verilog -noattr -noexpr -nodec " + quote(folder / "mapped.v")]
    (folder / "map.ys").write_text("\n".join(script) + "\n")
    command = [str(tool_bin / "yosys"), "-Q", "-T", "-l", str(folder / "yosys.log"),
               "-s", str(folder / "map.ys")]
    save(folder / "command.json", {"argv": command, "cwd": str(ROOT)})
    started = time.monotonic()
    with (folder / "stdout.log").open("w") as stream:
        process = subprocess.run(command, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT)
    save(folder / "execution.json", {"returncode": process.returncode,
                                     "elapsed_seconds": time.monotonic() - started})
    require(process.returncode == 0, "mapping failed; see " + str(folder / "stdout.log"))
    before = json.loads((folder / "memory.json").read_text())["modules"][top]
    ports = port_contract(before)
    memory = memory_inventory(before, spec)
    save(folder / "memory-inventory.json", memory)
    after = json.loads((folder / "mapped.json").read_text())["modules"][top]
    require(port_contract(after) == ports, "port contract changed in mapping")
    require(not after.get("memories") and not after.get("processes"),
            "unmapped memory/process remains")
    counts = Counter(cell["type"] for cell in after["cells"].values())
    require(counts and not set(counts) - set(areas), "generic or unknown mapped cells remain")
    total = sum((areas[cell] * count for cell, count in counts.items()), Decimal(0))
    stat = json.loads((folder / "stat.json").read_text())
    stats = stat["modules"]["\\" + top]
    require(stats["num_cells_by_type"] == dict(counts) and stats["num_cells"] == sum(counts.values()),
            "mapped inventory differs from Yosys statistics")
    require(stats["num_memories"] == stats["num_memory_bits"] == stats["num_processes"] == 0,
            "Yosys statistics retain unmapped state")
    require(abs(Decimal(str(stats["area"])) - total) <= Decimal("0.00001"),
            "independent Liberty sum differs from Yosys statistics")
    result = {"status": "mapped", "top": top, "cell_count": sum(counts.values()),
              "cell_counts": dict(sorted(counts.items())), "summed_liberty_area_units": str(total),
              "yosys_reported_area": stats["area"], "public_ports": ports, **memory,
              "generic_cells_remaining": 0, "abc_delay_target_ps": 50000,
              "artifacts": {path.name: sha(path) for path in folder.iterdir() if path.is_file()}}
    save(folder / "result.json", result)
    print(name + ": " + str(sum(counts.values())) + " cells, " + str(total) + " Liberty area units", flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tools", type=Path, help="native OSS CAD suite root or bin directory")
    parser.add_argument("--pdk", type=Path, help="PDK root or its ihp-sg13cmos5l directory")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    tools = args.tools or discover("build/tools/oss-cad-suite")
    pdk = args.pdk or discover("build/physical-closure-tools/pdk")
    require(tools is not None and pdk is not None, "local tools/PDK not found; supply --tools and --pdk")
    tools, pdk = tools.resolve(), pdk.resolve()
    tool_bin = tools if (tools / "yosys").is_file() else tools / "bin"
    pdk_name = pdk if pdk.name == "ihp-sg13cmos5l" else pdk / "ihp-sg13cmos5l"
    library_source = pdk_name / "libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib"
    required = [library_source, tool_bin / "yosys", tool_bin / "yosys-abc", ROOT / "experiments/flexibility/plan.md"]
    required += [ROOT / name for spec in DESIGNS.values() for name in spec["sources"]]
    require(all(path.is_file() for path in required),
            "missing input: " + ", ".join(str(path) for path in required if not path.is_file()))
    output = args.output.resolve()
    require(ROOT / "build" in output.parents, "output must be a new directory under repository build/")
    require(not output.exists(), "output exists; refusing to replace evidence")
    output.mkdir(parents=True)
    records, results = [], {}
    try:
        snapshot(Path(__file__), output / "runner.py", records)
        snapshot(ROOT / "experiments/flexibility/plan.md", output / "plan.md", records)
        snapshot(ROOT / "LICENSE", output / "SOURCE-LICENSE", records)
        library = output / "library.lib"
        snapshot(library_source, library, records)
        if (pdk / "LICENSE").is_file():
            snapshot(pdk / "LICENSE", output / "PDK-LICENSE", records)
        sources = {}
        for name, spec in DESIGNS.items():
            sources[name] = []
            for source in spec["sources"]:
                destination = output / "source" / name / source
                snapshot(ROOT / source, destination, records)
                sources[name].append(destination)
        save(output / "provenance.json", {"files": records})
        tools_record = record_tools(tool_bin)
        save(output / "tools.json", tools_record)
        areas = liberty_areas(library.read_text())
        save(output / "cell-areas.json", {name: str(value) for name, value in sorted(areas.items())})
        for name, spec in DESIGNS.items():
            results[name] = map_design(output, name, spec, sources[name], library, tool_bin, areas)
        for record in records:
            require(sha(record["original"]) == sha(record["snapshot"]) == record["sha256"],
                    "an input changed during the experiment")
        for record in tools_record.values():
            require(sha(record["launcher"]) == record["launcher_sha256"], "tool launcher changed")
            if "executable" in record:
                require(sha(record["executable"]) == record["executable_sha256"], "tool binary changed")
        baseline = Decimal(results["baseline"]["summed_liberty_area_units"])
        candidate = Decimal(results["candidate"]["summed_liberty_area_units"])
        passed = candidate < CORE_AREA * BUDGET_FRACTION
        report = {"schema": "flexibility-preliminary-mapping-v1",
                  "status": "screen_passed" if passed else "screen_failed",
                  "completed_at_utc": datetime.now(timezone.utc).isoformat(),
                  "mapping_results": results, "candidate_to_baseline_area_ratio": str(candidate / baseline),
                  "recorded_core_area_um2": str(CORE_AREA), "screen_fraction": str(BUDGET_FRACTION),
                  "preliminary_numeric_area_ceiling": str(CORE_AREA * BUDGET_FRACTION),
                  "candidate_numeric_fraction_of_core": str(candidate / CORE_AREA),
                  "screen_passed": passed, "functional_equivalence_verified": False,
                  "timing_closure_verified": False, "physical_fit_verified": False,
                  "limits": LIMITS, "artifacts": {str(path.relative_to(output)): sha(path)
                  for path in sorted(output.rglob("*")) if path.is_file()}}
        save(output / "result.json", report)
        print(json.dumps({key: report[key] for key in ("status", "candidate_to_baseline_area_ratio",
                         "candidate_numeric_fraction_of_core", "physical_fit_verified")}, indent=2))
        return 0 if passed else 1
    except Exception as exc:
        save(output / "failure.json", {"exception": type(exc).__name__, "message": str(exc),
                                       "completed_mappings": list(results)})
        raise


if __name__ == "__main__":
    raise SystemExit(main())
