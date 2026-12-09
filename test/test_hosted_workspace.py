"""Negative controls for accepting complete same-job physical evidence."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest

from tools import check_hosted_workspace as checker
from tools.check_physical_reports import AGGREGATE_ZERO_COUNTS
from historical_rtl_fixture import routing20_source

ROOT = Path(__file__).resolve().parents[1]
SHA = 'a' * 40


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


def xml(path, names):
    path.parent.mkdir(parents=True, exist_ok=True)
    suite = ET.Element('testsuite', tests=str(len(names)), failures='0', errors='0', skipped='0')
    for name in sorted(names):
        ET.SubElement(suite, 'testcase', name=name)
    ET.ElementTree(suite).write(path)


@pytest.fixture
def workspace(tmp_path):
    run = tmp_path / 'runs/wokwi'
    package = tmp_path / 'tt_submission'
    (tmp_path / 'src').mkdir()
    for name in checker.RTL:
        # This checker accepts the historical 20 MHz hosted run only.
        source = routing20_source(name)
        shutil.copyfile(source, tmp_path / 'src' / name)
    resolved = {
        'DESIGN_NAME': checker.TOP, 'PDK': 'ihp-sg13cmos5l', 'CLOCK_PERIOD': 50,
        'DIE_AREA': [0, 0, 1289.28, 710.64], 'FP_DEF_TEMPLATE': '/pdk/tt_block_6x4_pgvdd.def',
        'STA_CORNERS': checker.CORNERS,
        'VERILOG_FILES': [str(tmp_path / 'src' / name) for name in checker.RTL],
        'meta': {'librelane_version': '3.1.0.dev3'},
    }
    write_json(run / 'resolved.json', resolved)
    write_json(package / 'resolved.json', resolved)
    write_json(tmp_path / 'info.yaml', {'project': {'top_module': checker.TOP,
               'source_files': list(checker.RTL), 'clock_hz': 20000000, 'tiles': '6x4'}})
    for path in (run / 'final/commit_id.json', package / 'commit_id.json'):
        write_json(path, {'commit': SHA})
    for path in (run / 'pdk.json', package / 'pdk.json'):
        write_json(path, {'PDK': 'ihp-sg13cmos5l', 'PDK_VERSION': checker.PDK_REVISION,
                          'FLOW_VERSION': '3.1.0.dev3'})
    metrics = {key: 0 for key in AGGREGATE_ZERO_COUNTS}
    for corner in checker.CORNERS:
        directory = run / '57-openroad-stapostpnr' / corner
        directory.mkdir(parents=True)
        for name in (*checker.CORNER_ZERO_COUNTS, *checker.CORNER_NONNEGATIVE_SLACKS):
            metrics[name + '__corner:' + corner] = 0
        log = '\n'.join('%OL_METRIC_I ' + key + ' 0' for key in metrics if key.endswith(corner))
        (directory / 'sta.log').write_text(log + '\nFound 12 unannotated drivers.\nFound 0 partially unannotated drivers.\n')
        (directory / 'checks.rpt').write_text('raw report for human review')
        (directory / 'unpropagated.rpt').write_text('')
        write_json(directory / 'filter_unannotated_metrics.json',
                   {'timing__unannotated_net_filtered__count__corner:' + corner: 0})
    write_json(run / 'final/metrics.json', metrics)
    for folder, filename, exported in [('gds', checker.TOP + '.gds', checker.TOP + '.gds'),
                                       ('nl', checker.TOP + '.nl.v', checker.TOP + '.v'),
                                       ('lef', checker.TOP + '.lef', checker.TOP + '.lef'),
                                       ('spef/nom', checker.TOP + '.nom.spef', checker.TOP + '.nom.spef')]:
        path = run / 'final' / folder / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(filename)
        shutil.copyfile(path, package / exported)
    (tmp_path / 'test').mkdir()
    shutil.copyfile(package / (checker.TOP + '.v'), tmp_path / 'test/gate_level_netlist.v')
    xml(tmp_path / 'test/results.xml', checker.GATE_TESTS)
    xml(tmp_path / 'tt/precheck/reports/results.xml', checker.CHECKS)
    return tmp_path


def test_complete_workspace_records_scope_and_identities(workspace):
    report = checker.audit(workspace, SHA)
    assert report['status'] == 'passed', report['errors']
    assert report['checks']['physical_metrics']['strict_checks'] == 28
    assert len(report['checks']['packaged_identities']['identities']) == 4
    assert len(report['checks']['official_prechecks']['cases']) == 9
    assert len(report['checks']['functional_gate_tests']['cases']) == 5
    assert all(item['human_coverage_review_required'] for item in report['checks']['raw_timing'].values())
    assert any('no SDF' in limit for limit in report['limits'])


def test_current_core_cannot_inherit_the_historical_hosted_result(workspace):
    shutil.copyfile(ROOT / 'src/flex_core.v', workspace / 'src/flex_core.v')
    report = checker.audit(workspace, SHA)
    assert report['status'] == 'failed'
    assert any('Qualified RTL differs: flex_core.v' in error for error in report['errors'])


@pytest.mark.parametrize('change', ['clock', 'commit', 'source', 'other_source_path', 'metric',
                                  'package', 'gate_input', 'spef', 'raw_timing', 'missing_corner'])
def test_false_or_incomplete_evidence_fails(workspace, change):
    run = workspace / 'runs/wokwi'
    if change in ('clock', 'other_source_path'):
        path = run / 'resolved.json'
        data = json.loads(path.read_text())
        if change == 'clock':
            data['CLOCK_PERIOD'] = 25
        else:
            data['VERILOG_FILES'][0] = '/another/checkout/src/flex_core.v'
        write_json(path, data)
    elif change == 'commit':
        write_json(run / 'final/commit_id.json', {'commit': 'b' * 40})
    elif change == 'source':
        (workspace / 'src/flex_top.v').write_text('changed RTL')
    elif change == 'metric':
        path = run / 'final/metrics.json'
        data = json.loads(path.read_text()); data['route__drc_errors'] = 1
        write_json(path, data)
    elif change == 'package':
        (workspace / 'tt_submission' / (checker.TOP + '.v')).write_text('different netlist')
    elif change == 'gate_input':
        (workspace / 'test/gate_level_netlist.v').write_text('stale netlist')
    elif change == 'spef':
        (workspace / 'tt_submission' / (checker.TOP + '.nom.spef')).unlink()
    elif change == 'raw_timing':
        path = run / '57-openroad-stapostpnr' / checker.CORNERS[0] / 'sta.log'
        path.write_text(path.read_text().replace('timing__hold__ws__corner:' + checker.CORNERS[0] + ' 0',
                                                'timing__hold__ws__corner:' + checker.CORNERS[0] + ' -1'))
    else:
        shutil.rmtree(run / '57-openroad-stapostpnr' / checker.CORNERS[0])
    report = checker.audit(workspace, SHA)
    assert report['status'] == 'failed' and report['errors']


@pytest.mark.parametrize('change', ['failure', 'error', 'skipped', 'disabled', 'flakyFailure',
                                  'rerunFailure', 'count', 'missing', 'duplicate', 'notrun', 'truncated'])
def test_xml_rejects_failed_skipped_partial_and_retried_cases(tmp_path, change):
    path = tmp_path / 'results.xml'
    xml(path, checker.GATE_TESTS)
    tree = ET.parse(path)
    suite, first = tree.getroot(), tree.getroot()[0]
    if change == 'count':
        suite.set('errors', '1')
    elif change == 'missing':
        suite.remove(first)
    elif change == 'duplicate':
        suite[1].set('name', first.get('name'))
    elif change == 'notrun':
        first.set('status', 'notrun')
    elif change == 'truncated':
        path.write_text('<testsuite>')
    else:
        ET.SubElement(first, change)
    if change != 'truncated':
        tree.write(path)
    with pytest.raises((ValueError, ET.ParseError)):
        checker.xml_cases(path, checker.GATE_TESTS)


def test_cli_writes_machine_readable_failure_with_missing_dependencies(tmp_path):
    output = tmp_path / 'receipt.json'
    command = [sys.executable, str(ROOT / 'tools/check_hosted_workspace.py'), '--root', str(tmp_path),
               '--expected-sha', SHA, '--output', str(output)]
    result = subprocess.run(command, capture_output=True, text=True)
    assert result.returncode == 1
    report = json.loads(output.read_text())
    assert report['status'] == 'failed' and len(report['errors']) == 6
    assert json.loads(result.stdout) == report
