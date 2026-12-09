"""The CI result gate must reject incomplete or unsuccessful full suites."""
import ast
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest

from tools.check_rtl_test_results import SUITES, check

ROOT = Path(__file__).resolve().parents[1]


def result_xml(path, profile):
    suite = ET.Element('testsuite', failures='0', errors='0', skipped='0')
    for module, names in SUITES[profile].items():
        for name in sorted(names):
            ET.SubElement(suite, 'testcase', classname=module, name=name)
    suite.set('tests', str(len(suite)))
    ET.ElementTree(suite).write(path)
    return suite


@pytest.mark.parametrize('profile,count', [('flex-quad-wide-v1', 6), ('flex-quad-512', 6), ('flex-sram-512', 6), ('flex-v3', 6), ('legacy-v1', 15)])
def test_complete_suite_passes_and_manifest_matches_source(tmp_path, profile, count):
    path = tmp_path / 'results.xml'
    result_xml(path, profile)
    assert check(path, profile) == count
    for module, expected in SUITES[profile].items():
        tree = ast.parse((ROOT / 'test' / (module + '.py')).read_text())
        observed = {node.name for node in tree.body if isinstance(node, ast.AsyncFunctionDef)
                    and any(isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute)
                            and isinstance(dec.func.value, ast.Name)
                            and dec.func.value.id == 'cocotb' and dec.func.attr == 'test'
                            for dec in node.decorator_list)}
        assert observed == expected, 'Update the result manifest when adding/removing full-suite tests'


@pytest.mark.parametrize('profile', SUITES)
@pytest.mark.parametrize('damage', [
    'empty', 'missing', 'duplicate', 'unknown', 'module', 'failure', 'error',
    'skipped', 'disabled', 'flakyFailure', 'rerunFailure', 'notrun',
    'failure_count', 'error_count', 'skip_count', 'disabled_count', 'test_count',
    'invalid_count', 'truncated', 'wrong_root', 'missing_file',
])
def test_unsuccessful_or_incomplete_suite_fails(tmp_path, profile, damage):
    path = tmp_path / 'results.xml'
    suite = result_xml(path, profile)
    first = suite[0]
    if damage == 'empty':
        suite.clear()
    elif damage == 'missing':
        suite.remove(first)
    elif damage == 'duplicate':
        suite[1].attrib.update(first.attrib)
    elif damage == 'unknown':
        first.set('name', 'unexpected_test')
    elif damage == 'module':
        first.set('classname', 'another_module')
    elif damage == 'notrun':
        first.set('status', 'notrun')
    elif damage.endswith('_count'):
        key = {'failure_count': 'failures', 'error_count': 'errors',
               'skip_count': 'skipped', 'disabled_count': 'disabled',
               'test_count': 'tests', 'invalid_count': 'tests'}[damage]
        suite.set(key, 'nonsense' if damage == 'invalid_count' else '1')
    elif damage == 'wrong_root':
        suite.tag = 'not_junit'
    elif damage not in ('truncated', 'missing_file'):
        ET.SubElement(first, damage)
    ET.ElementTree(suite).write(path)
    if damage == 'truncated':
        path.write_text('<testsuite>')
    elif damage == 'missing_file':
        path.unlink()
    with pytest.raises((OSError, ValueError, ET.ParseError)):
        check(path, profile)


def test_cli_rejects_empty_report_from_test_working_directory(tmp_path):
    report = tmp_path / 'empty.xml'
    report.write_text('<testsuite tests="0"/>')
    result = subprocess.run([sys.executable, '../tools/check_rtl_test_results.py', str(report),
                             '--profile', 'flex-v3'], cwd=ROOT / 'test', capture_output=True, text=True)
    assert result.returncode == 1
    assert 'FAIL:' in result.stderr
