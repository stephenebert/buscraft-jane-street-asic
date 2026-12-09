#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Summarize one bounded hosted software and functional RTL run from its files."""
import argparse
from datetime import datetime, timezone
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path, PurePosixPath
import platform
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.check_hosted_workspace import xml_cases
from tools.check_rtl_test_results import SUITES

MANIFEST = 'tools/hosted_smoke_modules.txt'
WORKFLOW = '.github/workflows/hosted-smoke.yaml'
BOUNDARIES = {
    'wait_4095_has_exact_public_pin_interval',
    'limit_zero_clears_an_active_watchdog',
    'skipne_at_127_faults_without_wrapping',
    'unwritten_final_word_faults_and_releases_outputs',
    'rejected_paused_word_write_preserves_original_instruction',
}
LOADER_CASES = {
    'stop_preserves_program_byte_and_address',
    'clear_invalidates_byte_and_fresh_load_works',
    'address_invalidates_byte',
    'stop_rolls_back_route_shadow_but_retains_argument',
    'clear_preserves_active_route_but_invalidates_argument',
}
LOADER_SOURCES = (
    'src/flex_core.v', 'src/flex_loader.v', 'src/flex_top.v',
    'experiments/loader_contract/testbench.v', 'experiments/loader_contract/run.py',
)
SOURCES = LOADER_SOURCES + (
    'test/requirements.txt', 'test/Makefile', 'test/flex_submission_tb.v',
    'test/test_flex_submission.py', 'test/test_routing_submission.py',
    'test/test_flex_boundaries.py', 'tools/check_hosted_workspace.py',
    'tools/check_rtl_test_results.py', 'tools/summarize_hosted_smoke.py',
    WORKFLOW, MANIFEST,
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def regular(path):
    require(path.is_file() and not any(p.is_symlink() for p in (path, *path.parents)),
            'missing or linked input: ' + str(path))
    return path


def identity(path, base):
    data = regular(path).read_bytes()
    return {'path': str(path.relative_to(base)), 'bytes': len(data),
            'sha256': hashlib.sha256(data).hexdigest()}


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, 'duplicate JSON key: ' + key)
        result[key] = value
    return result


def software_modules(root):
    modules = [line.strip() for line in regular(root / MANIFEST).read_text().splitlines()
               if line.strip() and not line.lstrip().startswith('#')]
    require(modules and len(modules) == len(set(modules)), 'empty or duplicate software module manifest')
    for module in modules:
        path = PurePosixPath(module)
        require(not path.is_absolute() and '..' not in path.parts and str(path) == module
                and path.suffix == '.py', 'invalid software module path: ' + module)
    return modules


def inventory(path, output):
    record = identity(path, output)
    tree = ET.parse(path).getroot()
    cases = list(tree.iter('testcase'))
    record['cases'] = [dict(module=c.get('classname'), name=c.get('name'),
                            status=('failed' if any(c.find(k) is not None for k in ('failure', 'error'))
                                    else 'skipped' if c.find('skipped') is not None else 'passed'))
                       for c in cases]
    return record, tree


def check_software_xml(tree):
    require(tree.tag in ('testsuite', 'testsuites'), 'expected JUnit XML')
    cases = list(tree.iter('testcase'))
    pairs = [(c.get('classname'), c.get('name')) for c in cases]
    require(pairs and all(module and name for module, name in pairs), 'empty or unnamed software cases')
    require(len(pairs) == len(set(pairs)), 'duplicate software case identities')
    for node in tree.iter():
        tag = node.tag.lower()
        require(tag not in ('failure', 'error', 'skipped', 'disabled')
                and 'rerun' not in tag and 'flaky' not in tag, 'nonpassing JUnit entry: ' + node.tag)
        if node.tag in ('testsuite', 'testsuites'):
            for key in ('failures', 'errors', 'skipped', 'disabled'):
                require(int(node.get(key, '0')) == 0, 'nonzero ' + key + ' count')
            if node.get('tests') is not None:
                require(int(node.get('tests')) == len(list(node.iter('testcase'))), 'declared test count differs')
        if node.tag == 'testcase':
            require(node.get('status', '').lower() not in ('disabled', 'skipped', 'notrun', 'failed', 'error'),
                    'case did not pass: ' + str(node.attrib))
    return pairs


def runtime():
    packages = {}
    for package in ('cocotb', 'pytest', 'pyserial'):
        try:
            packages[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            packages[package] = None
    commands = {}
    for command in ('iverilog', 'vvp'):
        try:
            result = subprocess.run([command, '-V'], text=True, capture_output=True, timeout=5)
            commands[command] = {'exit_code': result.returncode,
                                 'version': next((s for s in (result.stdout + result.stderr).splitlines()
                                                  if 'Icarus' in s), None)}
        except (OSError, subprocess.TimeoutExpired) as error:
            commands[command] = {'unavailable': str(error)}
    return {'python': sys.version, 'executable': sys.executable, 'platform': platform.platform(),
            'packages': packages, 'tools': commands, 'python_optimize': sys.flags.optimize}


def summarize(root, output):
    root, output = root.resolve(), output.resolve()
    report = {'schema': 'buscraft-hosted-smoke-v1', 'status': 'failed',
              'created_at_utc': datetime.now(timezone.utc).isoformat(), 'source_head': None,
              'github': {key: os.environ.get('GITHUB_' + key.upper()) for key in
                         ('repository', 'sha', 'run_id', 'run_attempt')},
              'runtime': runtime(), 'sources': {}, 'software': {}, 'rtl': {}, 'loader_contract': {},
              'errors': [], 'limits': [
                  'Bounded software checks and functional RTL only; not the complete software suite.',
                  'No full Linux, routed gates, SDF, physical design, board or silicon execution.',
                  'This summary does not retain waveforms; artifact-free runs retain the printed receipt in job logs.',
              ]}
    def section(label, operation):
        try:
            return operation()
        except (OSError, ValueError, KeyError, TypeError, ET.ParseError, subprocess.SubprocessError) as error:
            report['errors'].append(label + ': ' + str(error))
            return None

    def head():
        value = subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD'],
                                        text=True, stderr=subprocess.PIPE).strip()
        require(len(value) == 40 and all(c in '0123456789abcdef' for c in value), 'invalid Git HEAD')
        report['source_head'] = value
        if report['github']['sha']:
            require(value == report['github']['sha'], 'checkout HEAD differs from GITHUB_SHA')
    section('source HEAD', head)
    if sys.flags.optimize:
        report['errors'].append('Python optimization disables test assertions')
    modules = section('software manifest', lambda: software_modules(root)) or []
    report['software_modules'] = modules
    for name in sorted(set(SOURCES) | set(modules)):
        def bind(name=name):
            record = identity(root / name, root)
            report['sources'][name] = record
            committed = subprocess.check_output(['git', '-C', str(root), 'show', 'HEAD:' + name], stderr=subprocess.PIPE)
            require(hashlib.sha256(committed).hexdigest() == record['sha256'], 'working source differs from HEAD')
        section('source ' + name, bind)

    expected_files = {name.replace('/', '__').removesuffix('.py') + '.xml': name for name in modules}
    if len(expected_files) != len(modules):
        report['errors'].append('software module paths map to duplicate XML filenames')
    found = {str(p.relative_to(output / 'software')) for p in (output / 'software').rglob('*.xml')}
    if set(expected_files) != found:
        report['errors'].append('software XML inventory differs: missing=' + str(sorted(set(expected_files) - found))
                                + ', unexpected=' + str(sorted(found - set(expected_files))))
    seen_pairs = set()
    for filename, module in expected_files.items():
        def software(filename=filename, module=module):
            path = output / 'software' / filename
            report['software'][module] = identity(path, output)
            record, tree = inventory(path, output)
            report['software'][module] = record
            pairs = check_software_xml(tree)
            require(not (seen_pairs & set(pairs)), 'duplicate identities across software modules')
            seen_pairs.update(pairs)
        section('software ' + module, software)

    rtl = {'current-top': {(module, name) for module, names in SUITES['flex-v3'].items() for name in names},
           'boundaries': {('test_flex_boundaries', name) for name in BOUNDARIES}}
    for suite, expected in rtl.items():
        def check(suite=suite, expected=expected):
            path = output / suite / 'results.xml'
            report['rtl'][suite] = identity(path, output)
            record, tree = inventory(path, output)
            report['rtl'][suite] = record
            xml_cases(path, {name for _, name in expected})
            observed = {(c.get('classname'), c.get('name')) for c in tree.iter('testcase')}
            require(observed == expected, 'RTL module/name identities differ')
        section('RTL ' + suite, check)

    def loader():
        path = output / 'loader-contract/result.json'
        record = identity(path, output)
        report['loader_contract'] = record
        result = json.loads(path.read_text(), object_pairs_hook=unique_object)
        record['result'] = result
        require(result['schema'] == 'loader-contract-v1' and result['status'] == 'passed', 'loader did not pass')
        cases = result['cases']
        require(isinstance(cases, list) and len(cases) == 10, 'loader case count differs')
        require(all(isinstance(case, dict) and set(case) == {'engine', 'case'}
                    and type(case['engine']) is int for case in cases), 'invalid loader case identity')
        observed = [(case['engine'], case['case']) for case in cases]
        expected = {(engine, name) for engine in (0, 1) for name in LOADER_CASES}
        require(len(set(observed)) == 10 and set(observed) == expected, 'loader case identities differ')
        require(set(result['source_sha256']) == set(LOADER_SOURCES), 'loader source inventory differs')
        for name, digest in result['source_sha256'].items():
            require(identity(root / name, root)['sha256'] == digest, 'loader source differs: ' + name)
    section('loader contract', loader)
    loader_result = report['loader_contract'].get('result')
    loader_cases = loader_result.get('cases') if isinstance(loader_result, dict) else None
    report['totals'] = {'software_modules': len(report['software']),
                        'software_cases': sum(len(r.get('cases', [])) for r in report['software'].values()),
                        'rtl_cases': sum(len(r.get('cases', [])) for r in report['rtl'].values()),
                        'loader_cases': len(loader_cases) if isinstance(loader_cases, list) else 0}
    if not report['errors']:
        report['status'] = 'passed'
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    report = summarize(args.root, args.output)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / 'summary.json').write_text(json.dumps(report, indent=2) + '\n')
    print('BUSCRAFT_SMOKE_RESULT_BEGIN')
    print(json.dumps(report, separators=(',', ':')))
    print('BUSCRAFT_SMOKE_RESULT_END')
    return 0 if report['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
