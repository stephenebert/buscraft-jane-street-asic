"""Keep simulator failures separate from observations and defect detections."""
import json
from pathlib import Path
import subprocess

import pytest

from tools import check_current_core_mutations as runner


def write_xml(case, count, failure=None, kind='AssertionError'):
    rows = []
    for index in range(count):
        detail = '<failure error_type="%s" />' % kind if index == failure else ''
        rows.append('<testcase name="case_%d">%s</testcase>' % (index, detail))
    raw = '<testsuites><testsuite>' + ''.join(rows) + '</testsuite></testsuites>'
    (case / 'results.xml').write_text(raw)
    return raw


@pytest.mark.parametrize('returncode,log,expected', [
    (0, '', True), (2, '', False), (-11, '', False),
    (2, 'Segmentation fault (core dumped)', False),
])
def test_complete_baseline_requires_successful_process(tmp_path, returncode, log, expected):
    raw = write_xml(tmp_path, 13)
    result = runner.summarize_case(tmp_path, 'baseline', None, returncode, log)
    assert result['passed'] is expected
    assert result['test_count'] == 13
    assert (tmp_path / 'results.xml').read_text() == raw
    assert json.loads((tmp_path / 'case-result.json').read_text()) == result


@pytest.mark.parametrize('returncode,log,kind,expected', [
    (2, '', 'AssertionError', True),
    (0, '', 'AssertionError', False),
    (1, '', 'AssertionError', False),
    (2, 'Segmentation fault (core dumped)', 'AssertionError', False),
    (2, '', 'RuntimeError', False),
])
def test_mutant_needs_named_assertion_and_normal_make_failure(tmp_path, returncode, log, kind, expected):
    write_xml(tmp_path, 9, failure=4, kind=kind)
    result = runner.summarize_case(tmp_path, 'mutant', {'test': 'case_4'}, returncode, log)
    assert result['passed'] is expected
    assert result['test_count'] == 9


@pytest.mark.parametrize('kind', ['missing', 'malformed', 'incomplete', 'duplicate', 'wrong_assertion'])
def test_incomplete_or_unrelated_results_are_preserved_and_rejected(tmp_path, kind):
    if kind == 'malformed':
        (tmp_path / 'results.xml').write_text('<testsuites>broken')
    elif kind == 'incomplete':
        write_xml(tmp_path, 8, failure=4)
    elif kind == 'duplicate':
        write_xml(tmp_path, 9, failure=4)
        p = tmp_path / 'results.xml'
        p.write_text(p.read_text().replace('case_8', 'case_7'))
    elif kind == 'wrong_assertion':
        write_xml(tmp_path, 9, failure=3)
    xml = tmp_path / 'results.xml'
    before = xml.read_bytes() if xml.exists() else None
    result = runner.summarize_case(tmp_path, 'mutant', {'test': 'case_4'}, 2, '')
    assert not result['passed']
    assert (xml.read_bytes() if xml.exists() else None) == before
    assert (tmp_path / 'case-result.json').is_file()


@pytest.mark.parametrize('failure', ['timeout', 'launch'])
def test_execution_failure_retains_partial_output_and_xml(tmp_path, monkeypatch, failure):
    def failed_run(command, **kwargs):
        case = Path(command[3])
        write_xml(case, 13)
        if failure == 'timeout':
            raise subprocess.TimeoutExpired(command, 180, output=b'partial stdout\n', stderr=b'partial stderr\n')
        raise FileNotFoundError('make unavailable')
    monkeypatch.setattr(runner.subprocess, 'run', failed_run)
    result = runner.run_case(tmp_path, 'baseline', None, Path('/unused/bin/iverilog'))
    assert not result['passed'] and result['test_count'] == 13
    assert result['infrastructure_errors']
    log = (tmp_path / 'baseline/run.log').read_text()
    assert ('partial stdout\npartial stderr\n' if failure == 'timeout' else 'make unavailable') in log
    assert (tmp_path / 'baseline/results.xml').is_file()


def test_main_writes_failed_receipt_when_xml_is_malformed(tmp_path, monkeypatch):
    def malformed_run(command, **kwargs):
        case = Path(command[3])
        (case / 'results.xml').write_text('<testsuites>partial')
        return subprocess.CompletedProcess(command, 2, 'partial output\n', 'simulator error\n')
    monkeypatch.setattr(runner.subprocess, 'run', malformed_run)
    output = tmp_path / 'run'
    assert runner.main(['--output', str(output), '--iverilog', '/unused/bin/iverilog']) == 1
    report = json.loads((output / 'report.json').read_text())
    assert not report['passed']
    assert report['production_sources_unchanged']
    assert len(report['cases']) == 1
    assert 'invalid results.xml' in report['cases'][0]['infrastructure_errors'][0]
    assert (output / 'baseline/run.log').read_text() == 'partial output\nsimulator error\n'
