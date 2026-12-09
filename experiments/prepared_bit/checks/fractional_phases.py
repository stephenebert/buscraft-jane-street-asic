# SPDX-License-Identifier: Apache-2.0
"""Fill the gaps in the slow-corner HX711 phase sweep on Buscraft build 4."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import subprocess
import sys

from review_paths import require, review_pin_times

HERE = Path(__file__).resolve().parent.parent
ORIGINAL = HERE.parent / "hx711_timing/target_tb.v"
CORNER = "nom_slow_1p08V_125C"
OFFSETS = (250, 500, 750)
# Files shared by the original three-corner control and the denser sweep.
REFERENCE = {
    "image.hex": "c17f9c6736b50152ed70e96431e52fbbbf61373c5f40560afd478062cea77ccb",
    "target_tb.v": "c42744bcd6852995fb8bd34cf53483404149cfaedfc3e6b231a4520bed895751",
    "loader_tasks.vh": "de1a95e2a278dd7e83bce3975d0e4d045861162ab314e10803c958eb11b26e12",
    "annotate.v": "528b94087a64f42945bf351b61bef4859a249c5b9fbb24a6f447dba64eb8640f",
    "sg13cmos5l_stdcell.v": "485945f1b167daa68354548f46c95bdbff7d931516fc5b4edd47f2e2cd555735",
    "sg13cmos5l_udp.v": "5491a3edf7468792b5222e7abe057e0583a407c01b2086d4fd44a55b6cf88055",
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text())


def write(path, data):
    with path.open("x") as stream:
        json.dump(data, stream, indent=2)
        stream.write("\n")


def sources(attempt):
    prep = read(attempt / "preparation.json")
    expected = read(HERE / "identified-upload.json")["prepared"]
    require(expected["identity"]["build_profile"] == 4, "expected the identified RTL")
    for name, digest in expected["rtl_sha256"].items():
        relative = "src/" + name
        require(prep["inputs_sha256"][relative] == sha(attempt / "project" / relative) == digest,
                "exported source differs: " + name)
    stage, = (attempt / "run").glob("*-openroad-stapostpnr/state_out.json")
    state = read(stage)
    netlist = attempt / Path(state["nl"]).relative_to("/out")
    sdf = attempt / Path(state["sdf"][CORNER]).relative_to("/out")
    return stage, netlist, sdf


def simulate(output, models, netlist, sdf, offset):
    folder = output / str(offset)
    cmd = [sys.executable, "-B", HERE / "replay.py", folder, "--prepared", "--protocol", "hx711",
           "--phase-matrix", "--phase-offset-ps", str(offset), "--models", models,
           "--netlist", netlist, "--sdf", sdf]
    with (output / f"launch-{offset}.log").open("x") as log:
        return subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT).returncode


def cases(output, netlist, sdf, bound=None):
    timing_sections = sdf.read_text().count("(TIMINGCHECK")
    rows = []
    for offset in OFFSETS:
        folder = output / str(offset)
        result = read(folder / "result.json")
        require(result["status"] in ("met_sampled_deadlines", "missed_deadline"), "incomplete simulation")
        require(result["phase_offset_ps"] == offset and result["sdf_requested"] and result["prepared"]
                and result["input_delay_ns"] == result["output_delay_ns"] == 10, "wrong replay conditions")
        source = ORIGINAL.read_text()
        before = "#(phase+0.001);"
        expected = source.replace(before, f"#(phase+0.{1 + offset:03d});")
        fixture = folder / "fractional_target_tb.v"
        require(source.count(before) == 1 and fixture.read_text() == expected and
                result["original_fixture_sha256"] == sha(ORIGINAL) == REFERENCE[ORIGINAL.name],
                "altered fixture beyond the phase offset")
        # Stored receipts name inputs by their paths on the machine that ran the simulation.
        # Each input has a distinct filename, so it can be verified after moving the run.
        inputs = {Path(path).name: digest for path, digest in result["inputs_sha256"].items()}
        require(len(inputs) == len(result["inputs_sha256"]), "ambiguous replay input filenames")
        required = {name: digest for name, digest in REFERENCE.items() if name != ORIGINAL.name}
        required.update({path.name: sha(path) for path in (fixture, netlist, sdf)})
        require(inputs.keys() == required.keys(), "unexpected or missing replay inputs")
        for name, digest in required.items():
            require(inputs[name] == digest, "replay input changed: " + name)
        require(sha(folder / "image.hex") == REFERENCE["image.hex"], "firmware image changed")
        worst, misses = review_pin_times(folder / "pins.csv", bound, offset)
        require(result["compile_exit"] == 0 and result["simulation_exit"] == int(bool(misses))
                and result["other_annotation_diagnostics"] == 0
                and result["unsupported_timingcheck_sections"] == result["expected_timingcheck_sections"]
                == timing_sections > 0, "incomplete fractional SDF replay")
        measured = result["measurements"]
        require(int(measured["missed_100ns"]) == misses and int(measured["missed_late"]) == 0 and
                int(measured["transitions"]) == 625 and Decimal(measured["max_ns"]) == worst,
                "measured counts disagree with the raw trace")
        rows.append(dict(offset_ps=offset, edges=625, missed=misses, late_low_errors=0,
                         worst_ns=str(worst), sampled_margin_ns=str(100 - worst),
                         trace_sha256=sha(folder / "pins.csv"), result_sha256=sha(folder / "result.json")))
    return rows


def verify_final(attempt, output, path_budget):
    stage, netlist, sdf = sources(attempt)
    audit = read(attempt / "audit.json")
    budget = read(path_budget / "results.json")
    require(audit["status"] == "passed" and audit["exports_sha256"]["netlist"] ==
            budget["netlist"] == sha(netlist), "final netlist differs from simulated stage")
    corner = audit["signoff_corners"][CORNER]
    require(corner["sdf_sha256"] == sha(attempt / corner["sdf_file"]) == sha(sdf),
            "final annotated delay file differs")
    bound = Decimal(str(budget["corners"][CORNER.removeprefix("nom_")]["upper_bound_ns"]))
    rows = cases(output, netlist, sdf, bound)
    recorded = read(output / "results.json")
    require(recorded["stage_sha256"] == sha(stage) and recorded["cases"] == rows, "stage result changed")
    return dict(netlist_sha256=sha(netlist), sdf_sha256=sha(sdf),
                audit_sha256=sha(attempt / "audit.json"), path_budget_sha256=sha(path_budget / "results.json"),
                upper_bound_ns=str(bound), cases=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--attempt", type=Path, required=True)
    parser.add_argument("--models", type=Path, help="PDK standard-cell Verilog directory for simulations")
    parser.add_argument("--verify-final", type=Path, metavar="PATH_BUDGET",
                        help="recheck existing runs against the audited final files and sampled-to-STA bound")
    args = parser.parse_args()
    attempt, output = args.attempt.resolve(), args.output.resolve()
    if args.verify_final:
        final = verify_final(attempt, output, args.verify_final)
        write(output / "final-check.json", final)
        rows = final["cases"]
    else:
        stage, netlist, sdf = sources(attempt)
        if not args.models:
            parser.error("--models is required for simulation")
        output.mkdir(parents=True, exist_ok=False)
        with ThreadPoolExecutor(max_workers=len(OFFSETS)) as pool:
            jobs = [pool.submit(simulate, output, args.models.resolve(), netlist, sdf, offset) for offset in OFFSETS]
            require(all(code == 0 for code in [job.result() for job in jobs]), "fractional replay failed")
        rows = cases(output, netlist, sdf)
        write(output / "results.json", dict(corner=CORNER, stage_sha256=sha(stage), netlist_sha256=sha(netlist),
              sdf_sha256=sha(sdf), original_fixture_sha256=sha(ORIGINAL), cases=rows))
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
