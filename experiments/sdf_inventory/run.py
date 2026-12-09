# SPDX-License-Identifier: Apache-2.0
"""Audit a captured set of final SDFs; Python standard library only."""
import argparse
import json
from pathlib import Path
from audit import CORNERS, TOP, inventory, model_ports, netlist, require, sha
from regressions import check_regressions

BASELINE = '39baefd6d366a2acd9d109141b951e8599530738'
HOSTED_COMMIT = '5e537ad857f2fd96554e14f0e3de3108ee21ecc8'
RUN_ID = '38198023828'
NETLIST_SHA = 'a2e9e592a68e114d3f5daf34e1c95585e80f6bb964d04e5b526b6b6575c2d061'
RECEIPT_SHA = 'a34091b2458366ce1e518770bc8db45d494ea5d4953124bda6d9ec17ce911146'
MODEL_SHA = 'b0adbc84c8f78feb01c3d8d9d55e9818ee6502347d336f3a1f846e6a5d64e0a2'


def read_json(path):
    return json.loads(path.read_bytes())


def negative_controls(data, cells, ports, models):
    # Except the first control, recompute the outer hash so correspondence
    # checks, not merely file integrity, must reject the changed input.
    text = data.decode()
    import re
    first = re.search(r'\(CELLTYPE "(sg13cmos5l_\w+)"\)\s*\(INSTANCE ([^)]+)\)', text)
    require(first is not None, 'control cannot locate first timed instance')
    celltype, instance = first.groups()
    old_instance = f'(INSTANCE {instance})'
    cases = [
        ('wrong_hash', data, 'nom_typ_1p20V_25C', '0' * 64, 'SDF hash differs'),
        ('wrong_corner', data, 'nom_fast_1p32V_m40C', sha(data), 'corner header differs'),
        ('unknown_instance', text.replace(old_instance, '(INSTANCE absent_inventory_control)', 1).encode(),
         'nom_typ_1p20V_25C', None, 'unknown SDF instance'),
        ('wrong_celltype', text.replace(f'(CELLTYPE "{celltype}")', '(CELLTYPE "absent_model_control")', 1).encode(),
         'nom_typ_1p20V_25C', None, 'SDF cell type differs'),
        ('wrong_pin', text.replace('(INTERCONNECT clk ', '(INTERCONNECT absent_port_control ', 1).encode(),
         'nom_typ_1p20V_25C', None, 'unknown top port'),
        ('wrong_connection', text.replace('(INTERCONNECT clk ', '(INTERCONNECT rst_n ', 1).encode(),
         'nom_typ_1p20V_25C', None, 'interconnect net differs'),
        ('truncated_sdf', text.rstrip()[:-1].encode(), 'nom_typ_1p20V_25C', None, 'incomplete SDF expression'),
    ]
    result = []
    for label, changed, corner, expected_hash, error in cases:
        require(label in ('wrong_hash', 'wrong_corner') or changed != data, 'control changed no bytes')
        try:
            inventory(changed, corner, cells, ports, models, expected_hash or sha(changed))
        except ValueError as exc:
            require(error in str(exc), f'{label}: unexpected rejection: {exc}')
            result.append({'case': label, 'status': 'rejected_as_expected', 'reason': str(exc),
                           'input_sha256': sha(changed), 'hash_rebound': expected_hash is None,
                           'corner': corner})
        else:
            raise ValueError('control incorrectly accepted: ' + label)
    return result


def audit(root):
    metadata = read_json(root / 'capture.json')
    for path, expected in metadata['files'].items():
        data = (root / path).read_bytes()
        require(len(data) == expected['bytes'] and sha(data) == expected['sha256'], 'captured bytes differ: ' + path)
    q = read_json(root / 'inputs/physical_qualification.json')
    hosted = read_json(root / 'inputs/hosted_flex_v3.json')
    receipt_data = (root / 'inputs/run-receipt.json').read_bytes()
    require(sha(receipt_data) == RECEIPT_SHA == hosted['assets']['run-receipt.json']['sha256'], 'hosted receipt identity differs')
    receipt = json.loads(receipt_data)
    require(receipt['commit'] == HOSTED_COMMIT and str(receipt['run_id']) == RUN_ID, 'hosted run/source differs')
    require(hosted['engineering_baseline'] == BASELINE and metadata['engineering_baseline'] == BASELINE, 'baseline differs')
    local_nl = (root / 'inputs/local/netlist.v').read_bytes()
    hosted_nl = (root / 'inputs/hosted/netlist.v').read_bytes()
    nl_key = f'runs/wokwi/final/nl/{TOP}.nl.v'
    require(sha(local_nl) == sha(hosted_nl) == NETLIST_SHA == q['exports']['nl']['sha256']
            == receipt['files'][nl_key]['sha256'], 'qualified netlist identity differs')
    model_data = (root / 'inputs/sg13cmos5l_stdcell.v').read_bytes()
    require(sha(model_data) == MODEL_SHA, 'model source identity differs')
    model_records = [v for k, v in q['evidence'].items() if k.endswith('/verilog/sg13cmos5l_stdcell.v')]
    require(len(model_records) == 1 and model_records[0]['sha256'] == MODEL_SHA, 'qualified model identity differs')
    require(not any('.sdf' in k for k in q['evidence']), 'local SDF historical-binding assumption changed')
    cells, ports = netlist(local_nl)
    models = model_ports(model_data)
    inventories = {}
    for origin in ('local', 'hosted'):
        for corner in CORNERS:
            path = f'inputs/{origin}/{corner}.sdf'
            data = (root / path).read_bytes()
            expected_hash = metadata['files'][path]['sha256']
            if origin == 'hosted':
                key = f'runs/wokwi/final/sdf/{corner}/{TOP}__{corner}.sdf'
                require(expected_hash == receipt['files'][key]['sha256']
                        and len(data) == receipt['files'][key]['bytes'], 'hosted SDF receipt differs')
            inventories[f'{origin}/{corner}'] = inventory(data, corner, cells, ports, models, expected_hash)
            print('Inventoried', origin, corner, flush=True)
    comparison = {}
    for corner in CORNERS:
        local, remote = [inventories[f'{origin}/{corner}'] for origin in ('local', 'hosted')]
        comparison[corner] = {
            'raw_bytes_equal': local['sha256'] == remote['sha256'],
            'equal_after_only_DATE_normalization': local['date_normalized_sha256'] == remote['date_normalized_sha256'],
            'local_date': local['headers']['DATE'][0], 'hosted_date': remote['headers']['DATE'][0]}
    controls = negative_controls((root / 'inputs/local/nom_typ_1p20V_25C.sdf').read_bytes(), cells, ports, models)
    regression_controls = check_regressions((root / 'inputs/local/nom_typ_1p20V_25C.sdf').read_bytes(), cells, ports, models)
    return {'schema': 'sdf-structural-inventory-v2', 'status': 'passed_with_documented_limits',
            'engineering_baseline': BASELINE, 'hosted_source_commit': HOSTED_COMMIT, 'hosted_run_id': RUN_ID,
            'netlist_sha256': NETLIST_SHA, 'model_sha256': MODEL_SHA, 'model_types': len(models),
            'inventories': inventories, 'local_hosted_comparison': comparison, 'negative_controls': controls,
            'traversal_regression_controls': regression_controls,
            'provenance_limit': 'Hosted SDF hashes are in the original execution receipt. Local SDF hashes are new observations of retained run files; the old local qualification did not hash SDF files.',
            'limits': ['Structural inventory, not full SDF numeric-delay semantics or library arc coverage.',
                       'No simulator annotation or SDF timing-check execution was performed.',
                       '128 disconnected clock-load outputs remain explicitly recorded per file.',
                       'Existing gate tests are functional without SDF. No board or silicon measurements.']}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    report = audit(args.root)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')
    print('Six SDF inventories, seven original controls and twelve traversal/shape controls passed; no timing simulation performed.')
