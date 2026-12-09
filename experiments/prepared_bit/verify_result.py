"""Link each protocol observation, routed path and official check to the same layout."""

import argparse
import csv
import json
import math
import re
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

from path_budget import LIBRARIES, sha, unique, verify_rtl_sources
from experiments.hx711_timing.firmware import scripted_target
from experiments.prepared_bit.run import spi_image
from tools.check_rtl_test_results import check as check_gate_xml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "qualification_8x4"))
from check_layout import GATE_MODELS, PRECHECK_CASES, exports as final_views  # noqa: E402

sys.path.insert(0, str(HERE / "checks"))
from fractional_phases import verify_final as verify_fractional_phases  # noqa: E402


def read(path):
    return json.loads(path.read_text())


def require(value, why):
    if not value:
        raise ValueError(why)


def verify_waveform(folder, observation):
    with (folder / "pins.csv").open(newline="") as fp:
        rows = list(csv.DictReader(fp))
    require(len(rows) == 625, "incomplete pin capture")
    misses = 0
    delays = []
    prior_rise = -1.0
    for ordinal, r in enumerate(rows):
        frame, bit = divmod(ordinal, 25)
        pulse = bit + 1
        require(
            int(r["frame"]) == frame
            and int(r["pulse"]) == pulse
            and int(r["phase_ns"]) == (bit + 7 * frame) % 25,
            "frame/pulse/phase order",
        )
        expected = str(pulse % 2)
        require(r["expected"] == r["late_low"] == expected, "bit or hold")
        sampled = r["at_100ns"]
        require(sampled in ("0", "1"), "unknown sampled data")
        rise, delay = float(r["clock_rise_ns"]), float(r["transition_delay_ns"])
        require(
            math.isfinite(rise) and rise > prior_rise and 0 <= delay <= 200,
            "missing transition or nonmonotone clock",
        )
        # At exactly 100.000 ns simulator event ordering decides the sampled bit.
        if delay != 100:
            require(
                (sampled == expected) == (delay < 100),
                "sample disagrees with transition",
            )
        prior_rise = rise
        delays.append(delay)
        misses += sampled != expected
    worst = max(delays)
    require(
        [int(observation[k]) for k in ("frames", "edges", "transitions", "missed_late")]
        == [25, 625, 625, 0]
        and min(delays) == float(observation["min_ns"])
        and worst == float(observation["max_ns"])
        and misses == int(observation["missed_100ns"]),
        "trace summary",
    )
    return dict(
        worst_ns=worst,
        missed=misses,
        edges=len(rows),
        pin_trace_sha256=sha(folder / "pins.csv"),
    )


def check_qualification(attempt, gds, gates):
    for name, receipt, rel, count in (
        ("gate", gates, "test/results.xml", 6),
        ("precheck", gds, "tt/precheck/reports/results.xml", 10),
    ):
        source = name
        if receipt.get("execution_source") == "final_export":
            require(name == "gate" and receipt.get("bound_to_final_export") is True and "early_run" not in receipt,
                    "unexpected direct gate receipt")
            tested = attempt / name
            require(sha(tested / "inputs.json") == receipt["inputs_sha256"], "direct gate input manifest changed")
            inputs = read(tested / "inputs.json")
            digest = sha(tested / "test/gate_level_netlist.v")
            require(digest == inputs["netlist_sha256"] == receipt["netlist_sha256"] ==
                    sha(final_views(attempt)["netlist"]), "direct gate netlist differs from final export")
            require(len(inputs["models"]) == len(GATE_MODELS) and
                    {Path(k).name: v for k, v in inputs["models"].items()} == GATE_MODELS, "direct gate models")
        elif receipt.get("bound_to_final_export"):
            source = receipt["early_run"]
            if source != name + "-early":
                require(name == "precheck" and re.fullmatch(r"precheck-native(?:-[0-9]+)?", source),
                        "unexpected staged result")
                native = receipt["klayout"]
                require(native["platform"] == "macOS arm64" and native["version"] == "KLayout 0.30.8"
                        and native["binary_sha256"] == "83777791249df1439936de0dd203e66009e90bf516ad05a752c75ea7d88d216d",
                        "unexpected native precheck executable")
            staged = read(attempt / source / "stage-sources.json")
            require(sha(attempt / staged["state"]) == staged["state_sha256"], "staged state changed")
            fields = ("netlist",) if name == "gate" else ("netlist", "gds", "lef")
            require(staged["sha256"] == receipt["final_views_sha256"] ==
                    {k: receipt[k + "_sha256"] for k in fields}, "staged input identity")
        xml = attempt / source / rel
        require(sha(xml) == receipt["xml_sha256"], name + " XML changed")
        require(
            receipt["counts"]
            == {"passed": count, "errors": 0, "failures": 0, "skipped": 0},
            name + " case counts",
        )
        cases = list(ET.parse(xml).iter("testcase"))
        names = sorted(c.get("name") for c in cases)
        if name == "gate":
            require(
                check_gate_xml(xml, "flex-v3") == count
                and names == sorted(receipt["cases"]),
                "six named functional gate cases",
            )
        else:
            require(
                names == sorted(PRECHECK_CASES) == sorted(receipt["checks"])
                and not any(list(c) for c in cases),
                "ten named layout checks",
            )


def spi_observation(folder, measured, early):
    text = (folder / "simulation.log").read_text(errors="replace")
    samples = re.findall(r"^BYTE phase=(\d+) observed=([a-f0-9]{2})$", text, re.M)
    require(
        [int(phase) for phase, _ in samples] == list(range(25)), "SPI receiver phases"
    )
    observed = [int(value, 16) for _, value in samples]
    errors = sum(bin(value ^ 0xAA).count("1") for value in observed)
    require(
        [
            int(measured[k])
            for k in ("frames", "bits", "phases", "sample_errors", "bad_bytes")
        ]
        == [25, 200, 25, errors, sum(value != 0xAA for value in observed)],
        "SPI byte readback",
    )
    tag = "SAMPLES" if early else "RESULT"
    summary = unique(re.findall(r"^" + tag + r" (.+)$", text, re.M))
    require(
        dict(field.split("=") for field in summary.split()) == measured,
        "SPI raw timing summary",
    )
    if early:
        return "corrupt_bytes" if errors else "all_bytes_correct"
    misses, worst = int(measured["misses_100ns"]), float(measured["worst_ns"])
    require(
        0 <= misses <= 200
        and math.isfinite(worst)
        and worst >= 0
        and (worst == 100 or (misses == 0) == (worst < 100)),
        "SPI launch timing",
    )
    return "missed_deadline" if misses else "met_sampled_deadlines"


def check_case_inputs(case, label, folder, hashes, prepared):
    protocol = "hx711" if label.startswith("hx711-") else "spi"
    early = label.startswith("spi-early-")
    require(
        case["protocol"] == protocol and case["send_early"] == early,
        "protocol or control role",
    )
    require(case["compile_exit"] == 0, "incomplete compilation")
    if protocol == "hx711":
        words = scripted_target((0xAAAAAA,), fast=True, prepared=prepared)
        sources = [
            HERE.parent / "hx711_timing" / name
            for name in ("target_tb.v", "loader_tasks.vh")
        ]
    else:
        words = spi_image(prepared, send_early=early)
        sources = [HERE / "spi_tb.v"]
    if case["sdf_requested"]:
        sources.append(HERE / "annotate.v")
    require(all(hashes.get(p.name) == sha(p) for p in sources), "fixture identity")
    image = folder / "image.hex"
    require(
        len(words) == case["words"]
        and hashes["image.hex"] == sha(image)
        and image.read_text() == "".join(f"{w:04x}\n" for w in words),
        "firmware payload",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("attempt", "matrix", "path-budget", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--identified", action="store_true", help="require the exact build-4 RTL from verified upload")
    parser.add_argument("--require-100ns", type=Path, metavar="QUARTER_PHASE_DIR",
                        help="require positive all-phase margin and 3,750 correct sensor samples")
    args = parser.parse_args()
    if args.require_100ns and not args.identified:
        parser.error("--require-100ns requires --identified")
    attempt, matrix = args.attempt.resolve(), args.matrix.resolve()
    qual = read(attempt / "audit.json")
    budget = read(args.path_budget / "results.json")
    gds = read(attempt / "precheck/result.json")
    gates = read(attempt / "gate/result.json")
    manifest = read(matrix / "matrix.json")
    exports = qual["exports_sha256"]
    views = final_views(attempt)
    views["spef"] = unique((attempt / "run/final/spef/nom").glob("*.spef"))
    require(
        all(sha(path) == exports[name] for name, path in views.items()),
        "layout export changed",
    )
    stage = unique((attempt / "run").glob("*-openroad-stapostpnr/state_out.json"))
    require(sha(stage) == manifest["stage_sha256"], "matrix source stage")
    check_qualification(attempt, gds, gates)
    require(
        qual["status"] == gds["status"] == gates["status"] == "passed", "qualification"
    )
    require(
        qual["schema"] == "buscraft-matched-8x4-audit-v1"
        and qual["rc_corner"] == "nom"
        and qual["checked_physical_metrics"] == 28,
        "physical coverage",
    )
    require(
        gates["netlist_sha256"] == exports["netlist"]
        and all(gds[k + "_sha256"] == exports[k] for k in ("gds", "lef", "netlist")),
        "official check inputs",
    )
    require(
        manifest["netlist_sha256"] == exports["netlist"] == budget["netlist"],
        "netlist binding",
    )
    require(
        manifest["core_sha256"] == qual["source"]["inputs_sha256"]["src/flex_core.v"],
        "core identity",
    )
    require(budget["physical_audit"] == sha(attempt / "audit.json"), "path audit")
    require(
        all(v == 0 for v in manifest["simulation_exit"].values()), "incomplete matrix"
    )
    corners = qual["signoff_corners"]
    require(
        all(sha(attempt / v["sdf_file"]) == v["sdf_sha256"] for v in corners.values()),
        "exported SDF changed",
    )
    require(
        manifest["sdf_sha256"] == {k: v["sdf_sha256"] for k, v in corners.items()},
        "SDF views",
    )
    require(
        set(budget["corners"]) == set(LIBRARIES)
        and set(corners) == {"nom_" + k for k in LIBRARIES},
        "three STA corners",
    )
    require(
        all(budget[key] == exports[key] for key in ("netlist", "spef", "sdc")),
        "STA exported inputs",
    )
    if "stock_signoff_sdc_sha256" in qual:
        require(budget.get("signoff_sdc") == qual["stock_signoff_sdc_sha256"], "STA signoff profile")
    for corner, library in LIBRARIES.items():
        values = budget["corners"][corner]
        require(
            values["liberty"] == library
            and abs(values["upper_bound_ns"] + values["margin_to_100ns"] - 100)
            < 0.00002,
            "STA library or margin",
        )
    require(
        (budget["clock_ns"], budget["input_external_ns"], budget["output_external_ns"])
        == (25, 10, 10)
        and budget["response_core_cycles"] in (3, 4),
        "STA profile",
    )
    prepared = budget["response_core_cycles"] == 3
    rtl_sha256 = verify_rtl_sources(qual["source"]["inputs_sha256"], prepared, args.identified)
    require(
        manifest["core_sha256"] == rtl_sha256["flex_core.v"], "instruction latency / core identity"
    )
    if args.identified:
        require(manifest.get("rtl_sha256") == budget.get("rtl_sha256") == rtl_sha256,
                "build-4 source binding across layout, sensor replay and endpoint timing")
        identity_dir = attempt / "identity-early"
        identity = read(identity_dir / "result.json")
        id_log = identity_dir / "pins.log"
        reference = read(HERE / "identified-upload.json")["prepared"]["identity"]
        require(qual.get("hardware_identity") == reference == identity["expected"]
                and identity["observed_by_engine"] == [reference, reference]
                and identity["status"] == "passed" and identity["netlist_sha256"] == exports["netlist"]
                and identity["pins_log_sha256"] == sha(id_log), "routed diagnostic readback on both engines")
        fields = ("magic", "loader_abi", "isa", "features", "program_words", "build_profile")
        observed = re.findall(r"^IDENTITY .*", id_log.read_text(), re.M)
        require(observed == [f"IDENTITY {i} {j} {reference[field]:04x}" for i in (0, 1)
                             for j, field in enumerate(fields)], "unexpected hardware ID pin capture")
    slow = unique(k for k in corners if k.startswith("nom_slow_"))
    expected = {"hx711-" + k for k in corners} | {
        "hx711-functional",
        "spi-functional",
        "spi-" + slow,
    }
    if not prepared:
        expected.add("spi-early-" + slow)
    require(
        set(manifest["results"]) == expected == set(manifest["simulation_exit"]),
        "matrix coverage",
    )
    out = dict(
        source_head=qual["source"]["source_head"],
        core_sha256=manifest["core_sha256"],
        physical_audit_sha256=sha(attempt / "audit.json"),
        exports_sha256=exports,
        physical_checks=28,
        prechecks=gds["checks"],
        gate_tests=gates,
        stdcell_area_um2=qual["stdcell_area_um2"],
        area_including_fill_um2=qual["area_including_fill_um2"],
        prepared=prepared,
        corners=budget["corners"],
        workloads={},
    )
    if args.identified:
        out.update(build_profile=4, rtl_sha256=rtl_sha256,
                   gate_identity=reference, gate_identity_trace_sha256=sha(id_log))
    digest_of_models = {
        "sg13cmos5l_stdcell.v": "485945f1b167daa68354548f46c95bdbff7d931516fc5b4edd47f2e2cd555735",
        "sg13cmos5l_udp.v": "5491a3edf7468792b5222e7abe057e0583a407c01b2086d4fd44a55b6cf88055",
    }
    for label, digest in sorted(manifest["results"].items()):
        folder = matrix / label
        result = folder / "result.json"
        require(sha(result) == digest, "individual run changed")
        case = read(result)
        require(
            case["status"]
            in (
                "missed_deadline",
                "met_sampled_deadlines",
                "corrupt_bytes",
                "all_bytes_correct",
            ),
            "simulator failure",
        )
        require(
            case["prepared"] == prepared
            and case["input_delay_ns"] == case["output_delay_ns"] == 10,
            "profile",
        )
        hashes = {Path(k).name: v for k, v in case["inputs_sha256"].items()}
        check_case_inputs(case, label, folder, hashes, prepared)
        require(
            hashes["tt_um_stephen_ebert_flex.nl.v"] == exports["netlist"],
            "simulated netlist",
        )
        require(
            all(hashes.get(k) == v for k, v in digest_of_models.items()),
            "simulation cell models",
        )
        corner = next((k for k in corners if label.endswith(k)), None)
        if corner:
            require(
                case["sdf_requested"] and case["other_annotation_diagnostics"] == 0,
                "SDF diagnostics",
            )
            require(
                unique(v for k, v in hashes.items() if k.endswith(".sdf"))
                == corners[corner]["sdf_sha256"],
                "annotated corner",
            )
            require(
                case["unsupported_timingcheck_sections"]
                == case["expected_timingcheck_sections"]
                > 0,
                "missing timing-check diagnostic",
            )
        else:
            require(not case["sdf_requested"], "unexpected SDF")
        details = dict(
            status=case["status"],
            receipt_sha256=digest,
            measurements=case["measurements"],
        )
        if case["protocol"] == "hx711":
            details["waveform"] = verify_waveform(folder, case["measurements"])
            expected_status = (
                "missed_deadline"
                if details["waveform"]["missed"]
                else "met_sampled_deadlines"
            )
            require(
                case["simulation_exit"] == int(bool(details["waveform"]["missed"])),
                "HX711 simulator status",
            )
        else:
            require(case["simulation_exit"] == 0, "SPI simulator exit")
            expected_status = spi_observation(
                folder, case["measurements"], case["send_early"]
            )
        require(case["status"] == expected_status, "result classification")
        details["simulation_log_sha256"] = sha(folder / "simulation.log")
        out["workloads"][label] = details
    # Reconstruct the bound independently from the clock and data rows.
    net = attempt / "run/final/nl/tt_um_stephen_ebert_flex.nl.v"
    subprocess.run(
        [
            sys.executable,
            Path(__file__).parent / "checks/review_paths.py",
            args.path_budget,
            net,
            "--matrix",
            matrix,
            "--implementation",
            "prepared" if prepared else "release",
        ],
        check=True,
    )
    if args.identified:
        sampled = [out["workloads"]["hx711-" + corner]["waveform"] for corner in corners]
        missed = sum(case["missed"] for case in sampled)
        upper_bound = max(case["upper_bound_ns"] for case in budget["corners"].values())
        out["hx711_100ns"] = dict(
            sampled_edges=sum(case["edges"] for case in sampled),
            missed_samples=missed,
            worst_sampled_ns=max(case["worst_ns"] for case in sampled),
            worst_bound_ns=upper_bound,
            modeled_margin_ns=round(100 - upper_bound, 5),
            all_samples_met_deadline=missed == 0,
            unrestricted_endpoint_bound_below_100ns=upper_bound < 100,
        )
    if args.require_100ns:
        fractional = verify_fractional_phases(attempt, args.require_100ns, args.path_budget)
        deadline = out["hx711_100ns"]
        samples = deadline["sampled_edges"] + sum(row["edges"] for row in fractional["cases"])
        misses = deadline["missed_samples"] + sum(row["missed"] for row in fractional["cases"])
        # Both trace readers also check the data held through the low clock interval.
        require(samples == 3750 and misses == 0, f"HX711 missed {misses} deadlines across {samples} samples")
        require(deadline["unrestricted_endpoint_bound_below_100ns"],
                f"HX711 worst all-phase bound {deadline['worst_bound_ns']:.5f} ns must be below 100 ns")
        out["hx711_qualification"] = dict(
            status="passed", sampled_edges=samples, missed_samples=misses, late_low_errors=0,
            worst_sampled_ns=max(deadline["worst_sampled_ns"],
                                 *(float(row["worst_ns"]) for row in fractional["cases"])),
            modeled_margin_ns=deadline["modeled_margin_ns"], fractional=fractional,
        )
    args.output.write_text(json.dumps(out, indent=2) + "\n")
    print("Verified", len(expected), "workloads against", exports["netlist"])


if __name__ == "__main__":
    main()
