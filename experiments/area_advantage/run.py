#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Map complete unchanged programmable chips under the frozen area plan.

No firmware is compiled into either chip. ABC delay requests are mapping
parameters, not proof of timing closure or functional netlist equivalence.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]
PLAN = ROOT / "experiments/area_advantage/plan.json"
SUITE = ROOT / "build/tools/oss-cad-suite"
TEMPO = ROOT / "build/robust-trigger-native-tempo-02/source/vendor"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def quote(path):
    value = str(path)
    if '"' in value or "\n" in value:
        raise ValueError("unsupported synthesis path")
    return '"' + value + '"'


def relative(path):
    return str(Path(path).resolve().relative_to(ROOT))


def copy_bound(source, destination, records):
    source, destination = Path(source), Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
    digest = sha(source)
    if sha(destination) != digest:
        raise ValueError("snapshot mismatch")
    records.append({"original": relative(source), "snapshot": str(destination),
                    "sha256": digest})


def checked(source, expected):
    if sha(source) != expected:
        raise ValueError(f"bound source mismatch: {source}")


def library_areas(path):
    # Cell area appears at cell scope, before any nested pin/timing tables.
    text = Path(path).read_text()
    result = {}
    for match in re.finditer(r"\bcell\s*\(\s*([^\s)]+)\s*\)\s*\{", text):
        start = match.end()
        depth, end = 1, start
        while depth:
            if end >= len(text):
                raise ValueError("unterminated Liberty cell")
            depth += (text[end] == "{") - (text[end] == "}")
            end += 1
        area = re.search(r"\barea\s*:\s*([\d.eE+-]+)\s*;", text[start:end-1])
        if area is None:
            raise ValueError("cell lacks area")
        result[match.group(1).strip('"')] = float(area.group(1))
    if not result:
        raise ValueError("empty Liberty inventory")
    return result


def memory_inventory(module, implementation, expected):
    inventory = []
    for name, cell in module["cells"].items():
        if cell["type"] != "$mem_v2":
            continue
        parameters = cell["parameters"]
        record = {"name": name, "memid": parameters["MEMID"],
                  **{field.lower(): int(parameters[field], 2)
                     for field in ("WIDTH", "SIZE", "WR_PORTS", "RD_PORTS")}}
        inventory.append(record)
    names = {"ours": {"core.program_memory"}, "tempo": {"program0", "program1"}}[implementation]
    instructions = [item for item in inventory if item["name"].lstrip("\\") in names]
    if len(instructions) != len(names):
        raise ValueError(f"missing writable instruction memories: {inventory}")
    if any(item["wr_ports"] < 1 or item["rd_ports"] < 1 for item in instructions):
        raise ValueError("instruction memory has no read/write port")
    total = sum(item["size"] * item["width"] for item in instructions)
    if total != expected:
        raise ValueError(f"instruction capacity {total}, expected {expected}")
    return {"all_memories": inventory, "instruction_memories": instructions,
            "instruction_capacity_bits": total}


def port_contract(module):
    return {name: {"direction": port["direction"], "width": len(port["bits"])}
            for name, port in module["ports"].items()}


def map_one(output, implementation, target, config, sources, library, tool_bin):
    folder = output / f"{implementation}-d{target}"
    folder.mkdir()
    (folder / "abc.constr").write_text("set_driving_cell sg13cmos5l_buf_4\nset_load 5\n")
    top = config["top"]
    script = [
        "read_verilog -sv " + " ".join(quote(path) for path in sources),
        f"hierarchy -check -top {top}",
        "proc", "flatten", "memory_collect",
        "write_json " + quote(folder / "memory.json"),
        f"synth -top {top} -flatten -noabc",
        "delete t:$scopeinfo", "check -assert",
        "dfflibmap -liberty " + quote(library),
        "abc -exe " + quote(tool_bin / "yosys-abc") + " -liberty " + quote(library)
        + " -constr " + quote(folder / "abc.constr") + f" -D {target}",
        "clean", "read_liberty -lib " + quote(library), "check -assert",
        "tee -o " + quote(folder / "stat.json") + " stat -json -liberty " + quote(library),
        "write_json " + quote(folder / "mapped.json"),
        "write_verilog -noattr -noexpr -nodec " + quote(folder / "mapped.v"),
    ]
    (folder / "map.ys").write_text("\n".join(script) + "\n")
    command = [str(tool_bin / "yosys"), "-Q", "-T", "-l", str(folder / "yosys.log"),
               "-s", str(folder / "map.ys")]
    save(folder / "command.json", {"argv": command, "cwd": str(ROOT)})
    started = time.monotonic()
    print(f"Mapping {implementation}, ABC target {target} ps", flush=True)
    with (folder / "stdout.log").open("w") as log:
        process = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
    execution = {"returncode": process.returncode, "elapsed_seconds": time.monotonic()-started}
    save(folder / "execution.json", execution)
    if process.returncode:
        raise RuntimeError(f"mapping failed; retained {folder / 'stdout.log'}")
    memory = json.loads((folder / "memory.json").read_text())["modules"][top]
    inventory = memory_inventory(memory, implementation, config["instruction_capacity_bits"])
    save(folder / "memory-inventory.json", inventory)
    mapped = json.loads((folder / "mapped.json").read_text())["modules"][top]
    if port_contract(memory) != port_contract(mapped):
        raise ValueError("public ports changed during mapping")
    expected_ports = {name: {"direction": direction, "width": width} for name, direction, width in (
        ("ui_in", "input", 8), ("uo_out", "output", 8), ("uio_in", "input", 8),
        ("uio_out", "output", 8), ("uio_oe", "output", 8), ("ena", "input", 1),
        ("clk", "input", 1), ("rst_n", "input", 1))}
    if port_contract(mapped) != expected_ports:
        raise ValueError("unexpected Tiny Tapeout port contract")
    areas = library_areas(library)
    counts = Counter(cell["type"] for cell in mapped["cells"].values())
    if set(counts) - set(areas):
        raise ValueError(f"unmapped or unknown cells: {set(counts)-set(areas)}")
    area = sum(areas[cell] * count for cell, count in counts.items())
    stat = json.loads((folder / "stat.json").read_text())
    stats_module = stat["modules"]["\\" + top]
    if stats_module["num_cells_by_type"] != dict(counts):
        raise ValueError("Yosys statistic differs from mapped cell inventory")
    if abs(stats_module["area"] - area) > 0.01:
        raise ValueError("Yosys area differs from Liberty sum")
    result = {"schema": "whole-chip-area-mapping-v1", "status": "mapped",
              "implementation": implementation, "top": top, "abc_delay_target_ps": target,
              "mapped_area_um2": area, "yosys_area_um2": stats_module["area"],
              "cell_count": sum(counts.values()), "cell_counts": dict(counts),
              "public_ports": port_contract(mapped), **inventory,
              "functional_equivalence_verified": False, "timing_closure_verified": False,
              "artifacts": {path.name: sha(path) for path in folder.iterdir() if path.is_file()}}
    save(folder / "result.json", result)
    print(f"{implementation} {target}: {sum(counts.values())} cells, {area:.4f} um^2", flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    output.relative_to(ROOT / "build")
    if output.exists():
        raise ValueError("output already exists; no evidence overwritten")
    output.mkdir(parents=True)
    records = []
    copy_bound(PLAN, output / "plan.json", records)
    plan = json.loads((output / "plan.json").read_text())
    copy_bound(Path(__file__), output / "runner.py", records)
    copy_bound(ROOT / "LICENSE", output / "RUNNER-LICENSE", records)
    source_lock = ROOT / plan["comparator"]["source_lock"]
    copy_bound(source_lock, output / "source-lock.json", records)
    lock = json.loads(source_lock.read_text())
    if lock["revision"] != plan["comparator"]["revision"]:
        raise ValueError("Tempo revision disagrees with plan")
    evidence = ROOT / "results/robust_trigger.json"
    copy_bound(evidence, output / "task-evidence/robust_trigger.json", records)
    receipt = json.loads(evidence.read_text())
    task_manifests = {}
    for stage in ("qualification", "native"):
        for implementation in ("ours", "tempo"):
            case = receipt[stage][implementation]
            for key in ("audit", "observations"):
                ref = case[key]
                path = ROOT / ref["path"]
                checked(path, ref["sha256"])
                copy_bound(path, output / "task-evidence" / stage / implementation / (key + ".json"), records)
            manifest_path = ROOT / case["directory"] / "source-manifest.json"
            audit = json.loads((ROOT / case["audit"]["path"]).read_text())
            manifest_sha = audit["source_manifest_sha256"] if stage == "qualification" else audit["artifact_sha256"]["source-manifest.json"]
            checked(manifest_path, manifest_sha)
            copy_bound(manifest_path, output / "task-evidence" / stage / implementation / "source-manifest.json", records)
            task_manifests[stage, implementation] = json.loads(manifest_path.read_text())
    sources = {"ours": [], "tempo": []}
    for relative_source in plan["candidate"]["sources"]:
        path = ROOT / relative_source
        for stage in ("qualification", "native"):
            checked(path, task_manifests[stage, "ours"][relative_source])
        destination = output / "source/ours" / relative_source
        copy_bound(path, destination, records)
        sources["ours"].append(destination)
    copy_bound(ROOT / "LICENSE", output / "source/ours/LICENSE", records)
    for locked_path, spec in lock["files"].items():
        relative_source = Path(locked_path).relative_to("protocol_emulator")
        if relative_source.suffix != ".v" and str(relative_source) != "LICENSE":
            continue
        path = TEMPO / relative_source
        checked(path, spec["sha256"])
        for stage in ("qualification", "native"):
            checked(path, task_manifests[stage, "tempo"]["vendor/" + str(relative_source)])
        destination = output / "source/tempo" / relative_source
        copy_bound(path, destination, records)
        if relative_source.suffix == ".v":
            sources["tempo"].append(destination)
    library = output / "library.lib"
    copy_bound(ROOT / plan["library"], library, records)
    copy_bound(ROOT / "build/physical-closure-tools/pdk/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lef/sg13cmos5l_stdcell.lef", output / "cells.lef", records)
    copy_bound(ROOT / "build/physical-closure-tools/pdk/LICENSE", output / "PDK-LICENSE", records)
    tools = {}
    for name, arguments in (("yosys", ["-V"]), ("yosys-abc", ["-c", "version"])):
        executable, launcher = SUITE / "libexec" / name, SUITE / "bin" / name
        version = subprocess.check_output([str(launcher), *arguments], text=True, stderr=subprocess.STDOUT)
        tools[name] = {"version": version.strip(), "launcher": relative(launcher),
                       "launcher_sha256": sha(launcher), "executable": relative(executable),
                       "executable_sha256": sha(executable)}
    save(output / "tools.json", tools)
    save(output / "provenance.json", {"files": records})
    results = []
    try:
        for target in plan["mapping"]["abc_delay_target_ps"]:
            for implementation, key in (("ours", "candidate"), ("tempo", "comparator")):
                results.append(map_one(output, implementation, target, plan[key], sources[implementation], library, SUITE / "bin"))
        for record in records:
            checked(ROOT / record["original"], record["sha256"])
            checked(record["snapshot"], record["sha256"])
        for tool in tools.values():
            checked(ROOT / tool["launcher"], tool["launcher_sha256"])
            checked(ROOT / tool["executable"], tool["executable_sha256"])
        comparison = []
        for target in plan["mapping"]["abc_delay_target_ps"]:
            pair = {result["implementation"]: result for result in results if result["abc_delay_target_ps"] == target}
            reduction = 1 - pair["ours"]["mapped_area_um2"] / pair["tempo"]["mapped_area_um2"]
            comparison.append({"abc_delay_target_ps": target, "area_reduction_fraction": reduction,
                               "meets_declared_materiality_threshold": reduction >= plan["acceptance"]["minimum_area_reduction_fraction"]})
        result = {"schema": "whole-chip-area-comparison-v1", "status": "mapped_pending_independent_audit",
                  "completed_at_utc": datetime.now(timezone.utc).isoformat(),
                  "plan_sha256": sha(output / "plan.json"), "sources_unchanged": True,
                  "mapping_results": results, "comparison": comparison,
                  "independent_audit_passed": False, "limits": plan["limits"],
                  "artifacts": {relative(path): sha(path) for path in sorted(output.rglob("*")) if path.is_file()}}
        save(output / "result.json", result)
    except Exception as exc:
        save(output / "failure.json", {"exception": type(exc).__name__, "message": str(exc),
                                       "completed_mappings": len(results)})
        raise


if __name__ == "__main__":
    main()
