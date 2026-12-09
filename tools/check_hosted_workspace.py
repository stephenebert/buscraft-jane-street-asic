#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check a fresh single-job hosted build before saving its evidence.

This reads the official tools' working files, not downloaded Actions artifacts.
It binds the packaged circuit to the physical run and requires every expected
precheck and gate test. Raw timing reports are inventoried for human review;
this is not a complete timing-coverage or manufactured-silicon qualification.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.check_physical_reports import check_reports, CORNER_ZERO_COUNTS, CORNER_NONNEGATIVE_SLACKS
from tools.check_routing_evidence import CHECKS
from tools.check_routing_submission import RTL, TOP

CORNERS = ['nom_fast_1p32V_m40C', 'nom_slow_1p08V_125C', 'nom_typ_1p20V_25C']
PDK_REVISION = '2bbec755dc67ca3db0261c3d6163e15735d66710'
GATE_TESTS = {
    'both_engines_reach_upper_half_and_final_word',
    'stopped_clock_reset_invalidates_both_programs',
    'peer_loading_pause_and_fault_do_not_change_running_trace',
    'routes_permissions_and_conflict_preserve_peer',
    'stopped_clock_reset_restores_default_routes',
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def regular(path):
    require(path.is_file() and not path.is_symlink(), f'Missing or linked input: {path}')
    return path


def read(path):
    return json.loads(regular(path).read_text())


def sha(path):
    digest = hashlib.sha256()
    with regular(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def record(path, root):
    return {'path': str(path.relative_to(root)), 'bytes': path.stat().st_size, 'sha256': sha(path)}


def xml_cases(path, expected):
    """Reject incomplete runs, duplicated cases, skips and recorded retries."""
    tree = ET.parse(regular(path)).getroot()
    require(tree.tag in ('testsuite', 'testsuites'), f'{path}: expected JUnit XML')
    cases = list(tree.iter('testcase'))
    names = [case.get('name') for case in cases]
    require(len(names) == len(expected) and set(names) == set(expected),
            f'{path}: expected {sorted(expected)}, observed {names}')
    for node in tree.iter():
        tag = node.tag.lower()
        require(tag not in ('error', 'failure', 'skipped', 'disabled')
                and 'rerun' not in tag and 'flaky' not in tag,
                f'{path}: contains {node.tag}')
        if node.tag in ('testsuite', 'testsuites'):
            for key in ('failures', 'errors', 'skipped', 'disabled'):
                require(int(node.get(key, '0')) == 0, f'{path}: nonzero {key} count')
            if node.get('tests') is not None:
                require(int(node.get('tests')) == len(list(node.iter('testcase'))),
                        f'{path}: declared test count differs from cases')
        if node.tag == 'testcase':
            require(node.get('status', '').lower() not in ('disabled', 'skipped', 'notrun', 'failed', 'error'),
                    f'{path}: case did not pass: {node.attrib}')
    return names


def audit(root, expected_sha):
    root = Path(root).resolve()
    run = root / 'runs/wokwi'
    package = root / 'tt_submission'
    result = {
        'schema': 'hosted-workspace-audit-v1', 'status': 'failed',
        'expected_head_sha': expected_sha, 'hardware_profile': 'flex-v3',
        'checks': {}, 'errors': [],
        'limits': [
            'Reports are checked in the same job; workflow success is checked separately.',
            'Functional gate tests have no SDF delays; no board or silicon measurements exist.',
            'Raw timing files are retained for human review; this is not exhaustive timing coverage.',
            'JUnit exposes recorded retries only; the workflow must also prohibit unrecorded retries.',
        ],
    }

    def section(name, work):
        try:
            result['checks'][name] = work()
        except (OSError, UnicodeError, ValueError, KeyError, TypeError, AttributeError, ET.ParseError) as error:
            result['errors'].append(f'{name}: {error}')

    def binding():
        require(isinstance(expected_sha, str) and re.fullmatch('[0-9a-f]{40}', expected_sha),
                'Expected commit must be a full lowercase Git SHA')
        resolved = read(run / 'resolved.json')
        require(resolved['DESIGN_NAME'] == TOP and resolved['PDK'] == 'ihp-sg13cmos5l', 'Wrong top or PDK')
        require(resolved['CLOCK_PERIOD'] == 50, 'Clock period differs from 50 ns')
        area = resolved['DIE_AREA']
        if isinstance(area, str):
            area = [float(value) for value in area.split()]
        require(area == [0, 0, 1289.28, 710.64], 'Wrong 6x4 die geometry')
        require(Path(resolved['FP_DEF_TEMPLATE']).name == 'tt_block_6x4_pgvdd.def', 'Wrong floorplan template')
        require(resolved['STA_CORNERS'] == CORNERS, 'Wrong STA corner set')
        require(resolved['meta']['librelane_version'] == '3.1.0.dev3', 'Wrong physical-flow version')
        require([Path(value).name for value in resolved['VERILOG_FILES']] == list(RTL), 'Wrong source list')
        sources = {}
        for (name, expected), used in zip(RTL.items(), resolved['VERILOG_FILES']):
            path = root / 'src' / name
            require(sha(path) == expected, 'Qualified RTL differs: ' + name)
            require(Path(used).resolve() == path.resolve() and sha(Path(used)) == expected,
                    'Resolved source differs from this checkout: ' + name)
            sources[name] = record(path, root)
        info = read(root / 'info.yaml')['project']
        require(info['top_module'] == TOP and info['source_files'] == list(RTL), 'Wrong metadata top/sources')
        require(info['clock_hz'] == 20000000 and info['tiles'] == '6x4', 'Wrong metadata clock/tiles')
        commit = read(run / 'final/commit_id.json')
        require(commit['commit'] == expected_sha, 'Physical run commit differs')
        require(read(package / 'commit_id.json') == commit, 'Packaged commit metadata differs')
        require(read(package / 'resolved.json') == resolved, 'Packaged resolved settings differ')
        pdk = read(run / 'pdk.json')
        require(pdk == read(package / 'pdk.json'), 'Packaged PDK metadata differs')
        require(pdk['PDK'] == 'ihp-sg13cmos5l' and pdk['PDK_VERSION'] == PDK_REVISION
                and pdk['FLOW_VERSION'] == '3.1.0.dev3', 'Wrong PDK/flow revision')
        return {'head_sha': expected_sha, 'top': TOP, 'tiles': '6x4', 'clock_period_ns': 50,
                'sources': sources, 'inputs': [record(path, root) for path in (
                    root / 'info.yaml', run / 'resolved.json', run / 'pdk.json', run / 'final/commit_id.json')]}

    def physical():
        resolved, metrics = read(run / 'resolved.json'), read(run / 'final/metrics.json')
        require(resolved['STA_CORNERS'] == CORNERS, 'Wrong STA corner set')
        errors = check_reports(metrics, resolved)
        require(not errors, '; '.join(errors))
        return {'strict_checks': 28, 'corners': CORNERS, 'metrics': record(run / 'final/metrics.json', root),
                'slack_ns': {corner: {name: metrics[name + '__corner:' + corner]
                                     for name in CORNER_NONNEGATIVE_SLACKS} for corner in CORNERS}}

    def exports():
        pairs = [(run / f'final/gds/{TOP}.gds', package / f'{TOP}.gds'),
                 (run / f'final/nl/{TOP}.nl.v', package / f'{TOP}.v'),
                 (run / f'final/lef/{TOP}.lef', package / f'{TOP}.lef')]
        spefs = sorted((run / 'final/spef').glob('*/*.spef'))
        require([path.name for path in spefs] == [f'{TOP}.nom.spef'], 'Expected the nominal extracted SPEF')
        require(sorted(path.name for path in package.glob('*.spef')) == [path.name for path in spefs],
                'Packaged SPEF set differs')
        pairs.extend((path, package / path.name) for path in spefs)
        identities = []
        for original, copied in pairs:
            require(sha(original) == sha(copied), 'Packaged bytes differ: ' + copied.name)
            identities.append({'final': record(original, root), 'packaged': record(copied, root)})
        require(sha(root / 'test/gate_level_netlist.v') == sha(package / f'{TOP}.v'),
                'Gate tests used a different netlist')
        return {'identities': identities, 'gate_input': record(root / 'test/gate_level_netlist.v', root)}

    def timing():
        directories = sorted(run.glob('*-openroad-stapostpnr'))
        require(len(directories) == 1, 'Expected one final post-route STA directory')
        metrics = read(run / 'final/metrics.json')
        coverage = {}
        for corner in CORNERS:
            directory = directories[0] / corner
            paths = [directory / name for name in ('sta.log', 'checks.rpt', 'unpropagated.rpt',
                                                   'filter_unannotated_metrics.json')]
            for path in paths:
                regular(path)
            log = paths[0].read_text()
            observed = {key: float(value) for key, value in
                        re.findall(r'^%OL_METRIC_[IF] (\S+) (\S+)$', log, re.M)}
            filtered = read(paths[3])
            for name in (*CORNER_ZERO_COUNTS, *CORNER_NONNEGATIVE_SLACKS):
                key = name + '__corner:' + corner
                source = filtered if name == 'timing__unannotated_net_filtered__count' else observed
                require(key in source and source[key] == metrics[key], 'Raw timing differs: ' + key)
            require(not paths[2].read_text().strip(), 'Unpropagated clocks: ' + corner)
            reports = sorted(path for path in directory.iterdir() if path.suffix in ('.rpt', '.log', '.json'))
            coverage[corner] = {'files': [record(path, root) for path in reports],
                                'raw_unannotated_drivers': re.findall(r'Found (\d+) unannotated drivers\.', log),
                                'partially_unannotated_drivers': re.findall(r'Found (\d+) partially unannotated drivers\.', log),
                                'human_coverage_review_required': True}
        return coverage

    def tests(path, expected):
        return {'cases': xml_cases(path, expected), 'xml': record(path, root)}

    for name, work in [('source_and_settings', binding), ('physical_metrics', physical),
                       ('packaged_identities', exports), ('raw_timing', timing),
                       ('official_prechecks', lambda: tests(root / 'tt/precheck/reports/results.xml', CHECKS)),
                       ('functional_gate_tests', lambda: tests(root / 'test/results.xml', GATE_TESTS))]:
        section(name, work)
    result['status'] = 'passed' if not result['errors'] else 'failed'
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--expected-sha', default=os.environ.get('GITHUB_SHA'))
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.root, args.expected_sha)
    text = json.dumps(result, indent=2, sort_keys=True) + '\n'
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(text)
    print(text, end='')
    return 0 if result['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
