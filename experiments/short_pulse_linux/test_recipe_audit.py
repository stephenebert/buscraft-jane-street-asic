# SPDX-License-Identifier: Apache-2.0
"""Corrupted-evidence and expectation controls for the reusable pulse observer.

No DUT execution and no changes to retained evidence. A valid prediction
mismatch and explicit observation-only mode are positive controls, never a
reason to discard qualified observations.
"""
import copy
import json
from pathlib import Path
import tempfile

from experiments.short_pulse_linux import audit_recipe as checker


def run(directory):
    directory = Path(directory).resolve()
    baseline = checker.audit(directory)
    checker.REQUIRE(baseline['status'] == 'qualified', 'controls require qualified evidence, not necessarily matched predictions')
    plan = checker.READ(directory/'plan.json'); recipe = checker.READ(directory/'recipe.json')
    spec = next((case for case in plan['cases'] if case['output_mode'] == 'pulse'), plan['cases'][0])
    variant = spec['driver']; case = directory/(variant+'-'+spec['id'])
    original = checker.READ(case/'wire/observations.json')
    isolated = checker.READ(case/'wire/uart-isolated.json')
    console = (case/'console.log').read_text()
    results = []

    def observe(obs=original, prediction=spec, text=console, reference=isolated):
        return checker.observe(obs, variant, prediction, text, reference)

    def reject(name, operation):
        try:
            result = operation()
            if isinstance(result, dict) and result.get('status') == 'qualification_failed':
                results.append(dict(name=name, rejected=True, reason=result.get('error') or result['qualification_failures']))
                return
        except (ValueError, KeyError, IndexError, TypeError) as error:
            results.append(dict(name=name, rejected=True, reason=str(error)))
            return
        raise AssertionError('altered evidence accepted: '+name)

    reference = observe()
    if spec['output_mode'] == 'pulse':
        changed = copy.deepcopy(original)
        falling = next(b['t_ps'] for a, b in zip(changed['pin_rows'], changed['pin_rows'][1:]) if a['gpa0'] and not b['gpa0'])
        for row in changed['pin_rows']:
            if row['t_ps'] >= falling:
                row['gpa0'] = row['event'] = 1
                row['uio_in'] |= 2; row['uio_out'] |= 2; row['output_value'] |= 4
        reject('remove actual falling edge across public aliases', lambda: observe(obs=changed))
        changed_spec = copy.deepcopy(spec); changed_spec['pulse_width_clocks'] += 1
        changed = copy.deepcopy(original); changed['short_pulse']['pulse_width_clocks'] += 1
        reject('claim one extra core cycle of pulse width', lambda: observe(obs=changed, prediction=changed_spec))
    if spec['output_mode'] != 'none':
        changed_spec = copy.deepcopy(spec)
        changed_spec['all_driver_placement_constraints']['minimum_delta_ps'] = reference['actual_delta_ps']+1
        reject('pulse outside requested anchor interval', lambda: observe(prediction=changed_spec))

    changed = copy.deepcopy(original)
    for row in changed['pin_rows']:
        if original['arm_completed_ps'] <= row['t_ps'] <= original['arm_completed_ps']+100002:
            row['uio_oe'] &= ~2; row['output_mask'] &= ~4
    reject('event DIR later than two startup clocks', lambda: observe(obs=changed))
    changed = copy.deepcopy(original)
    enabling = next(row for row in changed['pin_rows'] if row['t_ps'] >= original['arm_completed_ps'] and row['uio_oe'] & 2)
    row = next(row for row in changed['pin_rows'] if row['t_ps'] > enabling['t_ps'])
    row['uio_oe'] &= ~2; row['output_mask'] &= ~4
    reject('release event output after DIR', lambda: observe(obs=changed))
    changed = copy.deepcopy(original)
    row = next(row for row in changed['pin_rows'] if row['armed'])
    row['gpa0'] = row['event'] = 1; row['uio_in'] |= 2
    reject('high input during startup prologue', lambda: observe(obs=changed))
    changed = copy.deepcopy(original)
    next(row for row in changed['pin_rows'] if row['armed'])['uio_oe'] |= 1
    reject('drive outside declared ownership', lambda: observe(obs=changed))
    changed = copy.deepcopy(original); changed['program_words'][0] ^= 1
    reject('trigger program differs from public loader', lambda: observe(obs=changed))
    changed = copy.deepcopy(original); changed['short_pulse']['uart_program_words'][0] ^= 1
    reject('UART program differs from public loader', lambda: observe(obs=changed))
    changed = copy.deepcopy(original); changed['short_pulse']['uart_mapping'][0] = 0
    reject('UART route mislabeled', lambda: observe(obs=changed))

    changed = copy.deepcopy(isolated)
    next(row for row in changed['pin_rows'] if row['t_ps'] > changed['origin_ps'] and row['uio_oe'] & 8)['uio_out'] ^= 8
    reject('alter isolated UART output value', lambda: observe(reference=changed))
    changed = copy.deepcopy(isolated)
    next(row for row in changed['pin_rows'] if row['t_ps'] > changed['origin_ps'] and row['uio_oe'] & 8)['uio_oe'] &= ~8
    reject('drop isolated UART enable', lambda: observe(reference=changed))
    changed = copy.deepcopy(isolated)
    index = next(i for i, (a, b) in enumerate(zip(changed['pin_rows'], changed['pin_rows'][1:]), 1)
                 if a['t_ps'] > changed['origin_ps'] and (a['uio_out'] ^ b['uio_out']) & 8 and b['uio_oe'] & 8)
    changed['pin_rows'][index]['t_ps'] += 1
    reject('move isolated UART edge one picosecond', lambda: observe(reference=changed))
    changed = copy.deepcopy(isolated); changed['origin_ps'] += 50000
    reject('shift UART comparison epoch one core clock', lambda: observe(reference=changed))
    changed = copy.deepcopy(isolated); changed['end_ps'] -= 50000
    reject('shorten UART reference duration', lambda: observe(reference=changed))
    changed = copy.deepcopy(isolated); changed['pin_rows'][-1]['uio_oe'] ^= 8
    reject('alter UART enable at final endpoint', lambda: observe(reference=changed))
    changed = copy.deepcopy(original); changed['guest_summary']['notifications'] += 1
    reject('spoof application notification count', lambda: observe(obs=changed))
    reject('remove actual ordinary GPIO-read completion',
           lambda: observe(text=console.replace('LI_POST_READ result=0', 'REMOVED_POST_READ result=0')))
    reject('remove kernel IRQ completion before query clocks',
           lambda: observe(text=console.replace('RW_CLOCK_BEGIN ', 'REMOVED_CLOCK_BEGIN ', 1)))
    changed = copy.deepcopy(original)
    query = next(item['payload']['id'] for item in changed['rpc'] if item['direction'] == 'request' and item['payload']['op'] == 'irq')
    next(item for item in changed['rpc'] if item['direction'] == 'reply' and item['payload']['id'] == query)['t_ps'] += 50000
    reject('change actual query duration', lambda: observe(obs=changed))
    changed = checker.READ(directory/'execution-summary.json'); changed['cases'].pop()
    reject('omit requested boot', lambda: checker.validate_inventory(plan, changed))
    changed = checker.READ(directory/'execution-summary.json'); changed['binaries_unchanged'] = False
    reject('ignore changed binary inputs', lambda: checker.validate_inventory(plan, changed))
    changed = checker.READ(directory/'execution-summary.json'); changed['declarations_unchanged'] = False
    reject('ignore changed declarations', lambda: checker.validate_inventory(plan, changed))

    def overlay(relative, content):
        with tempfile.TemporaryDirectory(prefix='reusable-pulse-control-') as name:
            root = Path(name); changed_path = Path(relative)
            def copy_level(source, dest, remaining):
                dest.mkdir(exist_ok=True)
                for child in source.iterdir():
                    target = dest/child.name
                    if child.name != remaining.parts[0]:
                        target.symlink_to(child, target_is_directory=child.is_dir())
                    elif len(remaining.parts) == 1:
                        target.write_bytes(content)
                    else:
                        copy_level(child, target, Path(*remaining.parts[1:]))
            copy_level(directory, root, changed_path)
            return checker.audit(root)

    changed = copy.deepcopy(recipe); changed['cases'][0]['delay_us'] = 1
    reject('edit frozen user recipe', lambda: overlay('recipe.json', (json.dumps(changed)+'\n').encode()))
    changed = copy.deepcopy(plan); changed['cases'][0]['expected'][plan['cases'][0]['driver']] = {'notifications':999}
    reject('revise frozen prediction after execution', lambda: overlay('plan.json', (json.dumps(changed)+'\n').encode()))
    changed = checker.READ(directory/'programs.json'); changed['cases'][spec['id']]['words'][0] ^= 1
    reject('replace frozen program catalog', lambda: overlay('programs.json', (json.dumps(changed)+'\n').encode()))
    path = 'sources/experiments/short_pulse_linux/guest.c'
    reject('replace frozen guest source', lambda: overlay(path, (directory/path).read_bytes()+b'\n/* changed */\n'))
    module = case/'rootfs/pinctrl-mcp23s08.ko'
    reject('replace actual driver binary', lambda: overlay(str(module.relative_to(directory)), module.read_bytes()+b'changed'))
    changed = copy.deepcopy(plan); changed['cases'][0]['delay_clocks'] += 1
    reject('compiled delay differs from user recipe', lambda: checker.validate_recipe_plan(recipe, changed))
    changed = copy.deepcopy(plan); changed['cases'][0]['expected'] = {}
    reject('drop requested prediction from compiled plan', lambda: checker.validate_recipe_plan(recipe, changed))
    changed = copy.deepcopy(plan); changed['source_variants']['old'] = '0'*40
    reject('mislabel fixed historical driver source', lambda: checker.validate_recipe_plan(recipe, changed))

    normalized, _ = checker.repair.console_adapter.normalize_console(console)
    def suffix(prefix, tail):
        lines = normalized.splitlines(keepends=True)
        i = next(i for i, line in enumerate(lines) if line.startswith(prefix))
        lines[i] = lines[i].rstrip('\r\n')+tail+'\n'
        return ''.join(lines)
    reject('unknown text appended after complete RPC JSON', lambda: observe(text=suffix('LI_RESPONSE ', 'unknown printk')))
    reject('additional text after exact known printk suffix',
           lambda: observe(text=suffix('LI_RESPONSE ', checker.repair.console_adapter.SUFFIX+' EXTRA')))

    contrary = copy.deepcopy(spec); contrary['prediction_mode'] = 'predeclared'
    contrary['expected'] = {variant: {'notifications':reference['observed']['notifications']+1}}
    result = observe(prediction=contrary)
    checker.REQUIRE(result['qualification'] == 'passed' and result['expectation_outcome'] == 'mismatch' and
                    any(d['field'] == 'notifications' for d in result['discrepancies']), 'valid mismatch was discarded')
    positive = [dict(name='qualified contrary prediction remains a mismatch', passed=True)]
    observation = copy.deepcopy(spec); observation['prediction_mode'] = 'observed_only'; observation['expected'] = {variant:{}}
    result = observe(prediction=observation)
    checker.REQUIRE(result['qualification'] == 'passed' and result['expectation_outcome'] == 'observed_only' and
                    result['predicted'] == {} and not result['discrepancies'], 'observation-only mislabeled as matched')
    positive.append(dict(name='explicit observation-only has no success prediction', passed=True))
    for prefix in ('LI_REQUEST ', 'LI_RESPONSE '):
        result = observe(text=suffix(prefix, checker.repair.console_adapter.SUFFIX))
        checker.REQUIRE(result['observed'] == reference['observed'] and result['uart'] == reference['uart'],
                        'known printk normalization changed measured result')
        positive.append(dict(name='exact known suffix after '+prefix.strip(), passed=True))
    return dict(schema='short-pulse-reusable-evidence-controls-v1', status='passed',
                baseline_recipe_sha256=checker.SHA(directory/'recipe.json'),
                negative_controls=results, rejected_count=len(results), positive_controls=positive,
                scope='Specified evidence-corruption controls; no additional DUT execution or malicious-host-proof attestation.')
