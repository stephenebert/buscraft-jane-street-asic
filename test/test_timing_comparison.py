"""Evidence checks must reject incomplete or inconsistent direct RTL reports."""

from copy import deepcopy
from dataclasses import asdict
import json
from pathlib import Path

import pytest

from tools.check_program_timing import analyze, digest
from tools.check_timing_comparison import check_declaration, domain, inspect_baseline, main, validate_outputs
from tools.program_timing import run_uart_case

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def evidence():
    # Fixture uses the previously tested program, never the held-out revision.
    contract = json.loads((ROOT / "examples/timing/uart_original.json").read_text())
    contract["commands"] = [0, 255]
    contract["timing"]["bit_period_units"] = [480, 512]
    analysis, _ = analyze(contract)
    records = [{**asdict(case), **run_uart_case(contract["program"], case)} for case in domain(contract)]
    metrics = dict(suite="uart_timing_grid_baseline", status="passed", program_loads=1,
                   contract_sha256=digest(contract), cases=records,
                   rows=[{key: row[key] for key in ("bit_period_units", "cases", "passed", "failed_cases_by_requirement")}
                         for row in analysis["rows"]])
    return contract, metrics, analysis


def test_audit_accepts_complete_passing_and_failing_rows(evidence):
    contract, metrics, analysis = evidence
    assert {row["passed"] for row in analysis["rows"]} == {False, True}
    result = inspect_baseline(contract, metrics, analysis)
    assert result["passed"] and result["exact_observations_compared"] == 8


@pytest.mark.parametrize("mutation", ["drop", "duplicate", "different_byte", "different_phase",
                                      "missing_identity", "boolean_identity"])
def test_rejects_changed_case_coverage(evidence, mutation):
    contract, metrics, analysis = evidence
    if mutation == "drop":
        metrics["cases"].pop()
    elif mutation == "duplicate":
        metrics["cases"][-1] = deepcopy(metrics["cases"][0])
    elif mutation == "different_byte":
        metrics["cases"][0]["command"] = 1
    elif mutation == "different_phase":
        metrics["cases"][0]["start_phase_ps"] = 1
    elif mutation == "missing_identity":
        del metrics["cases"][0]["end_guard_clocks"]
    else:
        metrics["cases"][0]["command"] = False
    with pytest.raises(ValueError):
        inspect_baseline(contract, metrics, analysis)


@pytest.mark.parametrize("field", ["readback", "paused", "fault", "released", "ownership_ok"])
def test_rejects_observation_difference_even_if_summary_unchanged(evidence, field):
    contract, metrics, analysis = evidence
    old = metrics["cases"][0][field]
    metrics["cases"][0][field] = old ^ 1 if field == "readback" else not old
    with pytest.raises(ValueError, match="RTL and program model differ"):
        inspect_baseline(contract, metrics, analysis)


@pytest.mark.parametrize("field", ["paused", "fault", "released", "ownership_ok"])
def test_rejects_integer_status_flags(evidence, field):
    contract, metrics, analysis = evidence
    metrics["cases"][0][field] = int(metrics["cases"][0][field])
    with pytest.raises(ValueError, match="boolean"):
        inspect_baseline(contract, metrics, analysis)


@pytest.mark.parametrize("target", ["baseline", "analysis"])
@pytest.mark.parametrize("mutation", ["missing_row", "wrong_count", "wrong_verdict", "wrong_failure_count"])
def test_rejects_inconsistent_timing_envelope(evidence, target, mutation):
    contract, metrics, analysis = evidence
    rows = (metrics if target == "baseline" else analysis)["rows"]
    if mutation == "missing_row":
        rows.pop()
    elif mutation == "wrong_count":
        rows[0]["cases"] -= 1
    elif mutation == "wrong_verdict":
        rows[0]["passed"] = not rows[0]["passed"]
    else:
        rows[0]["failed_cases_by_requirement"]["data"] = 0
    with pytest.raises(ValueError):
        inspect_baseline(contract, metrics, analysis)


@pytest.mark.parametrize("field,value", [("status", "incomplete"), ("suite", "unrelated"),
                                         ("contract_sha256", "wrong"), ("program_loads", 8)])
def test_rejects_wrong_run_metadata(evidence, field, value):
    contract, metrics, analysis = evidence
    metrics[field] = value
    with pytest.raises(ValueError):
        inspect_baseline(contract, metrics, analysis)


def test_workload_and_plan_match_predeclared_commit():
    check_declaration()


@pytest.mark.parametrize("relative", ["examples/timing/uart_held_out.json", "docs/timing-comparison-plan.md",
                                      "src/project.v", "tools/check_timing_comparison.py"])
def test_cli_rejects_input_overwrite_before_writing(monkeypatch, relative):
    target = ROOT / relative
    before = target.read_bytes()
    monkeypatch.setattr("sys.argv", ["check_timing_comparison.py", "--output", str(target)])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
    assert target.read_bytes() == before


def test_rejects_overlapping_output_locations(tmp_path):
    with pytest.raises(ValueError, match="outside"):
        validate_outputs(tmp_path, tmp_path / "1/direct_rtl/rtl-metrics.json")
    with pytest.raises(ValueError, match="contain comparison inputs"):
        validate_outputs(ROOT, tmp_path / "report.json")
