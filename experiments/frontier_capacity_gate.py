"""One P7 pass through the unchanged readout flow; preserve the earlier report."""

import json
from pathlib import Path
import time

import frontier_readout_gate as gate


ROOT = gate.ROOT
PLAN = ROOT / "docs/archive/plans/frontier-capacity-experiment-plan.md"
OLD = ROOT / "results/frontier_readout_gate.json"
OUTPUT = ROOT / "results/frontier_capacity_gate.json"


def verify_artifacts(value):
    if isinstance(value, dict):
        if "path" in value and "sha256" in value:
            if gate.sha(ROOT / value["path"]) != value["sha256"]:
                raise AssertionError("changed artifact: " + value["path"])
        for child in value.values():
            verify_artifacts(child)
    elif isinstance(value, list):
        for child in value:
            verify_artifacts(child)


def main():
    old = json.loads(OLD.read_text())
    if not old["complete"] or old["errors"]:
        raise AssertionError("earlier comparison incomplete")
    hashes = gate.sources()
    if hashes != old["source_sha256"]:
        raise AssertionError("earlier source inputs changed")
    verify_artifacts(old)
    old_hash = gate.sha(OLD)
    hashes.update({gate.rel(Path(__file__)): gate.sha(Path(__file__)),
                   gate.rel(PLAN): gate.sha(PLAN)})
    frontier_mapping = next(v for v in old["mapping"] if v["id"] == "byte_frontier-r5")
    frontier_analysis = next(v for v in old["timing_and_power"] if v["id"] == "byte_frontier-r5")
    if not frontier_analysis["timing"]["setup_met_20mhz_unrouted"]:
        raise AssertionError("reference frontier did not meet setup")
    gate.BUILD = ROOT / "build/frontier-capacity-gate"
    gate.BUILD.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    report = {
        "scope": "Unchanged P7 interner versus recorded R5 frontier with common public readout",
        "source_sha256": hashes,
        "prior_report": gate.artifact(OLD),
        "prior_sources_tools_and_artifacts_verified": True,
        "configuration": old["configuration"],
        "pdk_revision": old["pdk_revision"],
        "liberty": old["liberty"],
        "tools": old["tools"],
        "capacity_relation": "P7 covers current contexts of nonoverflowing R5 executions under the restricted model; not identical fault domains",
        "limitations": old["limitations"] + [
            "One workload and one Boolean power-up pattern; small estimated differences are not physical-power evidence.",
            "This comparison cannot establish originality."],
        "recorded_frontier": {"mapping": frontier_mapping, "timing_and_power": frontier_analysis},
        "errors": [], "complete": False,
    }

    def save():
        report["elapsed_seconds"] = round(time.monotonic() - started, 3)
        OUTPUT.write_text(json.dumps(report, indent=2) + "\n")

    save()
    try:
        selected, refs, r, p = gate.reference()
        if (r, p) != (5, 6):
            raise AssertionError("fixture minima changed")
        report["reference"] = refs
        v = gate.variant("byte_interned", 7)
        report["functional"] = gate.functional(v, selected)
        if not all(f["completed"] for f in report["functional"]["fixtures"]):
            raise AssertionError("P7 did not complete both fixtures")
        report["mapping"] = gate.mapping(v, gate.liberty_cells(gate.LIB))
        save()
        model, sequential = gate.old_analysis.make_cell_models(gate.BUILD / "analysis")
        report["timing_and_power"] = gate.timing_and_power(v, selected, model, sequential, True)
        analysis = report["timing_and_power"]
        if not analysis["timing"]["setup_met_20mhz_unrouted"]:
            raise AssertionError("P7 did not meet setup")
        scenario = analysis["power"]["scenarios"][0]
        fscenario = frontier_analysis["power"]["scenarios"][0]
        keys = tuple(old["energy_comparison_equal_work"])
        if any(scenario[key] != fscenario[key] for key in keys):
            raise AssertionError("comparison work or window differs")
        report["energy_comparison_equal_work"] = {key: scenario[key] for key in keys}
        area_ratio = frontier_mapping["cell_area_um2"] / report["mapping"]["cell_area_um2"]
        power_ratio = fscenario["power_watts"]["Total"]["total"] / scenario["power_watts"]["Total"]["total"]
        rejected = area_ratio > 1 and power_ratio >= 1
        report["comparison"] = {
            "frontier_area_change_percent": 100 * (area_ratio - 1),
            "frontier_estimated_power_change_percent": 100 * (power_ratio - 1),
            "reject_active_submission_lead": rejected,
            "decision": ("Drop this implementation as active submission lead" if rejected else
                         "Retain only the modeled tradeoff; practical importance and originality unestablished"),
        }
        if gate.sha(OLD) != old_hash:
            raise AssertionError("earlier report changed")
        for path, digest in hashes.items():
            if gate.sha(ROOT / path) != digest:
                raise AssertionError("source changed during run: " + path)
        verify_artifacts(report)
        report["complete"] = True
    except Exception as error:
        report["errors"].append(str(error))
        save()
        raise
    save()
    print(json.dumps(report["comparison"], indent=2), flush=True)
    print("Wrote " + str(OUTPUT), flush=True)


if __name__ == "__main__":
    main()
