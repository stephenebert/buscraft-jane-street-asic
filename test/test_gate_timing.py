"""Failure controls for mapped-replay evidence; no EDA process is launched."""

import copy
import json
import xml.etree.ElementTree as ET

import pytest

from tools.check_gate_timing import ROOT, backend, check_evidence, gate_sources
from tools.check_program_timing import analyze


@pytest.fixture
def evidence(tmp_path):
    contract = json.loads((ROOT / "examples/timing/spi_original.json").read_text())
    contract["commands"] = [1]
    _, bundle = analyze(contract)
    _, module, suite = backend(bundle["protocol"])
    xml, metrics = tmp_path / "results.xml", tmp_path / "metrics.json"
    tree = ET.Element("testsuite", tests="1", failures="0", errors="0", skipped="0")
    ET.SubElement(tree, "testcase", name=suite, classname=module)
    observed = dict(suite=suite, status="passed", mismatches=[], core_period_ns=50,
                    units_per_core_period=16,
                    cases=[dict(id=case["id"], **copy.deepcopy(case["expected"])) for case in bundle["cases"]])
    ET.ElementTree(tree).write(xml)
    metrics.write_text(json.dumps(observed))
    return bundle, xml, metrics, observed


def test_valid_gate_observations_reproduce_counterexample(evidence):
    bundle, xml, metrics, _ = evidence
    result = check_evidence(bundle, xml, metrics)
    assert result["cases"] == len(bundle["cases"])
    assert result["counterexamples_reproduced"] > 0


@pytest.mark.parametrize("change", ["missing_case", "duplicate_case", "wrong_id", "wrong_value",
                                    "bool_for_number", "int_for_bool", "missing_field",
                                    "wrong_clock", "wrong_units", "bad_status", "mismatch", "exception"])
def test_misreported_metrics_are_rejected(evidence, change):
    bundle, xml, metrics, observed = evidence
    first = observed["cases"][0]
    if change == "missing_case":
        observed["cases"].pop()
    elif change == "duplicate_case":
        observed["cases"].append(copy.deepcopy(first))
    elif change == "wrong_id":
        first["id"] = "wrong"
    elif change == "wrong_value":
        first["response"] ^= 1
    elif change == "bool_for_number":
        first["response"] = bool(first["response"])
    elif change == "int_for_bool":
        first["fault"] = int(first["fault"])
    elif change == "missing_field":
        del first["command_readback"]
    elif change == "wrong_clock":
        observed["core_period_ns"] = 100
    elif change == "wrong_units":
        observed["units_per_core_period"] = 16.0
    elif change == "bad_status":
        observed["status"] = "incomplete"
    elif change == "mismatch":
        observed["mismatches"] = [{"id": first["id"]}]
    elif change == "exception":
        observed["exception"] = "unfinished replay"
    metrics.write_text(json.dumps(observed))
    with pytest.raises(ValueError):
        check_evidence(bundle, xml, metrics)


@pytest.mark.parametrize("change", ["failure", "error", "skipped", "name", "classname", "count", "empty"])
def test_misreported_xml_is_rejected(evidence, change):
    bundle, xml, metrics, _ = evidence
    tree = ET.parse(xml)
    test = next(tree.iter("testcase"))
    if change in ("failure", "error", "skipped"):
        ET.SubElement(test, change)
    elif change in ("name", "classname"):
        test.set(change, "wrong")
    elif change == "count":
        tree.getroot().set("tests", "2")
    else:
        tree.getroot().remove(test)
    tree.write(xml)
    with pytest.raises(ValueError):
        check_evidence(bundle, xml, metrics)


@pytest.mark.parametrize("which", ["xml", "metrics"])
def test_missing_evidence_is_rejected(evidence, which):
    bundle, xml, metrics, _ = evidence
    (xml if which == "xml" else metrics).unlink()
    with pytest.raises(OSError):
        check_evidence(bundle, xml, metrics)


def test_gate_sources_require_both_libraries_and_exclude_behavioral_rtl(tmp_path):
    netlist = tmp_path / "mapped.v"
    netlist.write_text("module mapped; endmodule\n")
    with pytest.raises(ValueError, match="no Verilog models"):
        gate_sources(netlist, tmp_path)
    models = []
    for library in ("sg13cmos5l_stdcell", "sg13cmos5l_io"):
        model = tmp_path / "ihp-sg13cmos5l/libs.ref" / library / "verilog/cells.v"
        model.parent.mkdir(parents=True)
        model.write_text("module cell; endmodule\n")
        models.append(model)
    assert gate_sources(netlist, tmp_path) == models + [netlist, ROOT / "test/tb.v"]
    with pytest.raises(ValueError, match="behavioral source"):
        gate_sources(ROOT / "src/project.v", tmp_path)
