"""Exercise acceptance gaps against real retained Linux/RTL observations."""
import json
from pathlib import Path
import shutil
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from experiments.application_recovery_paths.check_evidence import restore, safe
from experiments.application_recovery_paths.verify import verify
from experiments.application_recovery_paths.audit import audit


@pytest.fixture(scope='module')
def evidence(tmp_path_factory):
    output = tmp_path_factory.mktemp('recovery') / 'restored'
    result = restore(ROOT / 'results/application_recovery_paths_20261028.json', output)
    assert result['status'] == 'passed'
    return output


def change_json(path, transform):
    value = json.loads(path.read_text())
    transform(value)
    path.write_text(json.dumps(value))


def test_omitted_case_cannot_change_its_own_contract(evidence, tmp_path):
    run = tmp_path / 'run'
    shutil.copytree(evidence / 'attempt-02/run', run)
    change_json(run / 'freeze.json', lambda value: value['plan']['cases'].pop(2))
    change_json(run / 'execution.json', lambda value: value['cases'].pop(2))
    with pytest.raises(ValueError, match='Frozen plan differs'):
        verify(run, observations_only=True)


@pytest.mark.parametrize('mutation,error', [
    ('guest-source', 'Guest build source/control differs'),
    ('boot-input', 'Declared QEMU boot input differs'),
    ('rtl', 'Frozen RTL differs'),
])
def test_wrong_declared_input_is_rejected(evidence, tmp_path, mutation, error):
    run = tmp_path / 'run'
    shutil.copytree(evidence / 'attempt-02/run', run)
    if mutation == 'guest-source':
        change_json(run / 'guest-build.json', lambda v: v['command'].__setitem__(7, '/work/wrong.c'))
    elif mutation == 'boot-input':
        def replace_input(value):
            command = value['qemu']
            command[command.index('-initrd')+1] = '/out/stale-payload-control/initramfs.cpio.gz'
        change_json(run / 'healthy/commands.json', replace_input)
    else:
        change_json(run / 'freeze.json', lambda v: v['source_manifest'].__setitem__('src/flex_core.v', '0'*64))
    with pytest.raises(ValueError, match=error):
        verify(run, observations_only=True)


def test_actual_successful_stale_guest_is_rejected(evidence):
    run = evidence / 'attempt-02/run'
    case = run / 'stale-payload-control'
    spec = json.loads((run / 'freeze.json').read_text())['plan']['cases'][-1]
    result = audit(case / 'wire/observations.json', case / 'wire/isolated.json', case / 'console.log', spec)
    assert result['failures'] == ['retry payload is not fresh']
    assert [item['return'] for item in result['guest_results']] == [1, 1]
    assert result['retry_fresh'] is False


def test_replay_does_not_claim_omitted_bytes(evidence):
    result = verify(evidence / 'attempt-02/run', observations_only=True)
    assert result['status'] == 'passed'
    assert not result['kernel_bytes_checked']
    assert not result['guest_and_module_bytes_checked']
    assert result['boot_archives_checked'] == 0
    with pytest.raises((FileNotFoundError, ValueError)):
        verify(evidence / 'attempt-02/run')


@pytest.mark.parametrize('name', ['../outside', '/absolute', 'a/../b', 'a//b', ''])
def test_unsafe_archive_paths(name):
    with pytest.raises(ValueError, match='Unsafe evidence path'):
        safe(name)
