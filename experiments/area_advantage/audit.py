#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Independent inventory audit for the predeclared complete-chip area study.

This reader does not import the experiment runner. It checks saved synthesis
artifacts and their provenance; it does not prove synthesis equivalence or STA.
"""
from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import shlex

ROOT = Path(__file__).resolve().parents[2]
PLAN_SHA256 = "8e00f9bd636e8044ac2b535b01eef31c2a5bd8ca39db3c34491c949bccb6ebdc"
TASK_SHA256 = "20d5e102259c6fe6beeb09fca20c30a412ff8a00f2e7c7241836b2f3af0f90d8"
PORTS = {name: (direction, width) for name, direction, width in (
    ("ui_in", "input", 8), ("uo_out", "output", 8),
    ("uio_in", "input", 8), ("uio_out", "output", 8),
    ("uio_oe", "output", 8), ("ena", "input", 1),
    ("clk", "input", 1), ("rst_n", "input", 1))}
SOURCE_HASHES = {
    "ours/src/project.v": "d761b29cf37bff2ba279a21dd6c356adc9a19d249278ea2dc0afb794e704904c",
    "ours/src/programmable_output.v": "c8301dd599873c0a52191b9777cffdf721e52d1c5760f30e5cb931a39f891f7a",
    "tempo/src/tt_um_protocol_emulator.v": "9fe37c88a66fe2d29199c7369414f09d7de2386c08071b1d5f0356340ff7ffbc",
    "tempo/src/tempo_core.v": "bebf84addbd0ed6131f4051b37f2668e27a4d363a180b98699dd395591578447",
    "tempo/src/tempo_fifo.v": "bdc3ef57493d891d0cef0525be956996d7d98d51688739dfdba6d85bf77cc183",
}
MAPPING_ARTIFACTS = {"abc.constr", "command.json", "execution.json", "map.ys", "mapped.json",
                     "mapped.v", "memory-inventory.json", "memory.json", "stat.json", "stdout.log", "yosys.log"}


class AuditError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise AuditError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def check_hash(path, expected):
    require(sha(path) == expected, f"hash mismatch: {path}")


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def liberty_areas(text):
    """Scan tokens, accepting area only at the direct cell-group depth.

    Comments/quoted strings are single tokens; braces and the word 'area'
    inside them cannot change group scope. Decimal arithmetic avoids summing
    the runner's floating point approximations.
    """
    token = re.compile(r'/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\])*"|'
                       r'[A-Za-z_][A-Za-z0-9_.$]*|[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?|[^\s]', re.S)
    tokens = [m.group() for m in token.finditer(text)
              if not m.group().startswith(("/*", "//"))]
    areas, depth, active, cell_depth, value = {}, 0, None, None, None
    i = 0
    while i < len(tokens):
        item = tokens[i]
        if item == "cell" and tokens[i+1] == "(":
            require(active is None, "nested Liberty cell")
            require(tokens[i+3:i+5] == [")", "{"], "unsupported Liberty cell header")
            active = tokens[i+2].strip('"')
            require(active not in areas, "duplicate Liberty cell")
            cell_depth, value = depth + 1, None
            i += 4
            item = "{"
        if item == "{":
            depth += 1
        elif item == "}":
            if active is not None and depth == cell_depth:
                require(value is not None and value.is_finite() and value > 0,
                        f"missing/nonpositive cell area: {active}")
                areas[active] = value
                active, cell_depth, value = None, None, None
            depth -= 1
            require(depth >= 0, "unbalanced Liberty braces")
        elif active is not None and depth == cell_depth and item == "area":
            require(tokens[i+1] == ":" and tokens[i+3] == ";" and value is None,
                    "malformed/duplicate direct cell area")
            value = Decimal(tokens[i+2])
        i += 1
    require(depth == 0 and active is None and len(areas) > 0, "incomplete Liberty file")
    return areas


def lef_sizes(text):
    # LEF physical macro SIZE lengths are in micrometers. Ignore pin ENDs:
    # the macro closes only at an END naming that exact macro.
    sizes = {}
    for match in re.finditer(r"(?m)^MACRO\s+(\S+)\s*$", text):
        name = match.group(1)
        end = re.search(r"(?m)^END\s+" + re.escape(name) + r"\s*$", text[match.end():])
        require(end is not None and name not in sizes, "missing/duplicate LEF macro end")
        body = text[match.end():match.end()+end.start()]
        size = re.findall(r"(?m)^\s*SIZE\s+([\d.]+)\s+BY\s+([\d.]+)\s*;", body)
        require(len(size) == 1, f"missing/duplicate LEF SIZE: {name}")
        sizes[name] = tuple(Decimal(v) for v in size[0])
    require(bool(sizes), "empty LEF macro inventory")
    return sizes


def check_ports(module):
    ports = module["ports"]
    actual = {name: (spec["direction"], len(spec["bits"])) for name, spec in ports.items()}
    require(actual == PORTS, "Tiny Tapeout public-port contract changed")
    inputs = [bit for spec in ports.values() if spec["direction"] == "input" for bit in spec["bits"]]
    require(all(type(bit) is int for bit in inputs), "top-level input tied to a constant")
    require(len(inputs) == len(set(inputs)), "aliased top-level inputs")
    return {name: {"direction": direction, "width": width}
            for name, (direction, width) in actual.items()}


def integer_parameter(parameters, name):
    value = parameters[name]
    require(isinstance(value, str) and re.fullmatch("[01]+", value) is not None,
            f"nonconstant/incomplete memory parameter {name}")
    return int(value, 2)


def check_memories(module, implementation):
    required = {"ours": {"core.program_memory": (16, 64)},
                "tempo": {"program0": (24, 64), "program1": (24, 64)}}[implementation]
    found = {}
    for name, cell in module["cells"].items():
        clean = name.lstrip("\\")
        if clean not in required:
            continue
        require(cell["type"] == "$mem_v2", "instruction storage is not a collected writable memory")
        pars, conns = cell["parameters"], cell["connections"]
        width, size = integer_parameter(pars, "WIDTH"), integer_parameter(pars, "SIZE")
        require((width, size) == required[clean], "instruction memory size/width changed")
        require(integer_parameter(pars, "WR_PORTS") > 0 and integer_parameter(pars, "RD_PORTS") > 0,
                "instruction memory lost a read/write port")
        for signal in ("WR_EN", "WR_DATA", "WR_ADDR", "WR_CLK", "RD_ADDR"):
            require(any(type(bit) is int for bit in conns[signal]),
                    f"instruction memory {signal} specialized to constants")
        require(set(pars["INIT"]) == {"x"} and len(pars["INIT"]) == width * size,
                "instruction memory has specialized initialization")
        found[clean] = {"width": width, "size": size,
                        "write_ports": integer_parameter(pars, "WR_PORTS"),
                        "read_ports": integer_parameter(pars, "RD_PORTS")}
    require(set(found) == set(required), "missing instruction memory")
    total = sum(v["width"] * v["size"] for v in found.values())
    require(total == {"ours": 1024, "tempo": 3072}[implementation], "instruction capacity mismatch")
    return {"instruction_memories": found, "instruction_capacity_bits": total}


def check_inventory(module, statistics, top, areas, sizes):
    require(not module.get("memories") and not module.get("processes"), "unmapped memory/process remains")
    counts = Counter(cell["type"] for cell in module["cells"].values())
    require(bool(counts), "empty mapped implementation")
    require(not (set(counts) - set(areas)), "unknown/unmapped standard-cell type")
    require(not (set(counts) - set(sizes)), "mapped cell lacks corresponding LEF geometry")
    geometry_mismatches = [
        {"cell": cell, "instances": counts[cell], "liberty_area": str(areas[cell]),
         "lef_width_um": str(sizes[cell][0]), "lef_height_um": str(sizes[cell][1]),
         "lef_size_product_um2": str(sizes[cell][0] * sizes[cell][1])}
        for cell in sorted(counts) if areas[cell] != sizes[cell][0] * sizes[cell][1]]
    total = sum((areas[cell] * count for cell, count in counts.items()), Decimal(0))
    geometry_total = sum((sizes[cell][0] * sizes[cell][1] * count for cell, count in counts.items()), Decimal(0))
    stats = statistics["modules"]["\\" + top]
    require(stats["num_cells_by_type"] == dict(counts), "cell-type inventory disagrees with synthesis stat")
    require(stats["num_cells"] == sum(counts.values()), "total cell count disagrees with synthesis stat")
    require(stats["num_memories"] == 0 and stats["num_memory_bits"] == 0
            and stats["num_processes"] == 0, "synthesis statistic contains unmapped storage/process")
    require(abs(Decimal(str(stats["area"])) - total) <= Decimal("0.00001"),
            "independent area disagrees with synthesis stat")
    if "design" in statistics:
        design = statistics["design"]
        require(design["num_cells"] == sum(counts.values()), "whole-design cells differ from complete top")
        require(design["num_cells_by_type"] == dict(counts), "whole-design inventory differs from complete top")
        if "area" in design:
            require(abs(Decimal(str(design["area"])) - total) <= Decimal("0.00001"),
                    "whole-design area differs from complete top")
    return {"cell_count": sum(counts.values()), "cell_counts": dict(sorted(counts.items())),
            "area_library_units_exact_decimal": str(total), "area_library_units": float(total),
            "lef_geometry_checked_types": len(counts), "lef_geometry_mismatches": geometry_mismatches,
            "post_result_geometry_diagnostic": {"sum_lef_size_products_um2": str(geometry_total),
                                                "lef_minus_liberty_total": str(geometry_total - total)}}


def check_script(directory, implementation, top, target, sources, tools):
    lines = [shlex.split(line) for line in (directory / "map.ys").read_text().splitlines()]
    lib = str(directory.parent / "library.lib")
    folder = str(directory)
    expected = [
        ["read_verilog", "-sv", *sources], ["hierarchy", "-check", "-top", top],
        ["proc"], ["flatten"], ["memory_collect"], ["write_json", folder + "/memory.json"],
        ["synth", "-top", top, "-flatten", "-noabc"], ["delete", "t:$scopeinfo"],
        ["check", "-assert"], ["dfflibmap", "-liberty", lib],
        ["abc", "-exe", str(ROOT / tools["yosys-abc"]["launcher"]), "-liberty", lib,
         "-constr", folder + "/abc.constr", "-D", str(target)],
        ["clean"], ["read_liberty", "-lib", lib], ["check", "-assert"],
        ["tee", "-o", folder + "/stat.json", "stat", "-json", "-liberty", lib],
        ["write_json", folder + "/mapped.json"],
        ["write_verilog", "-noattr", "-noexpr", "-nodec", folder + "/mapped.v"],
    ]
    require(lines == expected, "mapping script differs from complete unspecialized paired flow")
    require((directory / "abc.constr").read_text() ==
            "set_driving_cell sg13cmos5l_buf_4\nset_load 5\n", "ABC drive/load constraints changed")
    command = read(directory / "command.json")
    require(command == {"argv": [str(ROOT / tools["yosys"]["launcher"]), "-Q", "-T", "-l",
                                 folder + "/yosys.log", "-s", folder + "/map.ys"], "cwd": str(ROOT)},
            "actual recorded tool command mismatch")
    require(read(directory / "execution.json")["returncode"] == 0, "mapping process did not succeed")


def check_task_evidence(directory):
    evidence = directory / "task-evidence"
    check_hash(evidence / "robust_trigger.json", TASK_SHA256)
    check_hash(ROOT / "results/robust_trigger.json", TASK_SHA256)
    receipt = read(evidence / "robust_trigger.json")
    require(receipt["superiority_established"] is False, "historical comparison result relabeled")
    for stage, cases in (("qualification", 112), ("native", 84)):
        for implementation in ("ours", "tempo"):
            entry = receipt[stage][implementation]
            require(entry["passed_cases"] == cases and entry["failed_cases"] == 0,
                    "task qualification receipt mismatch")
            branch = evidence / stage / implementation
            for kind in ("audit", "observations"):
                check_hash(branch / (kind + ".json"), entry[kind]["sha256"])
            audit = read(branch / "audit.json")
            manifest_sha = (audit["source_manifest_sha256"] if stage == "qualification"
                            else audit["artifact_sha256"]["source-manifest.json"])
            check_hash(branch / "source-manifest.json", manifest_sha)
            manifest = read(branch / "source-manifest.json")
            for key, digest in SOURCE_HASHES.items():
                if not key.startswith(implementation + "/"):
                    continue
                short = key.split("/", 1)[1]
                task_key = short if implementation == "ours" else "vendor/" + short
                require(manifest[task_key] == digest, "mapped source is not the task-qualified source")
    return {"qualification_cases_per_implementation": 112, "native_cases_per_implementation": 84,
            "prior_superiority_established": False, "receipt_sha256": TASK_SHA256}


def audit(directory):
    directory = Path(directory).resolve()
    check_hash(directory / "plan.json", PLAN_SHA256)
    check_hash(ROOT / "experiments/area_advantage/plan.json", PLAN_SHA256)
    plan = read(directory / "plan.json")
    provenance = read(directory / "provenance.json")
    snapshots = {}
    for record in provenance["files"]:
        path = Path(record["snapshot"])
        require(path.is_relative_to(directory), "provenance snapshot outside result")
        require(str(path) not in snapshots, "duplicate source snapshot")
        check_hash(path, record["sha256"])
        check_hash(ROOT / record["original"], record["sha256"])
        snapshots[str(path)] = record["sha256"]
    required_snapshots = {"plan.json", "runner.py", "RUNNER-LICENSE", "source-lock.json", "library.lib",
                          "cells.lef", "PDK-LICENSE", "task-evidence/robust_trigger.json",
                          "source/ours/LICENSE", "source/tempo/LICENSE"}
    required_snapshots.update("source/" + key for key in SOURCE_HASHES)
    for stage in ("qualification", "native"):
        for implementation in ("ours", "tempo"):
            required_snapshots.update(f"task-evidence/{stage}/{implementation}/{name}.json"
                                      for name in ("audit", "observations", "source-manifest"))
    require(set(snapshots) == {str(directory / name) for name in required_snapshots},
            "provenance snapshot inventory differs from full required input set")
    for key, digest in SOURCE_HASHES.items():
        check_hash(directory / "source" / key, digest)
    lock = read(directory / "source-lock.json")
    require(lock["revision"] == "65e0a742c1f91ac730c137afea5e154287267d67", "competitor revision changed")
    for key, digest in SOURCE_HASHES.items():
        if key.startswith("tempo/"):
            require(lock["files"]["protocol_emulator/" + key.split("/", 1)[1]]["sha256"] == digest,
                    "competitor source lock differs from measured implementation")
    tools = read(directory / "tools.json")
    require(set(tools) == {"yosys", "yosys-abc"}, "unrecorded tool set")
    for tool in tools.values():
        check_hash(ROOT / tool["launcher"], tool["launcher_sha256"])
        check_hash(ROOT / tool["executable"], tool["executable_sha256"])
        require(bool(tool["version"]), "missing tool version")
    areas = liberty_areas((directory / "library.lib").read_text())
    sizes = lef_sizes((directory / "cells.lef").read_text())
    task = check_task_evidence(directory)
    result = read(directory / "result.json")
    require(result["schema"] == "whole-chip-area-comparison-v1" and
            result["status"] == "mapped_pending_independent_audit", "unexpected producer result")
    require(result["sources_unchanged"] is True and result["plan_sha256"] == PLAN_SHA256,
            "producer input preservation claim differs")
    artifact_paths = {}
    for path, digest in result["artifacts"].items():
        resolved = ROOT / path
        require(resolved.is_relative_to(directory), "producer artifact outside its result")
        check_hash(resolved, digest)
        artifact_paths[str(resolved.relative_to(directory))] = digest
    required_artifacts = required_snapshots | {"tools.json", "provenance.json"}
    required_artifacts.update(f"{implementation}-d{target}/{name}"
                              for target in (50000, 20000) for implementation in ("ours", "tempo")
                              for name in MAPPING_ARTIFACTS | {"result.json"})
    require(set(artifact_paths) == required_artifacts, "producer omitted/added an artifact hash")
    results = []
    for target in (50000, 20000):
        for implementation, key in (("ours", "candidate"), ("tempo", "comparator")):
            folder = directory / f"{implementation}-d{target}"
            top = plan[key]["top"]
            source_order = (["src/project.v", "src/programmable_output.v"] if implementation == "ours" else
                            ["src/tt_um_protocol_emulator.v", "src/tempo_core.v", "src/tempo_fifo.v"])
            sources = [str(directory / "source" / implementation / name) for name in source_order]
            check_script(folder, implementation, top, target, sources, tools)
            memory_json, mapped_json = read(folder / "memory.json"), read(folder / "mapped.json")
            memory, mapped = memory_json["modules"][top], mapped_json["modules"][top]
            require(check_ports(memory) == check_ports(mapped), "mapped public ports changed")
            memories = check_memories(memory, implementation)
            statistics = read(folder / "stat.json")
            require(statistics["creator"] == tools["yosys"]["version"], "stat was produced by another Yosys")
            inventory = check_inventory(mapped, statistics, top, areas, sizes)
            for name, module in mapped_json["modules"].items():
                if name != top:
                    require(name in areas and int(module["attributes"].get("blackbox", "0"), 2) == 1
                            and not module.get("cells"), "unexpected nonlibrary mapped submodule")
            recorded = read(folder / "result.json")
            require(recorded["cell_counts"] == inventory["cell_counts"]
                    and recorded["cell_count"] == inventory["cell_count"], "producer inventory differs")
            require(abs(Decimal(str(recorded["mapped_area_um2"])) - Decimal(inventory["area_library_units_exact_decimal"]))
                    <= Decimal("0.00001"), "producer area differs")
            require(recorded["instruction_capacity_bits"] == memories["instruction_capacity_bits"],
                    "producer memory capacity differs")
            require(recorded["functional_equivalence_verified"] is False and recorded["timing_closure_verified"] is False,
                    "producer overstates equivalence/timing evidence")
            require(set(recorded["artifacts"]) == MAPPING_ARTIFACTS, "mapping result omitted/added an artifact hash")
            for name, digest in recorded["artifacts"].items():
                check_hash(folder / name, digest)
            require(recorded in result["mapping_results"], "aggregate mapping result differs")
            results.append({"implementation": implementation, "abc_delay_target_ps": target,
                            "public_ports": check_ports(mapped), **memories, **inventory})
    require(len(result["mapping_results"]) == 4 and len(result["comparison"]) == 2, "missing/duplicate mapping result")
    comparison, geometry_comparison = [], []
    for target in (50000, 20000):
        pair = {r["implementation"]: r for r in results if r["abc_delay_target_ps"] == target}
        reduction = Decimal(1) - Decimal(pair["ours"]["area_library_units_exact_decimal"]) / Decimal(pair["tempo"]["area_library_units_exact_decimal"])
        expected = next(r for r in result["comparison"] if r["abc_delay_target_ps"] == target)
        require(abs(Decimal(str(expected["area_reduction_fraction"])) - reduction) < Decimal("0.000000001"),
                "reported area reduction differs")
        passed = reduction >= Decimal("0.20")
        require(expected["meets_declared_materiality_threshold"] is passed, "threshold outcome differs")
        comparison.append({"abc_delay_target_ps": target, "area_reduction_fraction": float(reduction),
                           "meets_declared_materiality_threshold": passed})
        geometry_reduction = Decimal(1) - Decimal(pair["ours"]["post_result_geometry_diagnostic"]["sum_lef_size_products_um2"]) / Decimal(pair["tempo"]["post_result_geometry_diagnostic"]["sum_lef_size_products_um2"])
        geometry_comparison.append({"abc_delay_target_ps": target,
                                    "lef_size_sum_reduction_fraction": float(geometry_reduction),
                                    "twenty_percent_threshold_conclusion_changes": (geometry_reduction >= Decimal("0.20")) != passed})
    pdk_mismatches = [{"cell": cell, "liberty_area": str(areas[cell]),
                      "lef_size_product_um2": str(sizes[cell][0] * sizes[cell][1]),
                      "mapped_counts": {r["implementation"] + "-d" + str(r["abc_delay_target_ps"]): r["cell_counts"].get(cell, 0)
                                        for r in results}}
                     for cell in sorted(set(areas) & set(sizes)) if areas[cell] != sizes[cell][0] * sizes[cell][1]]
    return {"schema": "complete-chip-area-independent-audit-v1", "status": "passed",
            "source_and_prior_task_evidence_unchanged": True, "task_evidence": task,
            "plan_sha256": PLAN_SHA256, "producer_result_sha256": sha(directory / "result.json"),
            "auditor_sha256": sha(Path(__file__)), "library_sha256": sha(directory / "library.lib"),
            "lef_sha256": sha(directory / "cells.lef"), "tools": tools,
            "area_units": "Liberty area units; PDK discrepancies prevent complete confirmation against LEF geometry",
            "producer_unit_label_correction": "Producer mapped_area_um2 and yosys_area_um2 fields contain the declared Liberty sums; use the independent report's library-unit labels.",
            "post_result_geometry_diagnostic": {"scope": "Unit crosscheck requested after the predeclared Liberty metric; not another acceptance metric or a routed-area estimate.",
                                                "library_geometry_discrepancies": pdk_mismatches,
                                                "comparison": geometry_comparison},
            "mapping_results": results, "comparison": comparison,
            "declared_area_advantage_established": all(r["meets_declared_materiality_threshold"] for r in comparison),
            "functional_equivalence_verified": False, "timing_closure_verified": False,
            "overall_superiority_established": False, "artifacts": artifact_paths,
            "limits": plan["limits"]}


def negative_controls(directory, output):
    """Corrupt already parsed evidence at its independent acceptance gates.

    These are intentional synthetic mutations of copies, not new mappings.
    Mutations bypass outer hashes so they exercise the semantic checks too.
    """
    directory, output = Path(directory).resolve(), Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    results = []
    areas = liberty_areas((directory / "library.lib").read_text())
    sizes = lef_sizes((directory / "cells.lef").read_text())
    top = "tt_um_stephen_ebert_protocol"
    branch = directory / "ours-d50000"
    mapped = read(branch / "mapped.json")["modules"][top]
    memory = read(branch / "memory.json")["modules"][top]
    stat = read(branch / "stat.json")

    def reject(name, operation):
        try:
            operation()
        except AuditError as exc:
            results.append({"name": name, "rejected": True, "reason": str(exc)})
        else:
            raise AuditError(f"negative control was accepted: {name}")

    changed = deepcopy(stat)
    changed["modules"]["\\"+top]["area"] += 1
    reject("changed_reported_area", lambda: check_inventory(mapped, changed, top, areas, sizes))
    changed_map = deepcopy(mapped)
    first = next(iter(changed_map["cells"]))
    del changed_map["cells"][first]
    reject("missing_mapped_cell", lambda: check_inventory(changed_map, stat, top, areas, sizes))
    changed_map = deepcopy(mapped)
    changed_map["cells"][first]["type"] = "$unsupported_cell"
    reject("unaccounted_cell_type", lambda: check_inventory(changed_map, stat, top, areas, sizes))
    changed_areas = dict(areas)
    cell_type = mapped["cells"][first]["type"]
    changed_areas[cell_type] += 1
    reject("changed_liberty_cell_area", lambda: check_inventory(mapped, stat, top, changed_areas, sizes))
    changed_memory = deepcopy(memory)
    memkey = next(name for name in changed_memory["cells"] if name.lstrip("\\") == "core.program_memory")
    changed_memory["cells"][memkey]["parameters"]["SIZE"] = format(32, "032b")
    reject("reduced_instruction_capacity", lambda: check_memories(changed_memory, "ours"))
    changed_memory = deepcopy(memory)
    changed_memory["cells"][memkey]["connections"]["WR_EN"] = ["0"] * len(changed_memory["cells"][memkey]["connections"]["WR_EN"])
    reject("constant_instruction_write_enable", lambda: check_memories(changed_memory, "ours"))
    changed_memory = deepcopy(memory)
    changed_memory["cells"][memkey]["parameters"]["INIT"] = "0" * 1024
    reject("specialized_firmware_initialization", lambda: check_memories(changed_memory, "ours"))
    changed_ports = deepcopy(mapped)
    del changed_ports["ports"]["ui_in"]
    reject("missing_public_port", lambda: check_ports(changed_ports))
    changed_ports = deepcopy(mapped)
    changed_ports["ports"]["ui_in"]["bits"][0] = "0"
    reject("constant_host_input", lambda: check_ports(changed_ports))
    changed_source = output / "changed-project.v"
    changed_source.write_bytes((directory / "source/ours/src/project.v").read_bytes() + b"\n// deliberate audit control\n")
    reject("changed_qualified_source", lambda: check_hash(changed_source, SOURCE_HASHES["ours/src/project.v"]))
    require(len(results) == 10, "missing negative control")
    report = {"schema": "complete-chip-area-negative-controls-v1", "status": "passed",
              "controls": results, "controls_passed": len(results),
              "scope": "Synthetic mutated copies tested at independent semantic gates; original evidence unchanged.",
              "auditor_sha256": sha(Path(__file__))}
    save(output / "controls.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--controls", type=Path)
    args = parser.parse_args()
    require(not args.output.exists(), "audit output already exists")
    result = audit(args.run)
    if args.controls:
        result["negative_controls"] = negative_controls(args.run, args.controls)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    save(args.output, result)
    print(json.dumps({"status": result["status"], "declared_area_advantage_established": result["declared_area_advantage_established"],
                      "comparison": result["comparison"]}, indent=2))


if __name__ == "__main__":
    main()
