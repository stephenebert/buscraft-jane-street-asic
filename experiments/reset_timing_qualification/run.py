#!/usr/bin/env python3
"""Read-only Liberty/STA supplement for the isolated reset candidate.

Reports the shipped SDC assumptions; does not waive asynchronous timing paths
or assign a waveform to the nonperiodic reset input.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[2]
TOP = "tt_um_stephen_ebert_protocol"
IMAGE = "sha256:d109140b8f17fc54f4fca998beb8124f4949404ec52e339eebd2250854a18b5a"
PDK = ROOT / "build/physical-closure-tools/pdk/ihp-sg13cmos5l"
CORNERS = ("fast_1p32V_m40C", "slow_1p08V_125C", "typ_1p20V_25C")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def group(text, pattern):
    matches = list(re.finditer(pattern, text))
    if len(matches) != 1:
        raise ValueError(f"Expected one Liberty group: {pattern}: {len(matches)}")
    start = matches[0].end() - 1
    depth = 0
    for end in range(start, len(text)):
        if text[end] == "{":
            depth += 1
        elif text[end] == "}":
            depth -= 1
            if depth == 0:
                return text[start + 1:end]
    raise ValueError("Unterminated Liberty group")


def library_record(path):
    text = path.read_text()
    assert re.search(r'time_unit\s*:\s*"1ns"', text)
    cell = group(text, r"\bcell\s*\(sg13cmos5l_dfrbpq_1\)\s*\{")
    pin = group(cell, r"\bpin\s*\(RESET_B\)\s*\{")
    # The pinned cell has exactly these three reset-pin timing arcs.
    assert re.findall(r"timing_type\s*:\s*(\w+)", pin) == [
        "recovery_rising", "removal_rising", "min_pulse_width"]
    arcs = {}
    for name, kind, count in (("recovery_rising", "rise", 16),
                              ("removal_rising", "rise", 16),
                              ("min_pulse_width", "fall", 4)):
        start = pin.index("timing_type : " + name)
        table = group(pin[start:].split("internal_power", 1)[0].split("timing ()", 1)[0],
                      rf"\b{kind}_constraint\s*\([^)]*\)\s*\{{")
        raw = re.search(r"values\s*\((.*?)\);", table, re.S)[1]
        values = [float(x) for x in re.findall(r"-?\d+(?:\.\d*)?(?:e[-+]?\d+)?", raw)]
        assert len(values) == count
        arcs[name] = {"constraint": kind, "table_values_ns": values,
                      "minimum_ns": min(values), "maximum_ns": max(values)}
    return {"path": str(path.relative_to(ROOT)), "sha256": sha(path),
            "cell": "sg13cmos5l_dfrbpq_1", "pin": "RESET_B", "time_unit": "ns",
            "arcs": arcs}


def container_path(path):
    return "/work/" + str(path.resolve().relative_to(ROOT))


def tcl_quote(text):
    if any(c in str(text) for c in "{}\n\r"):
        raise ValueError("Unsupported Tcl path/identifier")
    return "{" + str(text) + "}"


def run(run_dir, output, image, libraries_only, completed_views=False):
    output.mkdir(parents=True, exist_ok=False)
    (output / "run-snapshot.py").write_bytes(Path(__file__).read_bytes())
    report = {"schema": "reset-timing-supplement-v1", "status": "incomplete",
              "input_sha256": {str(Path(__file__).relative_to(ROOT)): sha(Path(__file__))},
              "commands": [], "library_reset_arcs": {},
              "limitations": [
                  "Existing block SDC models rst_n with a 10 ns clock-related input delay.",
                  "Passing recovery/removal under that assumption does not bound arbitrary asynchronous release phase.",
                  "Raw reset is nonperiodic; no pulse waveform or reset clock is added for a passing width report.",
                  "Liberty table extrema are characterized cell constraints, not measured board pulse widths or pad specifications.",
                  "STA does not calculate synchronizer metastability probability or prove silicon power-up behavior."]}
    report_path = output / "report.json"

    def save():
        report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")

    save()
    try:
        for corner in CORNERS:
            path = PDK / f"libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_{corner}.lib"
            report["library_reset_arcs"][corner] = library_record(path)
            report["input_sha256"][str(path.relative_to(ROOT))] = sha(path)
        if libraries_only:
            report["status"] = "library_constraints_inventoried_no_sta"
            return report
        physical_root = run_dir.parent.parent
        preparation_path = physical_root / "preparation.json"
        preparation = json.loads(preparation_path.read_text())
        assert preparation["input_sha256"]["input/project.v"] == "d761b29cf37bff2ba279a21dd6c356adc9a19d249278ea2dc0afb794e704904c"
        assert preparation["fresh_synthesis"] and not preparation["initial_state_imported"]
        assert not preparation["old_netlist_or_placement_imported"] and preparation["image"] == image
        report["input_sha256"][str(preparation_path.relative_to(ROOT))] = sha(preparation_path)
        for name, digest in preparation["input_sha256"].items():
            path = physical_root / name
            assert sha(path) == digest, name
            report["input_sha256"][str(path.relative_to(ROOT))] = digest
        if completed_views:
            state_path = run_dir / "63-magic-drc/state_in.json"
            state = json.loads(state_path.read_text())
            report["input_sha256"][str(state_path.relative_to(ROOT))] = sha(state_path)

            def relocate(value):
                assert value.startswith("/output/"), value
                path = physical_root / value.removeprefix("/output/")
                assert path.is_relative_to(run_dir)
                return path

            netlist, sdc, spef = [relocate(v) for v in (state["nl"], state["sdc"], state["spef"]["nom_*"])]
            report["view_scope"] = "Completed post-route stage views; full flow and final-export identity must be verified separately."
        else:
            final = run_dir / "final"
            netlist = final / "nl" / (TOP + ".nl.v")
            sdc = final / "sdc" / (TOP + ".sdc")
            spefs = list((final / "spef").rglob("*.spef"))
            assert len(spefs) == 1, spefs
            spef = spefs[0]
            report["view_scope"] = "Final exported physical views."
        report["physical_views"] = {k: {"path": str(p.relative_to(ROOT)), "sha256": sha(p)}
                                    for k, p in (("netlist", netlist), ("sdc", sdc), ("spef", spef))}
        for path in (netlist, sdc, spef):
            assert path.is_file(), path
            report["input_sha256"][str(path.relative_to(ROOT))] = sha(path)
        sdc_text = sdc.read_text()
        assert "set_false_path" not in sdc_text
        assert re.search(r"set_input_delay 10\.0+ .*get_ports \{rst_n\}", sdc_text)
        stages, pc_cells = {}, []
        for match in re.finditer(r"sg13cmos5l_dfrbpq_1\s+(\S+)\s*\((.*?)\);", netlist.read_text(), re.S):
            pins = dict(re.findall(r"\.(\w+)\s*\(([^)]+)\)", match[2]))
            q = pins.get("Q", "").strip().lstrip("\\")
            if q in ("reset_release[0]", "reset_release[1]"):
                stages[q] = {"cell": match[1], "pins": {k: v.strip() for k, v in pins.items()}}
            if re.fullmatch(r"core\.pc\[[0-6]\]", q):
                pc_cells.append(match[1])
        assert set(stages) == {"reset_release[0]", "reset_release[1]"}, stages
        assert len(pc_cells) == 7, pc_cells
        report["mapped_stages"] = stages
        report["core_pc_cells"] = pc_cells
        first, second = (stages[f"reset_release[{i}]"]["cell"] for i in (0, 1))
        report["corners"] = {}
        for corner in CORNERS:
            folder = output / corner
            folder.mkdir()
            std = PDK / f"libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_{corner}.lib"
            io_voltage = {"fast_1p32V_m40C": "fast_1p32V_3p6V_m40C",
                          "slow_1p08V_125C": "slow_1p08V_3p0V_125C",
                          "typ_1p20V_25C": "typ_1p2V_3p3V_25C"}[corner]
            io = PDK / f"libs.ref/sg13cmos5l_io/lib/sg13cmos5l_io_{io_voltage}.lib"
            report["input_sha256"][str(io.relative_to(ROOT))] = sha(io)
            lines = [f"read_liberty {tcl_quote(container_path(std))}",
                     f"read_liberty {tcl_quote(container_path(io))}",
                     f"read_verilog {tcl_quote(container_path(netlist))}",
                     f"link_design {TOP}", f"read_sdc {tcl_quote(container_path(sdc))}",
                     f"read_spef {tcl_quote(container_path(spef))}",
                     "set_propagated_clock [all_clocks]",
                     "report_check_types -recovery -removal -verbose -digits 6 > /audit/" + corner + "/recovery-removal.rpt",
                     "report_check_types -min_pulse_width -verbose -digits 6 > /audit/" + corner + "/pulse-width.rpt",
                     "report_check_types -recovery -removal -min_pulse_width -violators -digits 6 > /audit/" + corner + "/violators.rpt"]
            for delay in ("min", "max"):
                lines.append("report_checks -from [all_registers -output_pins] -to [all_registers -data_pins] "
                             f"-path_delay {delay} -group_path_count 8 -format full_clock_expanded "
                             f"-fields {{slew cap fanout input}} -digits 6 > /audit/{corner}/explicit-r2r-{delay}.rpt")
                for index, cell in enumerate((first, second)):
                    lines.append(f"report_checks -from [get_ports rst_n] "
                                 f"-to [get_pins {tcl_quote(cell + '/RESET_B')}] -path_delay {delay} "
                                 f"-format full_clock_expanded -fields {{slew cap fanout input}} -digits 6 "
                                 f"> /audit/{corner}/raw-reset-{index}-{delay}.rpt")
                lines.append(f"report_checks -from [get_pins {tcl_quote(first + '/Q')}] "
                             f"-to [get_pins {tcl_quote(second + '/D')}] -path_delay {delay} "
                             f"-format full_clock_expanded -fields {{slew cap fanout input}} -digits 6 "
                             f"> /audit/{corner}/interstage-{delay}.rpt")
                lines.append(f"report_checks -from [get_pins {tcl_quote(second + '/Q')}] "
                             f"-path_delay {delay} -group_path_count 4 -format full_clock_expanded "
                             f"-fields {{slew cap fanout input}} -digits 6 > /audit/{corner}/release-{delay}.rpt")
            pc_pins = tcl_quote(" ".join(cell + "/Q" for cell in pc_cells))
            lines.append(f"report_checks -from [get_pins {pc_pins}] -to [all_registers -data_pins] "
                         f"-path_delay max -group_path_count 4 -format full_clock_expanded "
                         f"-fields {{slew cap fanout input}} -digits 6 > /audit/{corner}/core-pc-max.rpt")
            lines += ["check_setup -verbose > /audit/" + corner + "/coverage.rpt", "exit"]
            script = folder / "audit.tcl"
            script.write_text("\n".join(lines) + "\n")
            command = ["docker", "run", "--rm", "--network", "none", "--mount",
                       f"type=bind,source={ROOT},target=/work,readonly", "--mount",
                       f"type=bind,source={output},target=/audit", "--entrypoint", "bash", image,
                       "-lc", f"exec sta -exit /audit/{corner}/audit.tcl"]
            report["commands"].append(command)
            save()
            with (folder / "sta.log").open("x") as stream:
                result = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT, timeout=120)
            log = (folder / "sta.log").read_text()
            assert result.returncode == 0 and not re.search(r"(^|\n)Error", log), log[-4000:]
            records = {p.name: {"sha256": sha(p)} for p in folder.iterdir() if p.is_file()}
            assert all("unknown field" not in p.read_text() for p in folder.glob("*.rpt"))
            path_reports = ["interstage-min.rpt", "interstage-max.rpt", "release-min.rpt", "release-max.rpt",
                            "pulse-width.rpt"]
            path_reports += ["explicit-r2r-min.rpt", "explicit-r2r-max.rpt", "core-pc-max.rpt"]
            path_reports += [f"raw-reset-{index}-{delay}.rpt" for index in (0, 1) for delay in ("min", "max")]
            for name in path_reports:
                text = (folder / name).read_text()
                values = re.findall(r"([-+]?\d+\.\d+)\s+slack \((MET|VIOLATED)\)", text)
                assert values, name
                records[name]["slack_ns"] = [float(v) for v, _ in values]
                assert all(state == "MET" for _, state in values), name
            assert "VIOLATED" not in (folder / "violators.rpt").read_text()
            assert not (folder / "coverage.rpt").read_text().strip(), "Unresolved timing coverage findings"
            recovery = (folder / "recovery-removal.rpt").read_text()
            assert first + "/RESET_B" in recovery and second + "/RESET_B" in recovery, recovery
            report["corners"][corner] = {"returncode": result.returncode, "files": records}
            save()
        for name, digest in report["input_sha256"].items():
            assert sha(ROOT / name) == digest, name
        report["status"] = "passed_under_recorded_sdc_assumptions"
        return report
    except Exception as exc:
        report["status"] = "failed"
        report["error"] = str(exc)
        raise
    finally:
        save()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--image", default=IMAGE)
    parser.add_argument("--libraries-only", action="store_true")
    parser.add_argument("--completed-views", action="store_true",
                        help="Use immutable post-route views recorded at Magic DRC input, before final flow completion.")
    args = parser.parse_args()
    if not args.libraries_only and args.run is None:
        parser.error("--run is required unless --libraries-only")
    run(args.run.resolve() if args.run else None, args.output.resolve(), args.image, args.libraries_only, args.completed_views)
