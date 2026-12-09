# SPDX-License-Identifier: Apache-2.0
"""Adversarial evidence controls for a completed, independently qualified run.

No simulator is launched and no retained evidence is edited. Single-case
controls change in-memory copies; provenance controls use temporary overlays.
A contrary prediction is a positive control: valid evidence must stay valid.
"""
import argparse
import copy
import json
from pathlib import Path
import tempfile

from experiments.short_pulse_linux.audit import (
    audit, audit_observations, read, require, sha, validate_inventory,
)


def run(directory):
    directory = Path(directory).resolve()
    baseline = audit(directory)
    require(baseline['status'] == 'qualified', 'controls require an independently qualified complete matrix')
    plan = read(directory/'plan.json')
    spec = next(c for c in plan['cases'] if c['delay_clocks'] == 200 and c['pulse_width_clocks'] == 1000)
    case = directory/('old-'+spec['id'])
    original = read(case/'wire/observations.json')
    isolated = read(case/'wire/uart-isolated.json')
    console = (case/'console.log').read_text()
    results = []

    def observe(obs=original, prediction=spec, text=console, reference=isolated):
        return audit_observations(obs, 'old', prediction, text, reference)

    def reject(name, check):
        try:
            result = check()
            if isinstance(result, dict) and result.get('status') == 'qualification_failed':
                results.append(dict(name=name, rejected=True,
                                    reason=result.get('error') or result.get('qualification_failures')))
                return
        except (ValueError, KeyError, IndexError, TypeError) as error:
            results.append(dict(name=name, rejected=True, reason=str(error)))
            return
        raise AssertionError('altered evidence accepted: '+name)

    changed = copy.deepcopy(original)
    falling = next(b['t_ps'] for a, b in zip(changed['pin_rows'], changed['pin_rows'][1:])
                   if a['gpa0'] and not b['gpa0'])
    # Coherently remove the physical fall across all duplicated representations.
    # Byte/capture reconstruction or the explicit edge contract must reject it.
    for row in changed['pin_rows']:
        if row['t_ps'] >= falling:
            row['gpa0'] = row['event'] = 1
            row['uio_in'] |= 2; row['uio_out'] |= 2; row['output_value'] |= 4
    reject('remove physical falling edge across all event aliases', lambda: observe(obs=changed))

    changed = copy.deepcopy(spec); changed['pulse_width_clocks'] += 1
    # Keep redundant recipe metadata coherent, leaving the observed wire intact.
    obs = copy.deepcopy(original); obs['short_pulse']['pulse_width_clocks'] += 1
    reject('claim one extra core cycle of pulse width', lambda: observe(obs=obs, prediction=changed))

    changed = copy.deepcopy(original)
    row = next(r for r in changed['pin_rows'] if r['armed'] and r['gpa0'])
    row['uio_oe'] &= ~2; row['output_mask'] &= ~4
    reject('replace actively driven pulse with event output release', lambda: observe(obs=changed))

    changed = copy.deepcopy(original)
    row = next(r for r in changed['pin_rows'] if r['armed'])
    row['uio_oe'] |= 1
    reject('drive an undeclared physical output', lambda: observe(obs=changed))

    changed = copy.deepcopy(original); changed['program_words'][0] ^= 1
    reject('claim a trigger image different from public loader', lambda: observe(obs=changed))
    changed = copy.deepcopy(original); changed['short_pulse']['uart_program_words'][0] ^= 1
    reject('claim a UART image different from public loader', lambda: observe(obs=changed))
    changed = copy.deepcopy(original); changed['short_pulse']['uart_mapping'][0] = 0
    reject('mislabel UART route', lambda: observe(obs=changed))

    changed = copy.deepcopy(isolated)
    row = next(r for r in changed['pin_rows'] if r['t_ps'] > changed['origin_ps'] and r['uio_oe'] & 8)
    row['uio_out'] ^= 8
    reject('change isolated UART output value', lambda: observe(reference=changed))
    changed = copy.deepcopy(isolated)
    row = next(r for r in changed['pin_rows'] if r['t_ps'] > changed['origin_ps'] and r['uio_oe'] & 8)
    row['uio_oe'] &= ~8
    reject('drop isolated UART output enable', lambda: observe(reference=changed))
    changed = copy.deepcopy(isolated)
    idx = next(i for i, (a, b) in enumerate(zip(changed['pin_rows'], changed['pin_rows'][1:]), 1)
               if a['t_ps'] > changed['origin_ps'] and (a['uio_out'] ^ b['uio_out']) & 8 and b['uio_oe'] & 8)
    changed['pin_rows'][idx]['t_ps'] += 1
    reject('move isolated UART edge by one picosecond', lambda: observe(reference=changed))
    changed = copy.deepcopy(isolated); changed['origin_ps'] += 50000
    reject('shift UART comparison epoch by one core cycle', lambda: observe(reference=changed))
    changed = copy.deepcopy(isolated); changed['end_ps'] -= 50000
    reject('truncate UART comparison duration', lambda: observe(reference=changed))
    changed = copy.deepcopy(isolated); changed['pin_rows'][-1]['uio_oe'] ^= 8
    reject('alter UART output enable at exact final endpoint', lambda: observe(reference=changed))
    changed = copy.deepcopy(original); changed['pin_rows'][-1]['uio_out'] = 'xx'
    reject('unknown public output byte', lambda: observe(obs=changed))

    changed = copy.deepcopy(original); changed['guest_summary']['notifications'] += 1
    reject('spoof userspace notification count', lambda: observe(obs=changed))
    changed_console = console.replace('LI_POST_READ result=0', 'REMOVED_POST_READ result=0')
    reject('omit actual ordinary GPIO read completion', lambda: observe(text=changed_console))
    changed_console = console.replace('RW_CLOCK_BEGIN ', 'REMOVED_CLOCK_BEGIN ', 1)
    reject('omit kernel IRQ completion before added query clocks', lambda: observe(text=changed_console))
    changed = copy.deepcopy(original)
    query_ids = {r['payload']['id'] for r in changed['rpc']
                 if r['direction'] == 'request' and r['payload']['op'] == 'irq'}
    next(r for r in changed['rpc'] if r['direction'] == 'reply' and r['payload']['id'] in query_ids)['t_ps'] += 50000
    reject('change actual query clock duration', lambda: observe(obs=changed))
    suite = read(directory/'execution-summary.json'); suite['cases'].pop()
    reject('omit a matrix result', lambda: validate_inventory(plan, suite))
    suite = read(directory/'execution-summary.json'); suite['binaries_unchanged'] = False
    reject('ignore changed binary inputs', lambda: validate_inventory(plan, suite))

    def overlay(relative, content):
        with tempfile.TemporaryDirectory(prefix='short-pulse-evidence-control-') as name:
            root = Path(name)
            changed_path = Path(relative)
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
            return audit(root)

    changed = copy.deepcopy(plan); changed['cases'][0]['expected']['old']['notifications'] += 1
    reject('revise frozen predictions', lambda: overlay('plan.json', (json.dumps(changed)+'\n').encode()))
    changed = read(directory/'programs.json'); changed['cases'][spec['id']]['words'][0] ^= 1
    reject('replace frozen trigger program catalog', lambda: overlay('programs.json', (json.dumps(changed)+'\n').encode()))
    source = 'sources/experiments/short_pulse_linux/guest.c'
    reject('replace frozen guest source', lambda: overlay(source, (directory/source).read_bytes()+b'\n/* changed */\n'))
    driver = case/'rootfs/pinctrl-mcp23s08.ko'
    reject('replace actual driver binary', lambda: overlay(str(driver.relative_to(directory)), driver.read_bytes()+b'changed'))

    contrary = copy.deepcopy(spec); contrary['expected']['old']['notifications'] += 1
    positive = observe(prediction=contrary)
    require(positive['qualification'] == 'passed' and
            any(d['field'] == 'notifications' for d in positive['discrepancies']),
            'valid prediction discrepancy was discarded')

    return dict(schema='mcp23017-short-pulse-evidence-controls-v1', status='passed',
                baseline_plan_sha256=sha(directory/'plan.json'),
                negative_controls=results, rejected_count=len(results),
                positive_controls=[dict(name='qualified evidence retains contrary prediction', passed=True)],
                scope='Specified evidence-corruption controls; no new DUT execution or malicious-host-proof attestation.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('directory', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(); require(not args.output.exists(), 'refusing existing control report')
    result = run(args.directory)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(dict(status=result['status'], rejected=result['rejected_count'])))
