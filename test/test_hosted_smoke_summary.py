# SPDX-License-Identifier: Apache-2.0
"""Hosted summary must reject incomplete, skipped and misidentified checks."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest

from tools import summarize_hosted_smoke as summary


def write_xml(path, pairs):
    path.parent.mkdir(parents=True, exist_ok=True)
    suite = ET.Element('testsuite', tests=str(len(pairs)), failures='0', errors='0', skipped='0')
    for module, name in pairs:
        ET.SubElement(suite, 'testcase', classname=module, name=name)
    ET.ElementTree(suite).write(path)


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.delenv('GITHUB_SHA', raising=False)
    root = tmp_path / 'checkout'
    root.mkdir()
    for name in summary.SOURCES:
        destination = root / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        original = summary.ROOT / name
        if original.is_file():
            shutil.copyfile(original, destination)
        else:
            destination.write_text('# fixture input\n')
    modules = ['test/test_one.py', 'test/test_two.py']
    (root / summary.MANIFEST).write_text('\n'.join(modules) + '\n')
    for module in modules:
        (root / module).write_text('def test_good(): pass\n')
    subprocess.run(['git', 'init', '-q', str(root)], check=True)
    subprocess.run(['git', '-C', str(root), 'add', '.'], check=True)
    subprocess.run(['git', '-C', str(root), '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                    'commit', '-qm', 'summary fixture'], check=True)
    output = tmp_path / 'output'
    for module in modules:
        write_xml(output / 'software' / (module.replace('/', '__').removesuffix('.py') + '.xml'),
                  [(module.removesuffix('.py').replace('/', '.'), 'test_good')])
    write_xml(output / 'current-top/results.xml',
              [(module, name) for module, names in summary.SUITES['flex-v3'].items() for name in sorted(names)])
    write_xml(output / 'boundaries/results.xml', [('test_flex_boundaries', name) for name in sorted(summary.BOUNDARIES)])
    (output / 'loader-contract').mkdir()
    loader = {'schema': 'loader-contract-v1', 'status': 'passed',
              'cases': [dict(engine=engine, case=name) for engine in (0, 1) for name in sorted(summary.LOADER_CASES)],
              'source_sha256': {name: hashlib.sha256((root / name).read_bytes()).hexdigest()
                                for name in summary.LOADER_SOURCES}}
    (output / 'loader-contract/result.json').write_text(json.dumps(loader))
    return root, output


def test_complete_run_passes(run):
    root, output = run
    report = summary.summarize(root, output)
    assert report['status'] == 'passed', report['errors']
    # Six current-top cases plus the five independent boundary cases.
    assert report['totals'] == {'software_modules': 2, 'software_cases': 2, 'rtl_cases': 11, 'loader_cases': 10}
    assert report['sources'][summary.MANIFEST]['sha256']
    assert report['source_head'] == subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD'], text=True).strip()


@pytest.mark.parametrize('damage', ['missing', 'skipped', 'failure', 'wrong_rtl_module',
                                   'duplicate', 'unexpected_software', 'wrong_loader',
                                   'malformed_loader', 'changed_source', 'malformed_xml'])
def test_incomplete_or_invalid_checks_fail(run, damage):
    root, output = run
    path = output / 'software/test__test_one.xml'
    if damage == 'missing':
        path.unlink()
    elif damage == 'unexpected_software':
        shutil.copyfile(path, output / 'software/extra.xml')
    elif damage in ('wrong_loader', 'malformed_loader'):
        path = output / 'loader-contract/result.json'
        result = json.loads(path.read_text())
        if damage == 'wrong_loader':
            result['cases'][0]['case'] = 'invented_case'
        else:
            result = []
        path.write_text(json.dumps(result))
    elif damage == 'changed_source':
        (root / 'src/flex_core.v').write_text('// altered after checkout\n')
    elif damage == 'malformed_xml':
        path.write_text('<testsuite>')
    else:
        if damage == 'wrong_rtl_module':
            path = output / 'boundaries/results.xml'
        tree = ET.parse(path)
        first = next(tree.getroot().iter('testcase'))
        if damage == 'wrong_rtl_module':
            first.set('classname', 'other_module')
        elif damage == 'duplicate':
            tree.getroot().append(ET.fromstring(ET.tostring(first)))
            tree.getroot().set('tests', '2')
        else:
            ET.SubElement(first, damage)
        tree.write(path)
    report = summary.summarize(root, output)
    assert report['status'] == 'failed'
    assert report['errors']


def test_cli_keeps_failure_receipt_and_returns_one(run):
    root, output = run
    (output / 'boundaries/results.xml').unlink()
    result = subprocess.run([sys.executable, str(summary.ROOT / 'tools/summarize_hosted_smoke.py'),
                             '--root', str(root), '--output', str(output)], text=True, capture_output=True)
    assert result.returncode == 1, result.stderr
    report = json.loads((output / 'summary.json').read_text())
    assert report['status'] == 'failed'
    assert result.stdout.count('BUSCRAFT_SMOKE_RESULT_BEGIN') == 1
    assert result.stdout.count('BUSCRAFT_SMOKE_RESULT_END') == 1
    printed = result.stdout.split('BUSCRAFT_SMOKE_RESULT_BEGIN\n')[1].split('\nBUSCRAFT_SMOKE_RESULT_END')[0]
    assert json.loads(printed) == report
