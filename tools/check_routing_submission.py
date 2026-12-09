#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Bind flex-v3 submission files to the exact qualified pin-routing circuit."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.check_flex_submission import require, sha, read, TT_REVISION, ACTION_REVISION
from tools.check_routing_evidence import verify as verify_evidence, BASE, MANIFEST_SHA

TOP = 'tt_um_stephen_ebert_flex'
RTL = {
    'flex_core.v': '8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4',
    'flex_loader.v': '0b34b801d3210a68643392accc79639e2faf9344462176c67f2308faefbd8325',
    'flex_top.v': '6906ac6fb0fbe0c8b65195696c17b34e1466e9298a302970d2ad0766a8258c46',
}


def verify(root=ROOT):
    root = Path(root).resolve()
    evidence = verify_evidence(root)
    source_hashes = {}
    for name, digest in RTL.items():
        names = ['src/' + name]
        if name != 'flex_core.v':
            names.append('experiments/pin_routing/rtl/' + name)
        for path in names:
            require(sha(root / path) == digest, 'Submission differs from qualified RTL: ' + path)
            source_hashes[path] = digest
    metadata = read(root / 'info.yaml')
    prechecked = read(root / BASE / 'official/input/info.yaml')
    project = metadata['project']
    for key in ('language', 'clock_hz', 'tiles', 'top_module', 'source_files'):
        require(project[key] == prechecked['project'][key], 'Physical metadata changed: ' + key)
    require(project['top_module'] == TOP and project['source_files'] == list(RTL), 'Wrong submission circuit')
    require(metadata['yaml_version'] == 6 and metadata['pinout'] == prechecked['pinout'], 'Pinout differs')
    require(not project.get('analog_pins') and not project.get('uses_3v3'), 'Unexpected analog/voltage capability')
    current = read(root / 'src/config.json'); current.pop('//', None)
    qualified = read(root / BASE / 'physical/input/config.json')
    generated = {'DESIGN_NAME', 'VERILOG_FILES', 'DIE_AREA', 'FP_DEF_TEMPLATE', 'VDD_PIN', 'GND_PIN', 'RT_MAX_LAYER'}
    require(current == {k:v for k,v in qualified.items() if k not in generated}, 'Physical settings differ')
    require(qualified['DESIGN_NAME'] == TOP and qualified['DIE_AREA'] == '0 0 1289.28 710.64'
            and qualified['VERILOG_FILES'] == ['/input/' + name for name in RTL], 'Qualified geometry differs')
    active = [line.split('#', 1)[0].strip() for line in (root / '.github/workflows/gds.yaml').read_text().splitlines()]
    for key, value, count in (('tools-ref:', TT_REVISION, 2), ('librelane-version:', '3.1.0.dev3', 1), ('pdk:', 'ihp-sg13cmos5l', 1)):
        require([line for line in active if line.startswith(key)] == [key + ' ' + value] * count,
                'Workflow tool pin differs: ' + key)
    expected_actions = {'uses: TinyTapeout/tt-gds-action' + suffix + '@' + ACTION_REVISION for suffix in ('', '/precheck', '/gl_test')}
    actions = [line for line in active if line.startswith('uses: TinyTapeout/tt-gds-action')]
    require(len(actions) == 3 and set(actions) == expected_actions, 'Physical workflow action differs')
    return dict(schema='routing-submission-binding-v1', status='passed', hardware_profile='flex-v3',
                top_module=TOP, rtl_sha256=source_hashes, metadata_sha256=sha(root / 'info.yaml'),
                source_config_sha256=sha(root / 'src/config.json'), physical_manifest_sha256=MANIFEST_SHA,
                qualification_sha256=evidence['qualification_sha256'], physical_flow_rerun=False,
                scope='Exact qualified RTL, prechecked configurable pins and unchanged physical constraints; no new physical flow.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args()
    print(json.dumps(verify(args.root), indent=2, sort_keys=True))
