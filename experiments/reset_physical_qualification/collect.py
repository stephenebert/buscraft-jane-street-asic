#!/usr/bin/env python3
"""Record fresh physical results without treating them as candidate promotion."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
TOP = "tt_um_stephen_ebert_protocol"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    run = output / "runs/candidate"
    preparation = json.loads((output / "preparation.json").read_text())
    for name, digest in preparation["input_sha256"].items():
        assert sha(output / name) == digest, name
    for name, digest in preparation["verified_baseline_inputs"].items():
        assert sha(ROOT / name) == digest, name
    production_top_sha = sha(ROOT / "src/project.v")
    assert production_top_sha == "0219e0b86b9f9b606421147f8954c1590280523e5dc7bb503e81b0ba85f6d1d8"
    container = json.loads(subprocess.check_output(["docker", "inspect", output.name], text=True))[0]
    assert not container["State"]["Running"], "Physical flow is still running"
    (output / "container-completion.json").write_text(json.dumps({
        "id": container["Id"], "state": container["State"], "image": container["Image"],
        "command": container["Config"]["Cmd"], "mounts": container["Mounts"]
    }, indent=2, sort_keys=True) + "\n")
    report = dict(schema="isolated-reset-physical-v1", candidate_promoted=False,
                  baseline_production_unchanged=True, inputs_unchanged=True,
                  production_top_sha256=production_top_sha,
                  full_flow_container_state=container["State"],
                  preparation_sha256=sha(output / "preparation.json"),
                  image=preparation["image"], scope="Fresh local ARM64 CMOS5L synthesis-to-GDS candidate qualification",
                  limitations=["No claim of fabricated-chip operation or final shuttle integration.",
                               "Separate Tiny Tapeout precheck and reset-specific STA reports are required evidence.",
                               "Digital mapped-cell behavior and fixed-phase STA do not certify arbitrary-phase analog metastability.",
                               "async_reg preservation and physical placement must be reviewed from actual outputs."])
    with (output / "physical-check.log").open("x") as log:
        check = subprocess.run([sys.executable, str(ROOT / "tools/check_physical_reports.py"), str(run)],
                               stdout=log, stderr=subprocess.STDOUT)
    report["unchanged_28_check_checker"] = {"returncode": check.returncode,
        "sha256": sha(ROOT / "tools/check_physical_reports.py"), "log_sha256": sha(output / "physical-check.log")}
    if (run / "final/metrics.json").is_file():
        report["final_metrics"] = json.loads((run / "final/metrics.json").read_text())
    if (run / "resolved.json").is_file():
        resolved = json.loads((run / "resolved.json").read_text())
        report["configuration"] = {key: resolved[key] for key in ("CLOCK_PERIOD", "DIE_AREA", "STA_CORNERS",
                                        "GRT_DESIGN_REPAIR_MAX_WIRE_LENGTH", "CTS_SINK_CLUSTERING_SIZE")}
    synthesis_json = run / ("06-yosys-synthesis/" + TOP + ".nl.v.json")
    if synthesis_json.is_file():
        module = json.loads(synthesis_json.read_text())["modules"][TOP]
        netnames, cells = module["netnames"], module["cells"]
        stages = []
        for stage in (0, 1):
            name = f"reset_release[{stage}]"
            net = netnames[name]
            selected = [(name, cell) for name, cell in cells.items() if cell["connections"].get("Q") == net["bits"]]
            assert len(selected) == 1, selected
            cell_name, cell = selected[0]
            assert cell["type"] == "sg13cmos5l_dfrbpq_1"
            assert cell["connections"]["RESET_B"] == netnames["rst_n"]["bits"]
            assert cell["connections"]["CLK"] == netnames["clk"]["bits"]
            stages.append(dict(stage=stage, net=name, net_attributes=net["attributes"], cell_name=cell_name,
                               cell=cell, async_reg_preserved=net["attributes"].get("async_reg") == "true"))
        assert stages[1]["cell"]["connections"]["D"] == stages[0]["cell"]["connections"]["Q"]
        first_data = stages[0]["cell"]["connections"]["D"]
        tied_high = [(name, cell) for name, cell in cells.items()
                     if cell["type"] == "sg13cmos5l_tiehi" and cell["connections"].get("L_HI") == first_data]
        assert len(tied_high) == 1, tied_high
        report["synthesized_reset_chain"] = dict(stages=stages, stage0_tiehi=tied_high,
                                                 connectivity_passed=True, source_sha256=sha(synthesis_json))
    final = run / "final"
    routed_netlist = final / "nl" / (TOP + ".nl.v")
    routed_def = final / "def" / (TOP + ".def")
    if routed_netlist.is_file() and routed_def.is_file():
        text = routed_netlist.read_text()
        routed_cells = {}
        for match in re.finditer(r"\b(sg13cmos5l_\w+)\s+(\S+)\s*\((.*?)\);", text, re.DOTALL):
            pins = {port: net.strip().removeprefix("\\") for port, net in re.findall(r"\.(\w+)\s*\(([^()]*)\)", match[3])}
            routed_cells[match[2]] = {"type": match[1], "pins": pins}
        selected = []
        for stage in (0, 1):
            matches = [(name, cell) for name, cell in routed_cells.items()
                       if cell["type"] == "sg13cmos5l_dfrbpq_1" and cell["pins"].get("Q") == f"reset_release[{stage}]"]
            assert len(matches) == 1, matches
            selected.append(matches[0])

        def trace_buffer_input(net):
            path, seen = [], set()
            while net not in seen:
                seen.add(net)
                drivers = [(name, cell) for name, cell in routed_cells.items()
                           if cell["pins"].get("X") == net and
                           (cell["type"].startswith("sg13cmos5l_buf_") or cell["type"].startswith("sg13cmos5l_dlygate"))]
                if not drivers:
                    return net, path
                assert len(drivers) == 1, drivers
                name, cell = drivers[0]
                path.append({"name": name, **cell})
                net = cell["pins"]["A"]
            raise AssertionError("Buffer trace loop")

        interstage_origin, interstage_path = trace_buffer_input(selected[1][1]["pins"]["D"])
        assert interstage_origin == "reset_release[0]", interstage_origin
        raw_reset_paths = []
        clock_paths = []
        for name, cell in selected:
            origin, buffers = trace_buffer_input(cell["pins"]["RESET_B"])
            assert origin == "rst_n", origin
            raw_reset_paths.append({"cell": name, "origin": origin, "buffers": buffers})
            origin, buffers = trace_buffer_input(cell["pins"]["CLK"])
            assert origin == "clk", origin
            clock_paths.append({"cell": name, "origin": origin, "buffers": buffers})
        def_text = routed_def.read_text()
        units = int(re.search(r"UNITS DISTANCE MICRONS (\d+)", def_text)[1])
        placement = []
        for name, cell in selected:
            match = re.search(r"- " + re.escape(name) + r"\s+" + re.escape(cell["type"]) +
                              r"[^;]*?\+ (?:PLACED|FIXED) \( (\d+) (\d+) \) (\S+)", def_text)
            assert match, name
            placement.append(dict(name=name, type=cell["type"], x_um=int(match[1])/units,
                                  y_um=int(match[2])/units, orientation=match[3]))
        report["routed_reset_chain"] = dict(cells=[{"name": name, **cell} for name, cell in selected],
            interstage_buffer_path=interstage_path, reset_paths=raw_reset_paths, clock_paths=clock_paths,
            placement=placement, cell_origin_manhattan_distance_um=
                abs(placement[0]["x_um"] - placement[1]["x_um"]) + abs(placement[0]["y_um"] - placement[1]["y_um"]),
            connectivity_passed=True, netlist_sha256=sha(routed_netlist), def_sha256=sha(routed_def),
            placement_scope="Actual routed cell origins only; no claim that an async placement directive was honored.")
    report["final_artifact_sha256"] = {str(path.relative_to(output)): sha(path)
                                       for path in sorted(final.rglob("*")) if path.is_file()} if final.exists() else {}
    completed_views = output / "completed-views.json"
    if completed_views.is_file():
        previous = json.loads(completed_views.read_text())
        binding = {}
        for name, suffix in {"gds": f"gds/{TOP}.gds", "lef": f"lef/{TOP}.lef", "nl": f"nl/{TOP}.nl.v",
                             "sdc": f"sdc/{TOP}.sdc", "spef_nom": f"spef/nom/{TOP}.nom.spef"}.items():
            path = final / suffix
            binding[name] = dict(final_path=str(path), completed_stage_sha256=previous["items"][name]["sha256"],
                                 final_sha256=sha(path) if path.is_file() else None)
            binding[name]["byte_identical"] = binding[name]["final_sha256"] == binding[name]["completed_stage_sha256"]
        report["final_export_binding"] = binding
        report["completed_views_manifest_sha256"] = sha(completed_views)
        (output / "final-export-identity.json").write_text(json.dumps({"bindings": binding,
            "all_byte_identical": all(item["byte_identical"] for item in binding.values()),
            "completed_views_manifest_sha256": sha(completed_views)}, indent=2, sort_keys=True) + "\n")
    success = check.returncode == 0 and container["State"]["ExitCode"] == 0
    report["status"] = "passed_selected_physical_checks" if success else "failed_selected_physical_checks"
    report["local_output_sha256"] = {name: sha(output / name) for name in ("preflight.json", "flow.log")}
    (output / "physical-report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"status": report["status"], "final_artifacts": len(report["final_artifact_sha256"]),
                      "mapped_chain": report.get("synthesized_reset_chain", {}).get("connectivity_passed")}, indent=2))
    raise SystemExit(0 if success else 1)


if __name__ == "__main__":
    main()
