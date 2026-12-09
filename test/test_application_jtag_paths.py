"""Test application-outcome controls against real retained JTAG observations."""
import csv
import json
from pathlib import Path
import shutil
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from experiments.application_jtag_paths.audit import audit
from experiments.application_jtag_paths.check_evidence import restore, safe, verify_run


@pytest.fixture(scope='module')
def evidence(tmp_path_factory):
    folder = tmp_path_factory.mktemp('jtag-startup') / 'restored'
    result = restore(ROOT / 'results/application_jtag_paths.json', folder)
    assert result['recomputed_cases'] == 64 and result['recomputed_controls'] == 4
    return folder


@pytest.mark.parametrize('mutation,error', [
    ('duplicate', 'Host result order or count differs'),
    ('reorder', 'Host result order or count differs'),
    ('idcode', 'IDCODE host readback differs'),
])
def test_actual_host_record_controls(evidence, tmp_path, mutation, error):
    source = evidence / 'primary/engine-0-state-11-reset-5'
    case = tmp_path / 'case'
    shutil.copytree(source, case)
    with (case / 'readback.csv').open() as stream:
        reader = csv.DictReader(stream)
        fields, rows = reader.fieldnames, list(reader)
    indexes = [i for i, row in enumerate(rows) if row['tag'] != '0']
    if mutation == 'duplicate':
        rows.insert(indexes[0], dict(rows[indexes[0]]))
    elif mutation == 'reorder':
        a, b = indexes[:2]
        rows[a], rows[b] = rows[b], rows[a]
    else:
        rows[indexes[0]]['rx'] = str(int(rows[indexes[0]]['rx']) ^ 1)
    with (case / 'readback.csv').open('w') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    plan = json.loads((evidence / 'primary/source/experiments/application_jtag_paths/plan.json').read_text())
    result = audit(case, 0, 11, 5, plan)
    assert result['status'] == 'failed' and error in result['errors']


def test_missing_startup_state_is_rejected(evidence, tmp_path):
    folder = tmp_path / 'run'
    shutil.copytree(evidence / 'primary', folder)
    result = json.loads((folder / 'result.json').read_text())
    result['cases'].pop()
    (folder / 'result.json').write_text(json.dumps(result))
    with pytest.raises(ValueError, match='Coverage differs'):
        verify_run(folder)


@pytest.mark.parametrize('kind', ['compile-input', 'program', 'entry-point'])
def test_execution_receipt_must_match_captured_inputs(evidence, tmp_path, kind):
    folder = tmp_path / 'run'
    shutil.copytree(evidence / 'primary', folder)
    path = folder / ('compile.json' if kind == 'compile-input' else 'engine-0-state-0-reset-5/simulation.json')
    receipt = json.loads(path.read_text())
    if kind == 'compile-input':
        receipt['command'][-1] = '/wrong/testbench.v'
    elif kind == 'program':
        receipt['command'][3] = '+PROGRAM=/wrong/jtag.hex'
    else:
        receipt['command'][8] = '+TMS_PC=0'
    path.write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match='Compile inputs differ|Simulation configuration differs'):
        verify_run(folder)


@pytest.mark.parametrize('name', ['../outside', '/absolute', 'a/../b', 'a//b', ''])
def test_unsafe_archive_paths(name):
    with pytest.raises(ValueError, match='Unsafe evidence path'):
        safe(name)
