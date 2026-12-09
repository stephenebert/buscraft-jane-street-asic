#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Bind current qualified source bytes to the saved study, without backdating capture."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.check_routing_submission import verify as verify_submission
from tools.check_routing_evidence import QUALIFICATION
from derive import sha
from run import check

SOURCE_FILES = ('src/flex_core.v', 'src/flex_loader.v', 'src/flex_top.v',
                'src/config.json', 'info.yaml')
CHECKER_FILES = ('tools/check_routing_submission.py', 'tools/check_routing_evidence.py',
                 'tools/check_flex_submission.py', 'tools/check_physical_reports.py')


def git_bytes(root, revision, name):
    check(re.fullmatch(r'[0-9a-f]{40}', revision) is not None, 'Invalid recorded Git revision')
    result = subprocess.run(['git', '-C', str(root), 'show', revision + ':' + name],
                            capture_output=True, timeout=30)
    check(result.returncode == 0,
          'Required local Git source object is missing: ' + revision + ':' + name
          + '. Use a full-history checkout; no network operation was attempted.')
    return result.stdout


def normalized_config(data):
    value = json.loads(data)
    value.pop('//', None)
    return value


def verify_binding(root, plan, reference):
    root = Path(root).resolve()
    qualified = verify_submission(root)
    qualification = json.loads((root / QUALIFICATION).read_text())
    hashes = {name: sha(root / name) for name in SOURCE_FILES}
    baseline = plan['baseline_commit']
    source = plan['source_commit']
    git_hashes = {}
    for revision in (baseline, source):
        files = {}
        for name in SOURCE_FILES:
            data = git_bytes(root, revision, name)
            current = (root / name).read_bytes()
            equal = (normalized_config(data) == normalized_config(current)
                     if name == 'src/config.json' else data == current)
            check(equal, 'Current source differs from recorded revision: ' + revision + ':' + name)
            files[name] = {'sha256': hashlib.sha256(data).hexdigest(),
                           'matches_current_bytes': data == current,
                           'matches_current_settings': equal}
        git_hashes[revision] = files
    config = json.loads((root / 'src/config.json').read_text())
    metadata = json.loads((root / 'info.yaml').read_text())
    period = config['CLOCK_PERIOD']
    clock_hz = metadata['project']['clock_hz']
    check(period == plan['clock_period_ns'] == qualification['constraints']['clock_period_ns'],
          'Study clock differs from the qualified configuration')
    check(clock_hz * period == 1e9, 'Clock frequency and period disagree')
    netlist = sha(reference / 'input/design.nl.v')
    spef = sha(reference / 'input/design.nom.spef')
    check(netlist == qualification['exports']['nl']['sha256'], 'Study netlist is not the qualified export')
    spef_records = [item['sha256'] for name, item in qualification['evidence'].items()
                    if '/final/spef/nom/' in name and name.endswith('.nom.spef')]
    check(spef_records == [spef], 'Study parasitics are not the qualified nominal export')
    return {'schema': 'io-timing-source-binding-v1', 'status': 'verified',
            'baseline_commit': baseline, 'recorded_study_source_commit': source,
            'current_source_sha256': hashes, 'git_source_objects': git_hashes,
            'qualified_submission': qualified, 'clock_period_ns': period,
            'supported_release_clock_hz': clock_hz,
            'qualified_netlist_sha256': netlist, 'qualified_nominal_spef_sha256': spef,
            'checker_sha256': {name: sha(root / name) for name in CHECKER_FILES},
            'scope': 'Current checkout and local Git objects checked against retained qualification; '
                     'the historical I/O packet did not capture production RTL/config bytes. '
                     'This follow-up does not claim those bytes were captured during the original run.'}
