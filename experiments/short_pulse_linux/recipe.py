# SPDX-License-Identifier: Apache-2.0
"""Declare a bounded MCP23017 timing check without editing the fixture.

One recipe entry means one fresh Linux boot and one isolated UART reference.
The anchor, clock, bus speed, peripheral and driver revisions stay fixed.
"""
import argparse
import copy
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
SCHEMA = 'short-pulse-recipe-v1'
ANCHOR = 'first service INTFA snapshot, coincident with read-address ACK falling edge'
MAX_CASES = 20


def clocks(value, name):
    if type(value) not in (int, float, str):
        raise ValueError(name+' must be a decimal number or decimal string')
    try:
        number = Decimal(str(value))
    except InvalidOperation as error:
        raise ValueError(name+' must be a decimal number') from error
    if not number.is_finite() or not Decimal('0.05') <= number <= Decimal('2000'):
        raise ValueError(name+' must be between 0.05 and 2000 microseconds')
    ticks = number * 20
    if ticks != ticks.to_integral_value():
        raise ValueError(name+' must be an exact multiple of 0.05 microseconds')
    return int(ticks)


def normalize_recipe(value):
    if type(value) is not dict or set(value) != {'schema', 'cases'} or value.get('schema') != SCHEMA:
        raise ValueError('recipe must contain exactly schema="'+SCHEMA+'" and cases')
    entries = value['cases']
    if type(entries) is not list or not 1 <= len(entries) <= MAX_CASES:
        raise ValueError('recipe must declare 1..20 cases')
    normalized = []
    names = set()
    for entry in entries:
        if type(entry) is not dict:
            raise ValueError('each case must be an object')
        common = {'id', 'driver', 'delay_us', 'mode'}
        if not common <= entry.keys():
            raise ValueError('each case requires id, driver, delay_us and mode')
        name = entry['id']
        if type(name) is not str or not re.fullmatch(r'[a-z][a-z0-9_-]{0,47}', name):
            raise ValueError('case id must start with lowercase letter and contain at most 48 lowercase letters, digits, hyphens or underscores')
        if name in names:
            raise ValueError('case ids must be unique')
        names.add(name)
        if entry['driver'] not in ('old', 'complete_fix'):
            raise ValueError('driver must be old or complete_fix')
        if entry['mode'] not in ('pulse', 'persistent', 'none'):
            raise ValueError('mode must be pulse, persistent or none')
        optional = {'width_us'} if entry['mode'] == 'pulse' else set()
        if ('expected_notifications' in entry) == ('observed_only' in entry):
            raise ValueError('declare exactly one of expected_notifications or observed_only:true')
        expectation = {'expected_notifications'} if 'expected_notifications' in entry else {'observed_only'}
        if set(entry) != common | optional | expectation:
            raise ValueError('unknown or missing recipe fields (width_us is required only for pulse)')
        delay = clocks(entry['delay_us'], 'delay_us')
        width = clocks(entry['width_us'], 'width_us') if entry['mode'] == 'pulse' else None
        normalized_entry = dict(id=name, driver=entry['driver'], delay_us=delay/20,
                                mode=entry['mode'])
        if width is not None:
            normalized_entry['width_us'] = width/20
        if 'expected_notifications' in entry:
            expected = entry['expected_notifications']
            if type(expected) is not int or not 0 <= expected <= 1000:
                raise ValueError('expected_notifications must be an integer in [0, 1000]')
            normalized_entry['expected_notifications'] = expected
        else:
            if entry['observed_only'] is not True:
                raise ValueError('observed_only must be true')
            normalized_entry['observed_only'] = True
        normalized.append(normalized_entry)
    return dict(schema=SCHEMA, cases=normalized)


def compile_plan(recipe):
    """Deterministically expand user input; do not infer successful outcomes."""
    recipe = normalize_recipe(recipe)
    baseline = json.loads((HERE/'plan.json').read_text())
    fields = ('preserved_flex_v3_baseline', 'kernel_base', 'source_variants',
              'driver_source_sha256', 'core_clock_hz', 'bus_half_period_core_cycles',
              'source_phase_ns', 'hardware_profile', 'engine', 'pin_mapping', 'writable_mask',
              'peer_uart', 'device_configuration', 'model_assumptions', 'measurement_fixture', 'not_established')
    plan = {key:copy.deepcopy(baseline[key]) for key in fields}
    plan['measurement_fixture']['horizon'] = ('5000us explicit idle exceeds the latest supported falling edge at 4000us plus up to 2us recognition, even ignoring bus clocks. IRQ services also advance bus clocks and must settle before completion.')
    plan.update(schema='short-pulse-reusable-plan-v1',
                status='declared_before_new_DUT_execution',
                declared_boot_count=len(recipe['cases']), fresh_guest_per_case=True,
                anchor=ANCHOR,
                scope='Fixed MCP23017 fixture, 20MHz core, same two historical drivers and real-kernel GPIO application; this does not configure arbitrary devices or boundaries.',
                prediction_policy='Only explicit notification counts are user predictions. Observed-only entries carry no notification expectation. The initial zero INTFA is a stimulus-placement invariant.',
                cases=[])
    for entry in recipe['cases']:
        delay = clocks(entry['delay_us'], 'delay_us')
        width = clocks(entry['width_us'], 'width_us') if entry['mode'] == 'pulse' else None
        has_prediction = 'expected_notifications' in entry
        expected = {'notifications':entry['expected_notifications']} if has_prediction else {}
        case = dict(id=entry['id'], driver=entry['driver'], condition='late',
                    position='relative_to_first_intfa_ack', delay_us=delay/20, delay_clocks=delay,
                    output_mode=entry['mode'], pulse_width_us=None if width is None else width/20,
                    pulse_width_clocks=width,
                    expected_rising_edges=int(entry['mode'] != 'none'),
                    expected_falling_edges=int(entry['mode'] == 'pulse'), expected_first_intfa=0,
                    prediction_mode='predeclared' if has_prediction else 'observed_only',
                    expected={entry['driver']:expected},
                    all_driver_placement_constraints=dict(anchor=ANCHOR,
                        minimum_delta_ps=delay*50000, maximum_delta_ps=delay*50000+2000000),
                    old_placement_constraints=dict(strictly_after='first_intfa_snapshot'),
                    pulse_duration_contract='Observed high interval must equal pulse_width_clocks * 50000ps exactly. Delay includes up to 2us of fixed trigger recognition latency.')
        plan['cases'].append(case)
    return plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    create = sub.add_parser('create', help='write one explicit case to a new JSON recipe')
    create.add_argument('--id', required=True)
    create.add_argument('--driver', required=True, choices=('old', 'complete_fix'))
    create.add_argument('--delay-us', required=True)
    create.add_argument('--mode', choices=('pulse', 'persistent', 'none'), default='pulse')
    create.add_argument('--width-us')
    expectations = create.add_mutually_exclusive_group(required=True)
    expectations.add_argument('--expect-notifications', type=int)
    expectations.add_argument('--observed-only', action='store_true')
    create.add_argument('--output', required=True, type=Path)
    check = sub.add_parser('validate', help='validate and show the compiled case plan without simulation')
    check.add_argument('recipe', type=Path)
    args = parser.parse_args()
    if args.command == 'validate':
        print(json.dumps(compile_plan(json.loads(args.recipe.read_text())), indent=2))
        return
    entry = dict(id=args.id, driver=args.driver, delay_us=args.delay_us, mode=args.mode)
    if args.width_us is not None:
        entry['width_us'] = args.width_us
    if args.observed_only:
        entry['observed_only'] = True
    else:
        entry['expected_notifications'] = args.expect_notifications
    recipe = normalize_recipe(dict(schema=SCHEMA, cases=[entry]))
    compile_plan(recipe)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x') as stream:
        stream.write(json.dumps(recipe, indent=2)+'\n')
    print(str(args.output))


if __name__ == '__main__':
    main()
