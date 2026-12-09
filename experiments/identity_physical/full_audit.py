#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Independent identity-candidate audit with unchanged 28 checks and raw STA."""
import argparse
from datetime import datetime, timezone
from decimal import Decimal
import json
import math
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.hardware_physical import audit as helpers
from tools import check_physical_reports as checker
import run as screen

require, sha, read, save = screen.require, screen.sha, screen.read, screen.save
TOP = screen.TOP


def audit(args):
    physical, output = args.physical.resolve(), args.output.resolve()
    require(ROOT / "build" in output.parents and not output.exists(), "choose new audit output under build/")
    output.mkdir(parents=True)
    report = {"schema": "buscraft-identity-full-audit-v1", "status": "failed", "sections": {},
        "errors": [], "evidence": {}, "physical_root": str(physical),
        "audited_utc": datetime.now(timezone.utc).isoformat(),
        "limits": ["Three cell PVT corners with nominal extracted RC; generic block I/O budgets.",
                   "Official layout precheck is separate. No SDF functional replay or board/silicon validation.",
                   "LVS uses DEF/LEF extraction and library SPICE; direct GDS transistor extraction is not performed.",
                   "KLayout flow DRC/XOR and EQY remain disabled exactly as in the accepted configuration."]}
    run = physical / "runs/candidate"
    def bind(path):
        path = Path(path).resolve()
        require(path.is_file(), "missing evidence: " + str(path))
        record = {"sha256": sha(path), "bytes": path.stat().st_size}
        require(str(path) not in report["evidence"] or report["evidence"][str(path)] == record,
                "evidence changed during audit: " + str(path))
        report["evidence"][str(path)] = record
        return path
    def load(path): return read(bind(path))
    def single(pattern):
        matches = list(run.glob(pattern))
        require(len(matches) == 1, "ambiguous/missing evidence: " + pattern)
        return matches[0]
    def execution_path(path):
        require(path.startswith("/output/"), "flow output path escapes run")
        local = physical / path[len("/output/"):]
        require(physical in local.resolve().parents, "flow output path escapes root")
        return local
    def section(name, function):
        try:
            report["sections"][name] = {"status": "passed", **function()}
        except Exception as error:
            report["sections"][name] = {"status": "failed", "error": str(error)}
            report["errors"].append(name + ": " + str(error))

    prepared = load(physical / "preparation.json")
    def inputs():
        require(prepared["schema"] == "buscraft-identity-full-preparation-v1" and
            prepared["baseline_commit"] == screen.BASELINE and prepared["fresh_synthesis"] is True and
            prepared["initial_state_imported"] is False, "unexpected candidate origin")
        require(sha(ROOT / "tools/check_physical_reports.py") == sha(physical / "input/check_physical_reports.py") and
            sha(Path(helpers.__file__)) == sha(physical / "input/audit_helpers.py"), "acceptance helpers changed")
        completion = load(physical / "completion.json")
        require(completion["status"] == "passed" and completion["exit_code"] == 0 and
            completion["inputs_unchanged"] and completion["main_unchanged"], "physical execution did not pass")
        require(prepared["image"] == completion["image"] == screen.IMAGE, "runtime image identity differs")
        require(sha(bind(physical / "container-inspect.json")) == completion["container_inspect_sha256"] and
                sha(bind(physical / "flow.log")) == completion["flow_log_sha256"], "completion evidence differs")
        container = load(physical / "container-inspect.json")
        process = load(physical / "process.json")
        command = prepared["flow_command"]
        expected_args = ["-m", "librelane", "--manual-pdk", "--pdk-root", "/assets/pdk",
            "--pdk", "ihp-sg13cmos5l", "--design-dir", "/output", "--run-tag", "candidate",
            "--jobs", "4", "--condensed", "/input/config.json"]
        require(process["returncode"] == 0 and process["command"] == command and
            process["stdout"].strip() == completion["container_id"] == container["Id"], "launch identity differs")
        state = container["State"]
        require(state == completion["state"] and state["Status"] == "exited" and
            state["Running"] is False and state["ExitCode"] == 0 and state["OOMKilled"] is False and
            not state["Error"], "container did not exit cleanly")
        require(container["Image"] == screen.IMAGE and container["Path"] == "python3" and
            container["Args"] == command[command.index(screen.IMAGE) + 1:] == expected_args and
            container["Config"]["WorkingDir"] == "/output" and
            container["HostConfig"]["NetworkMode"] == "none" and
            container["HostConfig"]["NanoCpus"] == 4000000000 and
            command[command.index("--pull") + 1] == "never" and
            not set(command) & {"--from", "--to", "--only", "--skip", "--last-run", "--initial-state"},
            "execution command/runtime scope differs")
        mounts = {"/output": (str(physical), True), "/input": (str(physical / "input"), False),
            "/output/input": (str(physical / "input"), False),
            "/assets/pdk": (str(Path(prepared["assets"]) / "build/physical-closure-tools/pdk"), False),
            "/assets/tt": (str(Path(prepared["assets"]) / "build/tt-support-tools"), False)}
        require(len(container["Mounts"]) == len(mounts), "runtime mount count differs")
        for mount in container["Mounts"]:
            require(mount["Type"] == "bind" and mounts.get(mount["Destination"]) == (mount["Source"], mount["RW"]),
                    "runtime mount identity differs")
        require(screen.main_identity(Path(prepared["main"])) == load(physical / "main-before.json"), "main changed")
        for name, digest in load(physical / "input-sha256.json").items():
            require(sha(bind(physical / "input" / name)) == digest, "input changed: " + name)
        for name, digest in prepared["candidate_rtl_sha256"].items():
            require(sha(bind(physical / "input" / Path(name).name)) == digest and sha(ROOT / name) == digest,
                "candidate source changed: " + name)
        resolved = load(run / "resolved.json")
        require(resolved == load(physical / "preflight-resolved.json") and
            screen.normalize(resolved) == screen.normalize(load(physical / "input/reference-resolved.json")),
            "executed settings differ")
        command = prepared["preflight_command"][:-2] + ["-c", "import sys; sys.argv = ['postflight', '--container-preflight']; sys.path.insert(0, '/input'); import full; full.save('/output/postflight-inputs.json', full.resolved_inputs(full.read('/output/preflight-resolved.json')))"]
        with (output / "postflight-inputs.log").open("x") as log:
            process = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT)
        save(output / "postflight-execution.json", {"argv": command, "returncode": process.returncode})
        require(process.returncode == 0, "postflight input validation failed")
        require(load(physical / "postflight-inputs.json") == load(physical / "preflight.json")["resolved_file_sha256"],
                "resolved library/technology/script inputs changed during flow")
        return {"candidate_rtl_sha256": prepared["candidate_rtl_sha256"], "main_unchanged": True,
                "exact_configuration": True, "resolved_inputs_unchanged": True}

    def metrics():
        measured, resolved = load(run / "final/metrics.json"), load(run / "resolved.json")
        require(resolved["STA_CORNERS"] == helpers.CORNERS, "corner set differs")
        errors = checker.check_reports(measured, resolved)
        count = len(helpers.CORNERS) * (len(checker.CORNER_ZERO_COUNTS) + len(checker.CORNER_NONNEGATIVE_SLACKS)) + len(checker.AGGREGATE_ZERO_COUNTS)
        require(count == 28, "acceptance check count changed")
        report["physical_metric_checks"] = count
        report["physical_metric_errors"] = errors
        report["all_required_metrics"] = {name: measured[name] for name in checker.AGGREGATE_ZERO_COUNTS}
        for corner in helpers.CORNERS:
            report["all_required_metrics"].update({name + "__corner:" + corner: measured[name + "__corner:" + corner]
                for name in (*checker.CORNER_ZERO_COUNTS, *checker.CORNER_NONNEGATIVE_SLACKS)})
        require(not errors, "; ".join(errors))
        margin = helpers.check_setup_margin("setup-margin-2ns", measured)
        return {"checks": count, "setup_margin": margin}

    def exports():
        state = load(single("*-misc-reportmanufacturability/state_out.json"))
        require(state["metrics"] == load(run / "final/metrics.json"), "final metrics differ from completed state")
        paths = {}
        for kind, ext in (("nl", "nl.v"), ("pnl", "pnl.v"), ("gds", "gds"), ("lef", "lef"),
                          ("sdc", "sdc"), ("def", "def"), ("spice", "spice")):
            final = bind(run / "final" / kind / (TOP + "." + ext))
            require(sha(bind(execution_path(state[kind]))) == sha(final), "export differs from final state: " + kind)
            paths[kind] = {"path": str(final), "sha256": sha(final)}
        require(set(state["spef"]) == {"nom_*"}, "RC corner set differs")
        spef = bind(run / "final/spef/nom" / (TOP + ".nom.spef"))
        require(sha(bind(execution_path(state["spef"]["nom_*"]))) == sha(spef), "SPEF export differs")
        paths["spef"] = {"path": str(spef), "sha256": sha(spef)}
        text = Path(paths["def"]["path"]).read_text()
        units = re.findall(r"^UNITS DISTANCE MICRONS (\d+)\s*;", text, re.M)
        areas = re.findall(r"^DIEAREA\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)\s*;", text, re.M)
        require(len(units) == len(areas) == 1 and int(units[0]) > 0, "DEF geometry missing")
        geometry = [Decimal(x) / Decimal(units[0]) for x in areas[0]]
        require(geometry == list(map(Decimal, ("0", "0", "1289.28", "710.64"))), "DEF geometry changed")
        lef = Path(paths["lef"]["path"]).read_text()
        sizes = re.findall(r"^\s*SIZE ([0-9.]+) BY ([0-9.]+)\s*;", lef, re.M)
        require(re.findall(r"^MACRO (\S+)\s*$", lef, re.M) == [TOP] and
                len(sizes) == 1 and list(map(Decimal, sizes[0])) == geometry[2:], "LEF geometry changed")
        return {"exports": paths, "die_um": [1289.28, 710.64]}

    def timing():
        measured, resolved = load(run / "final/metrics.json"), load(run / "resolved.json")
        directory = single("*-openroad-stapostpnr")
        final_state = load(single("*-misc-reportmanufacturability/state_out.json"))
        timing_state, timing_config = load(directory / "state_in.json"), load(directory / "config.json")
        for kind in ("nl", "def", "sdc", "spef", "odb"):
            require(timing_state.get(kind) and timing_state[kind] == final_state[kind], "STA input differs from export: " + kind)
        for key in ("CLOCK_PERIOD", "CLOCK_TRANSITION_CONSTRAINT", "IO_DELAY_CONSTRAINT", "CLOCK_UNCERTAINTY_CONSTRAINT",
                    "OUTPUT_CAP_LOAD", "TIME_DERATING_CONSTRAINT", "STA_CORNERS", "FALLBACK_SDC", "PNR_SDC_FILE", "SIGNOFF_SDC_FILE"):
            require(screen.normalize(timing_config[key]) == screen.normalize(resolved[key]), "STA constraints differ: " + key)
        sdc = helpers.check_sdc(bind(run / "final/sdc" / (TOP + ".sdc")).read_text())
        netlist = bind(run / "final/nl" / (TOP + ".nl.v")).read_text()
        corners = {}
        for corner in helpers.CORNERS:
            folder = directory / corner
            raw = bind(folder / "sta.log").read_text()
            fresh = helpers.fresh_metrics(raw)
            filtered = load(folder / "filter_unannotated_metrics.json")
            for name in (*checker.CORNER_ZERO_COUNTS, *checker.CORNER_NONNEGATIVE_SLACKS):
                key = name + "__corner:" + corner
                values = filtered if name == "timing__unannotated_net_filtered__count" else fresh
                require(key in values and math.isfinite(values[key]) and values[key] == measured[key], "fresh STA metric differs: " + key)
            coverage = helpers.annotation_coverage(bind(folder / "checks.rpt").read_text(), netlist)
            require(not bind(folder / "unpropagated.rpt").read_text().strip(), "unpropagated clock: " + corner)
            labels, propagated = [], False
            for path in folder.glob("*.rpt"):
                text = bind(path).read_text()
                labels += re.findall(r"^.*Path Group:.*unconstrained.*$", text, re.M | re.I)
                propagated |= "clock network delay (propagated)" in text
            require(not labels and propagated, "STA coverage differs: " + corner)
            require(not re.findall(r"^.*\[(?:WARNING|ERROR) [^\]]+\].*$", raw, re.M), "raw STA warnings: " + corner)
            corners[corner] = {"coverage": coverage, "setup_ws_ns": measured["timing__setup__ws__corner:" + corner],
                              "hold_ws_ns": measured["timing__hold__ws__corner:" + corner], "raw_metrics_match": True}
        return {"constraints": sdc, "corners": corners}

    def physical_scope():
        state = load(single("*-misc-reportmanufacturability/state_out.json"))
        extraction, drc, lvs = [single(pattern) for pattern in ("*-magic-spiceextraction", "*-magic-drc", "*-netgen-lvs")]
        environment = bind(extraction / "_env.tcl").read_text()
        extraction_log = bind(extraction / "magic-spiceextraction.log").read_text()
        lvs_script = bind(lvs / "lvs_script.lvs").read_text()
        require("set ::env(MAGIC_EXT_USE_GDS) 0\n" in environment and
            "set ::env(CURRENT_DEF) " + state["def"] + "\n" in environment and
            "> def read " + state["def"] + " -noblockage" in extraction_log and
            state["spice"] in lvs_script and state["pnl"] in lvs_script, "LVS source binding differs")
        environment = bind(drc / "_env.tcl").read_text()
        require("set ::env(MAGIC_DRC_USE_GDS) 1\n" in environment and
                "set ::env(CURRENT_GDS) " + state["gds"] + "\n" in environment, "DRC source binding differs")
        warnings = []
        for pattern in ("*-magic-drc/*.log", "*-netgen-lvs/*.log", "*-openroad-detailedrouting/*.log", "*-verilator-lint/*.log"):
            for path in run.glob(pattern):
                text = bind(path).read_text()
                warnings += [{"path": str(path), "message": value} for value in re.findall(r"^.*(?:WARNING|Warning|ERROR|Error).*?$", text, re.M)]
        return {"lvs_scope": "Final DEF/LEF extraction plus powered netlist", "magic_drc_scope": "Final GDS", "retained_warnings": warnings}

    for name, function in (("source_runtime", inputs), ("physical_metrics", metrics), ("exports", exports),
                           ("raw_timing", timing), ("physical_scope", physical_scope)):
        section(name, function)
    for source in (Path(__file__), Path(helpers.__file__), ROOT / "tools/check_physical_reports.py"):
        bind(source)
    for path, evidence in report["evidence"].items():
        if not Path(path).is_file() or sha(path) != evidence["sha256"] or Path(path).stat().st_size != evidence["bytes"]:
            report["errors"].append("evidence changed before audit completion: " + path)
    if not report["errors"]: report["status"] = "passed"
    report["official_precheck_performed_by_this_audit"] = False
    report["sdf_functional_replay"] = False
    save(output / "report.json", report)
    print(json.dumps({"status": report["status"], "errors": report["errors"], "output": str(output)}))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--physical", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    raise SystemExit(audit(parser.parse_args()))
