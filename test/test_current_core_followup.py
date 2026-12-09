# SPDX-License-Identifier: Apache-2.0
"""Keep the narrow follow-up's acceptance independent of tool exit accidents."""
import copy
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'experiments/current_core_followup/run.py'


def runner():
    spec = importlib.util.spec_from_file_location('current_core_followup_runner', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_fixed_plan_and_all_mutation_sites():
    m = runner()
    p = m.load_plan(SCRIPT.parent/'plan.json')
    assert p['coverage']['rx_transfer_cases'] == 512
    assert p['control_cases'] == 20
    source = (ROOT/'hardware/build3/src/flex_core.v').read_text()
    for mutation in p['mutations']:
        changed = m.mutate(source, mutation)
        assert changed != source
        broken = copy.deepcopy(mutation)
        broken['changes'][0]['count'] += 1
        with pytest.raises(ValueError, match='anchor count'):
            m.mutate(source, broken)


@pytest.mark.parametrize('field', ['transitions', 'control_cases', 'coverage', 'catalog', 'pass_marker'])
def test_repinning_plan_alone_cannot_reduce_acceptance(tmp_path, field):
    m = runner()
    p = json.loads((SCRIPT.parent/'plan.json').read_text())
    if field in ('transitions', 'control_cases'):
        p[field] -= 1
    elif field == 'coverage':
        p['coverage']['rx_transfer_cases'] -= 1
    elif field == 'catalog':
        p['mutations'].pop()
    else:
        p['pass_marker'] = 'PASS'
    path = tmp_path/'plan.json'
    m.save(path, p)
    m.PLAN_SHA256 = m.sha(path)
    with pytest.raises(ValueError):
        m.load_plan(path)


@pytest.mark.parametrize('case', ['wrong-count', 'duplicate-marker', 'crash', 'mutant-passes', 'no-context'])
def test_simulation_exit_or_marker_alone_cannot_pass(case):
    m = runner()
    plan = m.load_plan(SCRIPT.parent/'plan.json')
    good = plan['pass_marker']+'\n'+plan['control_marker']+'\n'
    assert m.classify(0, good, plan)
    if case == 'wrong-count':
        assert not m.classify(0, good.replace('512', '511'), plan)
    elif case == 'duplicate-marker':
        assert not m.classify(0, good+plan['control_marker'], plan)
    elif case == 'crash':
        assert not m.classify(-11, good, plan)
    elif case == 'mutant-passes':
        assert not m.classify(0, good, plan, True)
    else:
        assert not m.classify(1, 'FATAL: x: transition mismatch', plan, True)


def formal_fixture(tmp_path):
    m = runner()
    record = {'timed_out': False, 'returncode': 0}
    log = '\n'.join([
        'SAT proof finished - model found: FAIL!',
        ' 2 \\disabled_valid 1 1 1',
        ' 2 \\disabled_condition 1 1 1',
        ' 2 \\disabled_previous_watchdog 0 0 0000',
        ' 2 \\watchdog 1048575 fffff 11111111111111111111'])
    for suffix in ('json', 'vcd'):
        (tmp_path/('counterexample.'+suffix)).write_text('retained solver trace')
    return m, record, log


def test_formal_mutation_requires_enabled_real_mechanism(tmp_path):
    m, record, log = formal_fixture(tmp_path)
    result = m.check_formal(record, log, tmp_path, True)
    assert result['values']['watchdog'] == 1048575
    assert result['values']['disabled_previous_watchdog'] == 0
    assert set(result['trace_sha256']) == {'json', 'vcd'}


@pytest.mark.parametrize('case', ['timeout', 'nonzero', 'warning', 'no-condition', 'disabled-monitor',
                                  'watchdog-stays-zero', 'undefined-watchdog', 'missing-trace'])
def test_formal_failures_cannot_be_counted_as_detection(tmp_path, case):
    m, record, log = formal_fixture(tmp_path)
    if case == 'timeout': record['timed_out'] = True
    elif case == 'nonzero': record['returncode'] = 1
    elif case == 'warning': log += '\nWarning: unresolved cell'
    elif case == 'no-condition': log = log.replace(' 2 \\disabled_condition 1 1 1', '')
    elif case == 'disabled-monitor': log = log.replace(' 2 \\disabled_valid 1 1 1', ' 2 \\disabled_valid 0 0 0')
    elif case == 'watchdog-stays-zero': log = log.replace('11111111111111111111', '00000000000000000000')
    elif case == 'undefined-watchdog': log = log.replace('11111111111111111111', 'x1111111111111111111')
    else: (tmp_path/'counterexample.vcd').unlink()
    with pytest.raises(ValueError):
        m.check_formal(record, log, tmp_path, True)


def test_property_proof_does_not_accept_counterexample_marker(tmp_path):
    m, record, log = formal_fixture(tmp_path)
    with pytest.raises(ValueError):
        m.check_formal(record, log, tmp_path, False)
    good = 'SAT proof finished - no model found: SUCCESS!'
    assert m.check_formal(record, good, tmp_path, False)['status'] == 'passed'


@pytest.mark.parametrize('target', ['core', 'testbench', 'property', 'plan'])
def test_modified_input_leaves_retained_failed_report(tmp_path, target):
    m = runner()
    root = tmp_path/'export'
    here = root/'experiments/current_core_followup'
    here.mkdir(parents=True)
    (root/'hardware/build3/src').mkdir(parents=True)
    for name in ('plan.json', 'followup_tb.v', 'watchdog_disabled.vh', 'run.py'):
        (here/name).write_bytes((SCRIPT.parent/name).read_bytes())
    (root/'hardware/build3/src/flex_core.v').write_bytes((ROOT/'hardware/build3/src/flex_core.v').read_bytes())
    selected = {'core':root/'hardware/build3/src/flex_core.v', 'testbench':here/'followup_tb.v',
                'property':here/'watchdog_disabled.vh', 'plan':here/'plan.json'}[target]
    selected.write_text('changed input')
    m.ROOT, m.HERE, m.__file__ = root, here, str(here/'run.py')
    args = SimpleNamespace(output=tmp_path/'result',iverilog='unused',vvp='unused',yosys='unused')
    with pytest.raises(ValueError):
        m.run(args)
    assert json.loads((args.output/'report.json').read_text())['status'] == 'failed'


def test_prior_attempt_is_never_overwritten(tmp_path):
    m = runner()
    out = tmp_path/'prior'
    out.mkdir(); receipt=out/'report.json';receipt.write_text('prior failed attempt')
    with pytest.raises(ValueError,match='Output exists'):
        m.run(SimpleNamespace(output=out))
    assert receipt.read_text() == 'prior failed attempt'
