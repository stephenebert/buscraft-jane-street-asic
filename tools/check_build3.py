#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Bind the current 40 MHz build to its retained physical implementation.

This checks source and configuration identity. It neither reruns physical
design nor substitutes for the separately packaged raw-evidence audit.
Historical 20 MHz checks remain in check_routing_submission.py.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.check_flex_submission import ACTION_REVISION, TT_REVISION, read, require, sha

REFERENCE = 'results/buscraft_identity_build_binding.json'
REFERENCE_SHA = '4ac8c1fd143b04596c68c65996c9a46f45c0aeda71c916c5dec5533ca8b24dbc'
TOP = 'tt_um_stephen_ebert_flex'
RTL = {
    'flex_core.v': '99caff2bcd0daf19fc7cf9e64e27409d9a60257445b2ef505e833f1cc7c514e5',
    'flex_loader.v': '6767da25c2a206116e5a3894d1fddc0edfca32e678a60ac2886901ccc2e3e117',
    'flex_top.v': '5b23fa519bdc061b959e2396bd9f692ce8db9b7269a8c497ba1487e496d4192f',
}
GENERATED = {'DESIGN_NAME', 'VERILOG_FILES', 'DIE_AREA', 'FP_DEF_TEMPLATE',
             'VDD_PIN', 'GND_PIN', 'RT_MAX_LAYER'}


def verify(root=ROOT):
    root = Path(root).resolve()
    require(sha(root / REFERENCE) == REFERENCE_SHA, 'Qualified build reference changed')
    reference = read(root / REFERENCE)
    documents = {}
    for role in ('physical_record', 'physical_manifest'):
        item = reference[role]
        path = Path(item['path'])
        require(not path.is_absolute() and '..' not in path.parts, 'Invalid qualification path')
        require(sha(root / path) == item['sha256'], 'Physical qualification changed: ' + role)
        documents[role] = read(root / path)
    record, manifest = documents['physical_record'], documents['physical_manifest']
    require(reference['schema'] == 'buscraft-identity-build-reference-v1' and
            record['schema'] == 'buscraft-candidate-qualification-receipt-v1' and
            manifest['schema'] == 'buscraft-identity-evidence-v1', 'Wrong qualification schema')
    require(record['status'] == 'passed' and
            record['candidate_rtl_sha256'] == {'src/' + k: v for k, v in RTL.items()} and
            record['qualification_report']['sha256'] == reference['qualification_report_sha256'] and
            record['physical_checks'] == 28 and record['official_prechecks'] == 9 and
            record['gate_regression_tests'] == 11 and record['identity_cases'] == 14 and
            record['sequence_gate_frames'] == 16 and
            reference['members']['physical_audit']['sha256'] == reference['physical_audit_sha256'],
            'Incomplete physical qualification')
    for item in reference['members'].values():
        archived = manifest['files'][item['archive_member']]
        require((archived['sha256'], archived['bytes']) == (item['sha256'], item['bytes']),
                'Qualified input archive identity differs')

    source_hashes = {}
    for name, digest in RTL.items():
        path = 'src/' + name
        require(sha(root / path) == digest, 'Build differs from qualified RTL: ' + path)
        source_hashes[path] = digest

    metadata = read(root / 'info.yaml')
    qualified_metadata = reference['members']['metadata']['content']
    project = metadata['project']
    for key in ('language', 'clock_hz', 'tiles', 'top_module', 'source_files'):
        require(project[key] == qualified_metadata['project'][key], 'Physical metadata changed: ' + key)
    require(project['clock_hz'] == 40_000_000 and project['top_module'] == TOP and
            project['source_files'] == list(RTL), 'Wrong build circuit or frequency')
    require(metadata['yaml_version'] == 6 and metadata['pinout'] == qualified_metadata['pinout'],
            'Pinout differs from prechecked interface')
    require(not project.get('analog_pins') and not project.get('uses_3v3'), 'Unexpected analog/voltage capability')

    current = read(root / 'src/config.json'); current.pop('//', None)
    qualified = reference['members']['config']['content']
    require(current == {k: v for k, v in qualified.items() if k not in GENERATED}, 'Physical settings differ')
    require(qualified['DESIGN_NAME'] == TOP and qualified['DIE_AREA'] == '0 0 1289.28 710.64' and
            qualified['VERILOG_FILES'] == ['/input/' + name for name in RTL] and
            qualified['CLOCK_PERIOD'] == 25 and qualified['IO_DELAY_CONSTRAINT'] == 40 and
            qualified['PL_RESIZER_SETUP_SLACK_MARGIN'] == qualified['GRT_RESIZER_SETUP_SLACK_MARGIN'] == 2,
            'Qualified geometry, source or timing contract differs')

    # Narrow pin checks, not a YAML interpreter or evidence of a hosted run.
    active = [line.split('#', 1)[0].strip() for line in (root / '.github/workflows/gds.yaml').read_text().splitlines()]
    require(active.count('run: python3 tools/check_buscraft_build.py') == 1,
            'Current build identity guard missing or duplicated')
    for key, value, count in (('tools-ref:', TT_REVISION, 2), ('librelane-version:', '3.1.0.dev3', 1),
                              ('pdk:', 'ihp-sg13cmos5l', 1)):
        require([line for line in active if line.startswith(key)] == [key + ' ' + value] * count,
                'Workflow tool pin differs: ' + key)
    expected = {'uses: TinyTapeout/tt-gds-action' + suffix + '@' + ACTION_REVISION
                for suffix in ('', '/precheck', '/gl_test')}
    actions = [line for line in active if line.startswith('uses: TinyTapeout/tt-gds-action')]
    require(len(actions) == 3 and set(actions) == expected, 'Physical workflow action differs')
    return dict(schema='buscraft40-build-binding-v1', status='passed', hardware_profile='flex-v3',
                instruction_set='byte-ops-v1', program_verification='identity-readback-v1',
                clock_hz=40_000_000, top_module=TOP,
                rtl_sha256=source_hashes, metadata_sha256=sha(root / 'info.yaml'),
                source_config_sha256=sha(root / 'src/config.json'), build_reference_sha256=REFERENCE_SHA,
                physical_record_sha256=reference['physical_record']['sha256'],
                physical_manifest_sha256=reference['physical_manifest']['sha256'],
                physical_audit_sha256=reference['physical_audit_sha256'],
                frozen_baseline=reference['frozen_baseline'], physical_flow_rerun=False,
                scope='Current build inputs match the retained 40 MHz implementation; full raw evidence is audited separately.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args()
    print(json.dumps(verify(args.root), indent=2, sort_keys=True))
