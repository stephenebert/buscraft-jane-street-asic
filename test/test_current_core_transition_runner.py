# SPDX-License-Identifier: Apache-2.0
"""Do not turn skipped work, source drift or tool failure into replay evidence."""

import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'experiments/current_core_transition/run.py'


def load_runner():
    spec = importlib.util.spec_from_file_location('current_core_runner', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fixture(tmp_path, monkeypatch):
    module = load_runner()
    root = tmp_path / 'export'
    here = root / 'experiments/current_core_transition'
    here.mkdir(parents=True)
    (root / 'hardware/build3/src').mkdir(parents=True)
    (root / 'hardware/build3/src/flex_core.v').write_bytes((ROOT / 'hardware/build3/src/flex_core.v').read_bytes())
    dummy = here / 'core_transition_tb.v'
    dummy.write_text('module current_core_transition_tb; endmodule\n')
    plan = json.loads((SCRIPT.parent / 'plan.json').read_text())
    plan['testbench']['sha256'] = module.sha(dummy)
    plan_path = here / 'plan.json'
    module.save(plan_path, plan)
    digest = module.sha(plan_path)
    local_script = here / 'run.py'
    local_script.write_text(SCRIPT.read_text().replace(module.PLAN_SHA256, digest))
    module.ROOT, module.HERE, module.__file__ = root, here, str(local_script)
    module.PLAN_SHA256 = digest
    tools = tmp_path / 'tools'
    tools.mkdir()
    compiler = tools / 'iverilog'
    compiler.write_text(f'''#!{sys.executable}
import os,sys
from pathlib import Path
if '-V' in sys.argv:
 print('Runner test compiler');sys.exit(0)
output=Path(sys.argv[sys.argv.index('-o')+1])
if os.environ.get('REPLAY_STUB_MODE')=='compile-error' and output.stem!='baseline':
 print('transition mismatch');sys.exit(1)
output.write_text(output.stem)
''')
    runtime = tools / 'vvp'
    runtime.write_text(f'''#!{sys.executable}
import os,sys
from pathlib import Path
if '-V' in sys.argv:
 print('Runner test runtime');sys.exit(0)
name=Path(sys.argv[1]).read_text()
mode=os.environ.get('REPLAY_STUB_MODE','normal')
if name=='baseline':
 if mode=='source-change':
  with Path(os.environ['REPLAY_STUB_CORE']).open('a') as f:f.write('// changed during test\\n')
 if mode=='wrong-count':
  print('PASS current instruction transition cases 1');print('PASS current control cases 32');sys.exit(0)
 print('CHECK current encoding cases 1048576 legal=177008 invalid=871568')
 print('CHECK current byte cases 262144')
 print('CHECK current transfer cases 512')
 print('PASS current instruction transition cases 1311232')
 print('PASS current control cases 32')
 sys.exit(0)
if mode=='no-mismatch':
 print('runtime failure');sys.exit(1)
if mode=='survives':
 print('PASS current instruction transition cases 1311232');print('PASS current control cases 32');sys.exit(0)
print('phase=0 case=0 word=0000 origin=0 rx=00 tx=00 acc=00 count=0')
print('actual pin=0 dir=1')
print('expect pin=0 dir=0')
print('FATAL: current_core_transition_tb.v:1: transition mismatch')
sys.exit(1)
''')
    compiler.chmod(0o755)
    runtime.chmod(0o755)
    monkeypatch.setenv('REPLAY_STUB_CORE', str(root / 'hardware/build3/src/flex_core.v'))
    args = SimpleNamespace(output=tmp_path / 'output', iverilog=str(compiler), vvp=str(runtime))
    return module, plan, args, local_script


def test_success_retains_all_commands_sources_logs_and_controls(tmp_path, monkeypatch):
    module, _, args, _ = fixture(tmp_path, monkeypatch)
    report = module.run(args)
    assert report['status'] == 'passed'
    assert len(report['runs']) == 13
    assert all(row['accepted'] for row in report['runs'])
    assert all(row['execution']['returncode'] == 1 for row in report['runs'][1:])
    assert report['sources_unchanged'] and report['tools_unchanged']
    assert len(list((args.output / 'mutants').glob('*.v'))) == 12
    assert len(report['source_sha256']) == 4
    assert all((args.output / row['compile']['log']).is_file() for row in report['runs'])
    assert set(report['tools']) == {'iverilog', 'vvp'}


@pytest.mark.parametrize('mode', ['compile-error', 'no-mismatch', 'survives', 'wrong-count', 'source-change'])
def test_wrong_results_are_retained_failures(tmp_path, monkeypatch, mode):
    module, _, args, _ = fixture(tmp_path, monkeypatch)
    monkeypatch.setenv('REPLAY_STUB_MODE', mode)
    with pytest.raises(ValueError):
        module.run(args)
    report = json.loads((args.output / 'report.json').read_text())
    assert report['status'] == 'failed'
    assert report['runs']
    if mode == 'compile-error':
        assert report['runs'][-1]['compile']['returncode'] == 1
        assert 'execution' not in report['runs'][-1]
        assert not report['runs'][-1]['accepted']


@pytest.mark.parametrize('kind', ['core', 'testbench', 'plan', 'missing-tool'])
def test_setup_failures_leave_a_failed_receipt(tmp_path, monkeypatch, kind):
    module, _, args, _ = fixture(tmp_path, monkeypatch)
    if kind == 'core':
        (module.ROOT / 'hardware/build3/src/flex_core.v').write_text('changed source')
    elif kind == 'testbench':
        (module.HERE / 'core_transition_tb.v').write_text('changed fixture')
    elif kind == 'plan':
        (module.HERE / 'plan.json').write_text('{}')
    else:
        args.iverilog = str(tmp_path / 'no-compiler')
    with pytest.raises(ValueError):
        module.run(args)
    assert json.loads((args.output / 'report.json').read_text())['status'] == 'failed'


def test_existing_output_is_not_reused_or_overwritten(tmp_path, monkeypatch):
    module, _, args, _ = fixture(tmp_path, monkeypatch)
    args.output.mkdir()
    (args.output / 'report.json').write_text('preserved failed attempt')
    with pytest.raises(ValueError, match='Output exists'):
        module.run(args)
    assert (args.output / 'report.json').read_text() == 'preserved failed attempt'


def test_timeout_keeps_partial_log_and_cannot_detect_a_mutant(tmp_path, monkeypatch):
    module, _, args, _ = fixture(tmp_path, monkeypatch)
    original = module.subprocess.run
    def invoke(command, **kwargs):
        if command[-1].endswith('mutant-fault-drive.vvp'):
            raise subprocess.TimeoutExpired(command, kwargs['timeout'], output=b'transition mismatch\n')
        return original(command, **kwargs)
    monkeypatch.setattr(module.subprocess, 'run', invoke)
    with pytest.raises(ValueError, match='Unexpected simulation result'):
        module.run(args)
    report = json.loads((args.output / 'report.json').read_text())
    assert report['status'] == 'failed'
    row = report['runs'][-1]
    assert row['execution']['timed_out']
    assert not row['accepted']
    assert 'transition mismatch' in (args.output / row['execution']['log']).read_text()


@pytest.mark.parametrize('change', ['transitions', 'control_cases', 'pass_marker', 'control_marker', 'catalog', 'core', 'coverage'])
def test_acceptance_cannot_be_weakened_by_repinning_only_the_plan(tmp_path, monkeypatch, change):
    module, plan, _, _ = fixture(tmp_path, monkeypatch)
    if change in ('transitions', 'control_cases'):
        plan[change] -= 1
    elif change in ('pass_marker', 'control_marker'):
        plan[change] = 'PASS'
    elif change == 'catalog':
        plan['mutations'].pop()
    elif change == 'coverage':
        plan['coverage']['byte_cases'] -= 1
    else:
        plan['core_sha256'] = '0' * 64
    path = module.HERE / 'plan.json'
    module.save(path, plan)
    module.PLAN_SHA256 = module.sha(path)
    with pytest.raises(ValueError):
        module.load_plan(path)


def test_mutation_anchor_changes_are_rejected(tmp_path, monkeypatch):
    module, plan, _, _ = fixture(tmp_path, monkeypatch)
    source = (module.ROOT / 'hardware/build3/src/flex_core.v').read_text()
    for spec in plan['mutations']:
        altered = module.mutate(source, spec)
        assert altered != source
        wrong = copy.deepcopy(spec)
        wrong['changes'][0]['count'] += 1
        with pytest.raises(ValueError, match='anchor count'):
            module.mutate(source, wrong)


@pytest.mark.parametrize('code,output', [
    (0, 'transition mismatch'), (1, 'runtime failure'), (-11, 'transition mismatch'),
    (1, 'transition mismatch'),
    (2, 'transition mismatch'), (1, 'transition mismatch\ntransition mismatch'),
    (1, 'transition mismatch\nPASS current control cases 32'),
])
def test_crashes_and_misleading_output_do_not_count_as_detection(code, output):
    module = load_runner()
    plan = {'pass_marker': 'PASS current instruction transition cases 1311232',
            'control_marker': 'PASS current control cases 32'}
    assert not module.classify(code, output, plan, mutant=True)


@pytest.mark.parametrize('flags', [[], ['-O'], ['-OO']])
def test_exported_source_cli_works_without_git_and_rejects_modified_input(tmp_path, monkeypatch, flags):
    module, _, args, local_script = fixture(tmp_path, monkeypatch)
    command = [sys.executable, '-B', *flags, str(local_script), '--output', str(args.output),
               '--iverilog', args.iverilog, '--vvp', args.vvp]
    result = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert json.loads((args.output / 'report.json').read_text())['status'] == 'passed'
    (module.ROOT / 'hardware/build3/src/flex_core.v').write_text('wrong core')
    rejected = tmp_path / 'rejected'
    command[command.index('--output') + 1] = str(rejected)
    result = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert result.returncode != 0
    assert json.loads((rejected / 'report.json').read_text())['status'] == 'failed'
