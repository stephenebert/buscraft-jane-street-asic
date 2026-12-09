"""Contract and evidence checks for the reusable timing command line.

These unit tests do not substitute for pin-level RTL replay. Mocked replay calls
test reporting and failure propagation, never the correctness of a waveform.
"""

from copy import deepcopy
import json

import pytest

from tools import check_program_timing as cli
from tools.protocol_program import uart_rx_program
from tools.spi_timing_program import spi_timing_program


def spi_contract(variant="baseline", high=(5,), low=(4,), setup=1, hold=1):
    return dict(schema_version=1, name="independent contract fixture", protocol="spi_echo",
                program=spi_timing_program(variant).words, commands=[0xA6],
                timing=dict(high_clocks=list(high), low_clocks=list(low),
                            setup_clocks=setup, hold_clocks=hold),
                model="ideal_two_stage_common_phase")


def uart_contract():
    return dict(schema_version=1, name="UART contract fixture", protocol="uart_rx",
                program=uart_rx_program(32), commands=[0xA6],
                timing=dict(bit_period_units=[512], end_guard_clocks=64),
                model="ideal_two_stage_common_phase")


def _rehash_bundle(bundle):
    # Checksums detect changed files, not an author intentionally rebuilding a
    # bundle. Rehash mutations to exercise the separate semantic consistency checks.
    bundle["contract_sha256"] = cli.digest(bundle["contract"])
    bundle["program_sha256"] = cli.digest(bundle["contract"]["program"])
    bundle["cases_sha256"] = cli.digest(bundle["cases"])
    bundle["analysis_sha256"] = cli.digest(bundle["analysis"])


def test_supported_contracts_and_explicit_payload_scope():
    assert cli.validate_contract(spi_contract()) == [0xA6]
    assert cli.validate_contract(uart_contract()) == [0xA6]
    contract = spi_contract()
    contract["commands"] = "all"
    assert cli.validate_contract(contract) == list(range(256))


@pytest.mark.parametrize("field,value", [
    ("schema_version", True), ("schema_version", 2), ("name", ""),
    ("protocol", "spi_arbitrary"), ("model", "one_or_two_sync_cycles"),
    ("model", {"jitter": 1}), ("commands", []), ("commands", [True]),
    ("commands", [1, 1]), ("commands", [256]), ("commands", "some"),
    ("program", [0xC200]), ("program", [0xD001]), ("program", [True]),
])
def test_unsupported_contract_values_fail_closed(field, value):
    contract = spi_contract()
    contract[field] = value
    with pytest.raises(ValueError):
        cli.validate_contract(contract)


@pytest.mark.parametrize("field,value", [
    ("high_clocks", []), ("high_clocks", [5, 4]), ("high_clocks", [5, 5]),
    ("low_clocks", [True]), ("setup_clocks", 0), ("setup_clocks", 1.5),
    ("hold_clocks", 0.5), ("hold_clocks", 65),
])
def test_spi_timing_values_fail_closed(field, value):
    contract = spi_contract()
    contract["timing"][field] = value
    with pytest.raises(ValueError):
        cli.validate_contract(contract)


@pytest.mark.parametrize("location", ["contract", "timing"])
def test_unknown_fields_are_not_ignored_in_contract(location):
    contract = spi_contract()
    target = contract if location == "contract" else contract["timing"]
    target["jitter_units"] = 1
    with pytest.raises(ValueError):
        cli.validate_contract(contract)


def test_program_setup_and_hold_tradeoff_depends_on_peer_contract():
    baseline, baseline_bundle = cli.analyze(spi_contract(high=(5,), low=(5,), hold=5))
    early, early_bundle = cli.analyze(spi_contract("early_reply", high=(5,), low=(5,), hold=5))
    assert baseline["contract_satisfied"]
    assert not early["contract_satisfied"]
    row = early["rows"][0]
    assert row["failed_cases_by_requirement"]["hold"] > 0
    assert row["failed_cases_by_requirement"]["setup"] == 0
    for bundle in (baseline_bundle, early_bundle):
        cli.validate_bundle(bundle)
    witness = next(case for case in early_bundle["cases"] if case["reason"] == "counterexample")
    verdict = cli.case_requirements(early_bundle["contract"], witness, witness["expected"])
    assert not verdict["hold"]
    assert all(value for name, value in verdict.items() if name != "hold")


@pytest.mark.parametrize("variant,high,low,setup,hold", [
    ("baseline", 5, 4, 1, 1), ("early_reply", 4, 4, 1, 1),
    ("early_reply", 5, 5, 1, 5), ("baseline", 5, 5, 2, 1),
])
def test_whole_cycle_bounds_produce_concrete_failing_replays(variant, high, low, setup, hold):
    summary, bundle = cli.analyze(spi_contract(variant, (high,), (low,), setup, hold))
    assert not summary["contract_satisfied"]
    assert summary["counterexamples"] == 1
    witness, = [case for case in bundle["cases"] if case["reason"] == "counterexample"]
    assert not all(cli.case_requirements(bundle["contract"], witness, witness["expected"]).values())
    assert witness["expected"]["response"] == witness["expected"]["command_readback"] == 0xA6
    cli.validate_bundle(bundle)


def test_bundle_round_trip_preserves_exact_program_waveform_and_contract():
    summary, bundle = cli.analyze(spi_contract(high=(5, 12), low=(4, 12)))
    detached = json.loads(json.dumps(bundle))
    cli.validate_bundle(detached)
    assert detached == bundle
    assert bundle["contract_sha256"] == cli.digest(bundle["contract"])
    assert bundle["program_sha256"] == cli.digest(bundle["contract"]["program"])
    assert {case["reason"] for case in bundle["cases"]} == {"counterexample", "passing_control"}
    assert summary["replay_cases"] == len(bundle["cases"])


@pytest.mark.parametrize("mutation", [
    "contract", "program", "waveform", "timing", "observations", "classification",
    "duplicate", "empty", "extra_bundle", "extra_case", "boolean_schema",
])
def test_changed_or_unsupported_bundle_is_rejected(mutation):
    _, bundle = cli.analyze(spi_contract())
    if mutation == "contract":
        bundle["contract"]["timing"]["hold_clocks"] += 1
    elif mutation == "program":
        bundle["cases"][0]["program"] = [0]
    elif mutation == "waveform":
        bundle["cases"][0]["phase_units"] = 1
    elif mutation == "timing":
        bundle["cases"][0]["required_setup_units"] = 32
    elif mutation == "observations":
        del bundle["cases"][0]["expected"]["response"]
    elif mutation == "classification":
        bundle["cases"][0]["reason"] = "passing_control"
    elif mutation == "duplicate":
        bundle["cases"].append(deepcopy(bundle["cases"][0]))
    elif mutation == "empty":
        bundle["cases"].clear()
    elif mutation == "extra_bundle":
        bundle["jitter_units"] = 1
    elif mutation == "extra_case":
        bundle["cases"][0]["jitter_units"] = 1
    elif mutation == "boolean_schema":
        bundle["schema_version"] = True
    if mutation not in ("contract", "empty", "duplicate"):
        _rehash_bundle(bundle)
    with pytest.raises((ValueError, KeyError)):
        cli.validate_bundle(bundle)


def test_missing_counterexample_cannot_leave_a_valid_partial_bundle():
    _, bundle = cli.analyze(spi_contract(high=(5, 12), low=(4, 12)))
    bundle["cases"] = [case for case in bundle["cases"] if case["reason"] != "counterexample"]
    assert bundle["cases"]  # A nonempty passing subset is not the emitted evidence set.
    bundle["analysis"]["replay_cases"] = len(bundle["cases"])
    _rehash_bundle(bundle)
    with pytest.raises(ValueError):
        cli.validate_bundle(bundle)


@pytest.mark.parametrize("mutation", ["missing_row", "missing_payload_phase", "changed_violations"])
def test_rehashed_analysis_must_still_cover_contract_and_bind_witness(mutation):
    _, bundle = cli.analyze(spi_contract(high=(5, 12), low=(4, 12)))
    analysis = bundle["analysis"]
    if mutation == "missing_row":
        analysis["rows"].pop()
    elif mutation == "missing_payload_phase":
        analysis["rows"][0]["cases"] -= 1
        analysis["analyzed_cases"] -= 1
    else:
        row = next(row for row in analysis["rows"] if row["counterexample"])
        row["counterexample"]["violated"] = ["hold"]
    _rehash_bundle(bundle)
    with pytest.raises(ValueError):
        cli.validate_bundle(bundle)


def test_failed_analysis_row_requires_a_concrete_witness(monkeypatch):
    contract = spi_contract()
    row = cli.analyze_spi(contract["program"], 5, 4, [0xA6], 1, 1)
    assert not row["passed"]
    row["counterexample"] = None
    monkeypatch.setattr(cli, "analyze_spi", lambda *args: row)
    with pytest.raises(ValueError):
        cli.analyze(contract)


def test_uart_bundle_uses_same_contract_and_evidence_api():
    contract = uart_contract()
    summary, bundle = cli.analyze(contract)
    assert summary["contract_satisfied"]
    assert summary["commands_checked"] == 1 and not summary["all_byte_values"]
    cli.validate_bundle(bundle)
    for case in bundle["cases"]:
        assert case["program"] == contract["program"]
        assert all(cli.case_requirements(contract, case, case["expected"]).values())
    # Updating the hash cannot place a case outside the declared timing grid.
    bundle["contract"]["timing"]["bit_period_units"] = [511]
    bundle["contract_sha256"] = cli.digest(bundle["contract"])
    with pytest.raises(ValueError):
        cli.validate_bundle(bundle)


def test_canonical_digest_is_independent_of_mapping_order():
    assert cli.digest({"a": 1, "b": 2}) == cli.digest({"b": 2, "a": 1})
    assert cli.digest([1, 2]) != cli.digest([2, 1])


def _invoke(monkeypatch, tmp_path, contract, replay_result=None):
    source = tmp_path / "input.json"
    source.write_text(json.dumps(contract))
    output = tmp_path / "out"
    argv = ["check_program_timing", "--contract", str(source), "--output-dir", str(output)]
    if replay_result is not None:
        argv.append("--replay")
        monkeypatch.setattr(cli, "replay", lambda *args: replay_result)
    monkeypatch.setattr(cli.sys, "argv", argv)
    monkeypatch.setattr(cli, "source_hashes", lambda: {})
    code = cli.main()
    return code, json.loads((output / "report.json").read_text()), output


@pytest.mark.parametrize("variant,high,low,status,code", [
    ("baseline", 5, 4, "counterexample", 1),
    ("early_reply", 5, 4, "satisfied", 0),
    ("baseline", 12, 12, "satisfied", 0),
])
def test_analysis_status_means_contract_conformance(monkeypatch, tmp_path, variant, high, low, status, code):
    actual_code, report, _ = _invoke(monkeypatch, tmp_path, spi_contract(variant, (high,), (low,)))
    assert actual_code == code and report["status"] == status
    assert report["analysis"]["contract_satisfied"] == (code == 0)


def test_reproducing_a_failure_does_not_pass_its_contract(monkeypatch, tmp_path):
    code, report, output = _invoke(monkeypatch, tmp_path, spi_contract(), {"passed": True})
    assert code == 1 and report["status"] == "counterexample"
    assert report["replay"]["passed"] and not report["analysis"]["contract_satisfied"]
    monkeypatch.setattr(cli.sys, "argv", ["check_program_timing", "--replay-only",
                        str(output / "bundle.json"), "--output-dir", str(tmp_path / "detached")])
    monkeypatch.setattr(cli, "analyze", lambda *args: pytest.fail("replay-only ran analysis"))
    assert cli.main() == 0
    detached = json.loads((tmp_path / "detached/report.json").read_text())
    assert detached["status"] == "reproduced"
    assert "analysis" not in detached


def test_failed_reproduction_invalidates_otherwise_passing_analysis(monkeypatch, tmp_path):
    code, report, _ = _invoke(monkeypatch, tmp_path, spi_contract("early_reply"), {"passed": False})
    assert code == 2 and report["status"] == "failed"
    assert report["analysis"]["contract_satisfied"]


def test_invalid_input_overwrites_stale_success_with_failed_report(monkeypatch, tmp_path):
    output = tmp_path / "out"
    output.mkdir()
    (output / "report.json").write_text('{"status": "satisfied"}')
    contract = spi_contract()
    contract["model"] = "variable_synchronizer_latency"
    code, report, _ = _invoke(monkeypatch, tmp_path, contract)
    assert code == 2 and report["status"] == "failed"
    assert "uncertainty" in report["error"]
