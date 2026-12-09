"""Failure-path tests for the physical report gate, without running EDA tools."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tools.check_physical_reports import check_reports


CORNERS = ("nom_fast_1p32V_m40C", "nom_slow_1p08V_125C", "nom_typ_1p20V_25C")
COUNTS = (
    "design__max_fanout_violation__count",
    "design__max_slew_violation__count",
    "design__max_cap_violation__count",
    "timing__setup_vio__count",
    "timing__hold_vio__count",
    "timing__unannotated_net_filtered__count",
)
SLACKS = ("timing__setup__ws", "timing__hold__ws")
AGGREGATES = ("magic__drc_error__count", "route__drc_errors",
              "design__lvs_error__count", "route__antenna_violation__count")


@pytest.fixture
def reports():
    metrics = {key: 0 for key in AGGREGATES}
    for corner in CORNERS:
        for key in COUNTS:
            metrics[key + "__corner:" + corner] = 0
        for key in SLACKS:
            metrics[key + "__corner:" + corner] = 0.125
    return metrics, {"STA_CORNERS": list(CORNERS)}


def test_valid_reports_and_unrelated_metrics(reports):
    metrics, resolved = reports
    # Raw counts include excluded nets; the filtered metric is the requirement.
    metrics["timing__unannotated_net__count"] = 58
    metrics["design__disconnected_pin__count"] = 5
    metrics["timing__setup_r2r__ws"] = float("inf")
    metrics["design__max_fanout_violation__count"] = 0
    metrics["timing__hold__ws__corner:" + CORNERS[0]] = 0.0
    metrics["route__drc_errors"] = 0.0
    assert check_reports(metrics, resolved) == []


@pytest.mark.parametrize("corner", CORNERS)
@pytest.mark.parametrize("metric", COUNTS + SLACKS)
def test_every_corner_metric_is_required(reports, corner, metric):
    metrics, resolved = reports
    key = metric + "__corner:" + corner
    del metrics[key]
    errors = check_reports(metrics, resolved)
    assert len(errors) == 1
    assert key in errors[0] and "missing" in errors[0]


@pytest.mark.parametrize("metric", AGGREGATES)
def test_every_aggregate_is_required_and_nonzero_fails(reports, metric):
    metrics, resolved = reports
    metrics[metric] = 1
    assert len(check_reports(metrics, resolved)) == 1
    del metrics[metric]
    assert "missing" in check_reports(metrics, resolved)[0]


@pytest.mark.parametrize("value", [1, -1, 0.5, float("inf"), float("-inf"),
                                   float("nan"), None, True, False, "0", [], {}])
def test_counts_reject_invalid_values(reports, value):
    metrics, resolved = reports
    metrics["design__max_fanout_violation__count__corner:" + CORNERS[1]] = value
    assert len(check_reports(metrics, resolved)) == 1


@pytest.mark.parametrize("value", [-0.001, float("inf"), float("-inf"),
                                   float("nan"), None, True, False, "0", [], {}])
@pytest.mark.parametrize("metric", SLACKS)
def test_slacks_reject_invalid_values(reports, value, metric):
    metrics, resolved = reports
    metrics[metric + "__corner:" + CORNERS[0]] = value
    assert len(check_reports(metrics, resolved)) == 1


@pytest.mark.parametrize("corners", [None, [], "nom_typ", {}, [None], [True], [3],
                                     [""], [" "], ["x", "x"]])
def test_invalid_corner_lists_fail(reports, corners):
    metrics, resolved = reports
    resolved["STA_CORNERS"] = corners
    assert "STA_CORNERS" in check_reports(metrics, resolved)[0]


def test_missing_corner_list_and_wrong_top_level_types(reports):
    metrics, resolved = reports
    assert check_reports(metrics, {})
    assert check_reports([], resolved)
    assert check_reports(metrics, [])
    assert check_reports(None, None)


def test_new_configured_corner_cannot_pass_using_old_aggregates(reports):
    metrics, resolved = reports
    resolved["STA_CORNERS"].append("another_corner")
    metrics["timing__setup_vio__count"] = 0
    metrics["timing__hold_vio__count"] = 0
    errors = check_reports(metrics, resolved)
    assert len(errors) == 8
    assert all("another_corner" in error for error in errors)


def test_all_detected_failures_are_reported(reports):
    metrics, resolved = reports
    for corner in CORNERS:
        metrics["design__max_fanout_violation__count__corner:" + corner] = 70
    errors = check_reports(metrics, resolved)
    assert len(errors) == 3
    assert all("got 70" in error for error in errors)


def test_cli_success_failure_and_missing_input(reports, tmp_path):
    metrics, resolved = reports
    (tmp_path / "final").mkdir()
    metric_path = tmp_path / "final/metrics.json"
    metric_path.write_text(json.dumps(metrics))
    (tmp_path / "resolved.json").write_text(json.dumps(resolved))
    script = Path(__file__).resolve().parents[1] / "tools/check_physical_reports.py"
    command = [sys.executable, str(script), str(tmp_path)]
    result = subprocess.run(command, capture_output=True, text=True)
    assert result.returncode == 0
    assert "3 STA corners, 8 checks per corner, 4 aggregate checks" in result.stdout
    metrics["route__drc_errors"] = 1
    metric_path.write_text(json.dumps(metrics))
    result = subprocess.run(command, capture_output=True, text=True)
    assert result.returncode == 1 and "route__drc_errors" in result.stderr
    metric_path.write_text("invalid json")
    assert subprocess.run(command, capture_output=True).returncode == 1
    metric_path.unlink()
    assert subprocess.run(command, capture_output=True).returncode == 1
