#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Bind submission RTL, metadata and explicit settings to the qualified circuit.

This is an identity check, not a fresh physical flow. info.yaml uses the JSON
subset of YAML so this offline release check needs only Python's standard library.
The official Tiny Tapeout tools independently parse it as YAML.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
QUALIFIED = 'results/flexibility_evidence/flexibility-physical-05'
TOP = 'tt_um_stephen_ebert_flex'
RTL = {
    'flex_core.v': '8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4',
    'flex_loader.v': '4556dc4d8e4946fca0c967f9bc4947cf2b5b91e08541cda28c7eb6ae585b659c',
    'flex_top.v': '790f28557f54be22a43e61c9b57b1cc773017ed632da00a90fe52e995a6b9495',
}
TT_REVISION = 'f6bf5c587fba4a4a8abd4c0a03234fccfbf6e61e'
ACTION_REVISION = '3412659307918422f3f0727917cf9b499aaca588'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    require(path.is_file() and not path.is_symlink(), 'Missing or linked input: ' + str(path))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def unique_pairs(pairs):
    obj = {}
    for key, value in pairs:
        require(key not in obj, 'Duplicate JSON key: ' + key)
        obj[key] = value
    return obj


def read(path):
    return json.loads(path.read_text(), object_pairs_hook=unique_pairs)


def verify(root=ROOT):
    root = Path(root).resolve()
    # Frozen qualification files are deliberately not rewritten on promotion.
    manifest_path = root / 'results/flexibility_evidence/manifest.json'
    require(sha(manifest_path) == 'd51507f26c15390210ec30518bf549d382f92f80fbb566eed292e0710de7aee7',
            'Qualified physical manifest changed')
    manifest = read(manifest_path)
    for item in manifest['files']:
        name = Path(item['copy'])
        require(not name.is_absolute() and '..' not in name.parts, 'Invalid physical evidence path')
        require(sha(root / name) == item['sha256'], 'Qualified physical evidence changed: ' + str(name))
    source_hashes = {}
    for name, digest in RTL.items():
        for directory in ('src', 'experiments/flexibility/rtl'):
            path = directory + '/' + name
            require(sha(root / path) == digest, 'Submission differs from qualified RTL: ' + path)
            source_hashes[path] = digest

    metadata = read(root / 'info.yaml')
    qualified_metadata = read(root / 'results/flexibility_evidence/flexibility-precheck-04/input/info.yaml')
    project = metadata['project']
    for field in ('language', 'clock_hz', 'tiles', 'top_module', 'source_files'):
        require(project[field] == qualified_metadata['project'][field], 'Submission metadata changed: ' + field)
    require(project['top_module'] == TOP and project['source_files'] == list(RTL), 'Wrong release circuit')
    require(metadata['yaml_version'] == 6 and metadata['pinout'] == qualified_metadata['pinout'],
            'Submission pinout or metadata version differs from prechecked interface')
    require(not project.get('analog_pins') and not project.get('uses_3v3'), 'Unexpected project capabilities')

    current = read(root / 'src/config.json')
    current.pop('//', None)
    qualified = read(root / QUALIFIED / 'input/config.json')
    generated = {'DESIGN_NAME', 'VERILOG_FILES', 'DIE_AREA', 'FP_DEF_TEMPLATE',
                 'VDD_PIN', 'GND_PIN', 'RT_MAX_LAYER'}
    expected = {k: v for k, v in qualified.items() if k not in generated}
    require(current == expected, 'Submission physical settings differ from qualified physical-05 input')
    require(qualified['DESIGN_NAME'] == TOP and qualified['DIE_AREA'] == '0 0 1289.28 710.64'
            and qualified['VERILOG_FILES'] == ['/input/' + n for n in RTL], 'Unexpected qualified geometry/source')
    # Pinned tooling expands these seven settings from metadata and its 6x4 template.
    workflow = (root / '.github/workflows/gds.yaml').read_text()
    # This is a deliberately narrow textual pin check, not a YAML interpreter
    # or proof that GitHub ran the workflow. Comments cannot satisfy a pin.
    active = [line.split('#', 1)[0].strip() for line in workflow.splitlines()]
    for key, value, count in (('tools-ref:', TT_REVISION, 2),
                              ('librelane-version:', '3.1.0.dev3', 1),
                              ('pdk:', 'ihp-sg13cmos5l', 1)):
        require([line for line in active if line.startswith(key)] == [key + ' ' + value] * count,
                'Missing, duplicated or changed active workflow pin: ' + key)
    expected_actions = {'uses: TinyTapeout/tt-gds-action' + suffix + '@' + ACTION_REVISION
                        for suffix in ('', '/precheck', '/gl_test')}
    actions = [line for line in active if line.startswith('uses: TinyTapeout/tt-gds-action')]
    require(len(actions) == 3 and set(actions) == expected_actions,
            'Missing, duplicated or changed active physical workflow action')
    qualification = read(root / QUALIFIED / 'qualification/result.json')
    require(qualification['status'] == 'physical_and_official_precheck_passed'
            and qualification['flow_exit_code'] == qualification['precheck_returncode'] == 0,
            'Physical qualification is incomplete')
    sys.path.insert(0, str(root))
    from tools.check_physical_reports import check_reports
    errors = check_reports(read(root / QUALIFIED / 'flow/candidate/final/metrics.json'),
                           read(root / QUALIFIED / 'flow/candidate/resolved.json'))
    require(not errors, 'Retained final physical metrics fail: ' + '; '.join(errors))
    return dict(schema='flex-submission-binding-v1', status='passed', hardware_profile='flex-v2',
                top_module=TOP, rtl_sha256=source_hashes, source_config_sha256=sha(root / 'src/config.json'),
                metadata_sha256=sha(root / 'info.yaml'), physical_manifest_sha256=sha(manifest_path),
                physical_explicit_settings=len(current), retained_physical_files=len(manifest['files']),
                physical_flow_rerun=False,
                scope='Exact qualified RTL copies, prechecked pin map and explicit physical settings. '
                      'Retained final metrics rechecked; no fresh layout, SDF, board or silicon execution.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args()
    print(json.dumps(verify(args.root), indent=2, sort_keys=True))
