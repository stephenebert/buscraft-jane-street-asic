# SPDX-License-Identifier: Apache-2.0
"""Qualify reusable pulse evidence independently of the recipe compiler.

The supported experiment retains the fixed historical MCP23017 fixture and
first INTFA read-address ACK anchor. This module reuses the original public
wire, loader, device-contract and UART observers with the two previously
reviewed, hash-pinned observer corrections. Predictions never supply measured
outcomes: a valid disagreement remains qualified evidence and fails acceptance.
"""
import argparse
from decimal import Decimal, InvalidOperation
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

from experiments.short_pulse_linux import audit as base
from experiments.short_pulse_linux import audit_repaired as repair

ROOT = Path(__file__).resolve().parents[2]
READ = base.read
REQUIRE = base.require
SHA = base.sha
ORIGINAL_PLAN_SHA256 = 'e872ecacf8b399bd2a76a4e747c80e2170a3c0661451ae2f748fcc398e5332ce'
ANCHOR = 'first service INTFA snapshot, coincident with read-address ACK falling edge'


def microsecond_clocks(value):
    REQUIRE(not isinstance(value, bool) and isinstance(value, (int, float, str)), 'invalid recipe time type')
    try:
        clocks = Decimal(str(value)) * 20
    except InvalidOperation as error:
        raise ValueError('invalid recipe time') from error
    REQUIRE(clocks.is_finite() and clocks == clocks.to_integral_value() and 1 <= clocks <= 40000,
            'recipe time must be 0.05..2000 us in 0.05 us steps')
    return int(clocks)


def validate_recipe_plan(recipe, plan):
    """Check the requested measurement and prediction independently of compilation."""
    REQUIRE(type(recipe) is dict and set(recipe) == {'schema', 'cases'} and
            recipe['schema'] == 'short-pulse-recipe-v1', 'unsupported recipe schema or fields')
    REQUIRE(plan['schema'] == 'short-pulse-reusable-plan-v1', 'unsupported compiled plan schema')
    requests = recipe['cases']; cases = plan['cases']
    REQUIRE(isinstance(requests, list) and 1 <= len(requests) <= 20 and len(requests) == len(cases),
            'recipe requires 1..20 explicit boots')
    REQUIRE(plan['declared_boot_count'] == len(cases), 'declared boot count differs from recipes')
    REQUIRE(len({case['id'] for case in requests}) == len(requests), 'duplicate recipe id')
    REQUIRE(len({case['id'] for case in cases}) == len(cases), 'duplicate compiled case id')
    REQUIRE(plan['hardware_profile'] == 'flex-v3' and plan['engine'] == 1 and
            plan['pin_mapping'] == [6, 4, 1, 7] and plan['writable_mask'] == 4,
            'unsupported recipe hardware or trigger route')
    REQUIRE(plan['core_clock_hz'] == 20000000 and plan['bus_half_period_core_cycles'] == 100 and
            plan['source_phase_ns'] == 0, 'unsupported recipe clock or bus phase')
    REQUIRE(plan['anchor'] == ANCHOR, 'unsupported transaction anchor')
    REQUIRE(plan['measurement_fixture']['idle_query_count'] == 1000 and
            plan['measurement_fixture']['idle_query_core_cycles'] == 100,
            'query horizon changed')
    baseline_path = ROOT/'experiments/short_pulse_linux/plan.json'
    REQUIRE(SHA(baseline_path) == ORIGINAL_PLAN_SHA256, 'original matrix declaration changed')
    baseline = READ(baseline_path)
    fixed_fields = ('preserved_flex_v3_baseline', 'kernel_base', 'source_variants', 'driver_source_sha256',
                    'peer_uart', 'device_configuration', 'model_assumptions', 'not_established')
    for field in fixed_fields:
        REQUIRE(plan[field] == baseline[field], 'fixed fixture fact or limit changed: '+field)
    REQUIRE({key:value for key,value in plan['measurement_fixture'].items() if key != 'horizon'} ==
            {key:value for key,value in baseline['measurement_fixture'].items() if key != 'horizon'},
            'fixed measurement fixture changed')
    for request, spec in zip(requests, cases):
        REQUIRE(type(request) is dict and type(request['id']) is str and
                re.fullmatch(r'[a-z][a-z0-9_-]{0,47}', request['id']) is not None,
                'unsafe recipe id')
        driver = request['driver']; mode = request['mode']
        REQUIRE(driver in ('old', 'complete_fix') and mode in ('pulse', 'persistent', 'none'),
                'unsupported driver or pulse mode')
        REQUIRE(('expected_notifications' in request) != ('observed_only' in request),
                'declare exactly one prediction field')
        allowed = {'id', 'driver', 'delay_us', 'mode'} | ({'width_us'} if mode == 'pulse' else set())
        allowed |= {'expected_notifications'} if 'expected_notifications' in request else {'observed_only'}
        REQUIRE(set(request) == allowed, 'unknown or missing recipe fields')
        delay = microsecond_clocks(request['delay_us'])
        width = microsecond_clocks(request['width_us']) if mode == 'pulse' else None
        REQUIRE(mode == 'pulse' or 'width_us' not in request, 'width supplied for non-pulse case')
        REQUIRE(spec['id'] == request['id'] and spec['driver'] == driver and spec['output_mode'] == mode,
                'compiled case does not identify its recipe')
        REQUIRE(spec['condition'] == 'late' and spec['delay_clocks'] == delay and
                spec['pulse_width_clocks'] == width, 'compiled timing differs from request')
        REQUIRE(Decimal(str(spec['delay_us'])) * 20 == delay and
                (width is None and spec['pulse_width_us'] is None or width is not None and
                 Decimal(str(spec['pulse_width_us'])) * 20 == width), 'compiled human-readable timing differs')
        REQUIRE(spec['expected_rising_edges'] == int(mode != 'none') and
                spec['expected_falling_edges'] == int(mode == 'pulse') and spec['expected_first_intfa'] == 0,
                'compiled event-shape or initial-status contract differs')
        bounds = spec['all_driver_placement_constraints']
        REQUIRE(bounds['anchor'] == ANCHOR and bounds['minimum_delta_ps'] == delay * 50000 and
                bounds['maximum_delta_ps'] == delay * 50000 + 2000000,
                'compiled placement bound differs from fixed recognition allowance')
        old_bounds = spec['old_placement_constraints']
        REQUIRE(old_bounds.get('strictly_after') == 'first_intfa_snapshot' and
                old_bounds.get('strictly_before') is None, 'unsupported old-driver placement constraint')
        prediction = request.get('expected_notifications')
        observed_only = request.get('observed_only', False)
        REQUIRE(type(observed_only) is bool, 'observed_only must be Boolean')
        REQUIRE(('expected_notifications' in request) != observed_only,
                'declare either expected_notifications or explicit observed_only')
        if observed_only:
            REQUIRE(spec['prediction_mode'] == 'observed_only' and spec['expected'] == {driver: {}},
                    'observed-only case acquired a success prediction')
        else:
            REQUIRE(type(prediction) is int and 0 <= prediction <= 1000,
                    'expected notifications must be an integer in [0,1000]')
            REQUIRE(spec['prediction_mode'] == 'predeclared' and spec['expected'] == {driver: {'notifications': prediction}},
                    'compiled prediction differs from declared recipe')


def validate_inventory(plan, suite):
    expected = {(case['driver'], case['id']) for case in plan['cases']}
    observed = [(case['variant'], case['case_id']) for case in suite['cases']]
    REQUIRE(len(expected) == plan['declared_boot_count'] and len(observed) == len(expected) and
            set(observed) == expected, 'recipe inventory missing, duplicated or unexpected')
    REQUIRE(suite['status'] == 'executed' and suite['sources_unchanged'] is True and
            suite['binaries_unchanged'] is True and suite['declarations_unchanged'] is True and suite['errors'] == [] and
            suite['expected_case_count'] == len(expected), 'execution incomplete or inputs changed')


def observe(obs, variant, spec, console, isolated):
    """Retain every original wire check and separate qualification from expectation."""
    with repair.adapted() as (observer, _):
        result = observer(obs, variant, spec, console, isolated)
    REQUIRE(result['first_intf_bytes'][0] == 0, 'fixed anchor initial INTFA was not zero')
    result['prediction_mode'] = spec['prediction_mode']
    result['expectation_outcome'] = ('observed_only' if spec['prediction_mode'] == 'observed_only' else
                                   'mismatch' if result['discrepancies'] else 'matched')
    return result


def audit(directory, observations_only=False):
    directory = Path(directory)
    recipe = READ(directory/'recipe.json'); plan = READ(directory/'plan.json')
    freeze = READ(directory/'plan-freeze.json'); manifest = READ(directory/'source-manifest.json')
    REQUIRE(freeze.get('execution_authorized') is True and
            freeze['recipe_sha256'] == SHA(directory/'recipe.json') and
            freeze['plan_sha256'] == SHA(directory/'plan.json'), 'recipe/plan differs from pre-execution freeze')
    REQUIRE(freeze.get('source_manifest') == manifest, 'sources not bound to pre-execution freeze')
    REQUIRE(re.fullmatch(r'sha256:[0-9a-f]{64}', freeze.get('runtime_image', '')) is not None,
            'runtime lacks immutable image identity')
    REQUIRE(re.fullmatch(r'[0-9a-f]{40}', freeze.get('source_parent_commit', '')) is not None,
            'source parent commit missing; new files are identified by frozen source manifest')
    for name, digest in manifest.items():
        REQUIRE(not Path(name).is_absolute() and '..' not in Path(name).parts, 'unsafe source path')
        REQUIRE(SHA(directory/'sources'/name) == digest, 'source snapshot drift: '+name)
    # Every module executed by the independent observer must be the frozen one.
    required = ('experiments/short_pulse_linux/'+name for name in (
        'audit_recipe.py', 'test_recipe_audit.py', 'recipe.py', 'run_recipe.py', 'prepare_recipe.py', 'reproduce_recipe.sh',
        'audit.py', 'audit_repaired.py', 'startup_adapter.py', 'program.py', 'bench.py', 'run.py',
        'guest.c', 'plan.json', 'prediction-notes.md'))
    REQUIRE(all(name in manifest for name in required), 'reusable experiment source omitted from freeze')
    for name in ('experiments/short_pulse_linux/audit_recipe.py',
                 'experiments/short_pulse_linux/audit.py', 'experiments/short_pulse_linux/audit_repaired.py',
                 'experiments/short_pulse_linux/startup_adapter.py',
                 'experiments/linux_integration/audit.py', 'experiments/linux_integration/provenance.py',
                 'experiments/race_window/audit_console.py', 'experiments/race_window/audit.py'):
        REQUIRE(SHA(ROOT/name) == manifest[name], 'executed audit helper differs from frozen helper: '+name)
    REQUIRE(manifest['experiments/short_pulse_linux/plan.json'] == ORIGINAL_PLAN_SHA256,
            'original twenty-case baseline plan changed')
    repair.check_helpers(manifest)
    validate_recipe_plan(recipe, plan)
    programs = READ(directory/'programs.json')
    REQUIRE(freeze['programs_sha256'] == SHA(directory/'programs.json'), 'firmware catalog differs from freeze')
    REQUIRE(set(programs['cases']) == {case['id'] for case in plan['cases']}, 'firmware catalog inventory differs')
    for record in [programs['uart'], *programs['cases'].values()]:
        REQUIRE(isinstance(record['words'], list) and 1 <= len(record['words']) <= 128 and
                all(type(word) is int and 0 <= word <= 65535 for word in record['words']), 'invalid frozen image')
        REQUIRE(base.image_sha(record['words']) == record['sha256'], 'frozen image hash mismatch')
    REQUIRE(len(programs['uart']['words']) == 101, 'UART program capacity changed')
    inputs = READ(directory/'input-binaries.json')
    REQUIRE({k:v for k,v in inputs.items() if k != 'artifact_directory'} ==
            {k:v for k,v in freeze['input_binaries'].items() if k != 'artifact_directory'}, 'binary identity receipt differs')
    suite = READ(directory/'execution-summary.json'); validate_inventory(plan, suite)
    specs = {case['id']:case for case in plan['cases']}; results = []; failures = []
    normalizations = []
    for execution in suite['cases']:
        name = execution['variant']+'-'+execution['case_id']; case = directory/name
        try:
            REQUIRE(READ(case/'execution.json') == execution, 'suite/case receipt mismatch')
            REQUIRE(execution['simulator_passed'] and execution['qemu_exit'] == execution['simulator_exit'] == 0 and
                    not execution['infrastructure_error'], 'execution failed')
            for key in ('kernel_sha256', 'fixture_sha256', 'guest_sha256'):
                REQUIRE(execution[key] == inputs[key], 'case binary receipt differs: '+key)
            if not observations_only:
                REQUIRE(SHA(case/'initramfs.cpio.gz') == execution['initramfs_sha256'], 'initramfs identity mismatch')
                archive = base.cpio_files(gzip.decompress((case/'initramfs.cpio.gz').read_bytes()))
                expected_files = {'kernel_fixture.ko':inputs['fixture_sha256'], 'guest':inputs['guest_sha256'],
                                  'regmap-i2c.ko':inputs['regmap_sha256'], **inputs['driver_modules'][execution['variant']]}
                for fname, digest in expected_files.items():
                    REQUIRE(SHA(case/'rootfs'/fname) == digest and hashlib.sha256(archive[fname]).hexdigest() == digest,
                            'rootfs/archive binary mismatch: '+fname)
                REQUIRE(('/guest '+specs[execution['case_id']]['condition']).encode() in archive['init'],
                        'wrong guest condition in initramfs')
            obs = READ(case/'wire/observations.json'); isolated = READ(case/'wire/uart-isolated.json')
            frozen_program = programs['cases'][execution['case_id']]
            REQUIRE(obs['program_words'] == frozen_program['words'] and
                    obs['program_sha256'] == frozen_program['sha256'], 'trigger differs from frozen program')
            REQUIRE(obs['short_pulse']['uart_program_words'] == programs['uart']['words'] and
                    obs['short_pulse']['uart_program_sha256'] == programs['uart']['sha256'], 'UART differs from frozen program')
            REQUIRE(base.interface(obs) == base.interface(execution) == base.interface(suite) == base.interface(freeze),
                    'hardware profile or engine receipt mismatch')
            REQUIRE(all(name in manifest for name in ('src/flex_top.v', 'src/flex_loader.v', 'src/flex_core.v')),
                    'flex-v3 RTL absent from frozen sources')
            console = (case/'console.log').read_text()
            _, changes = repair.console_adapter.normalize_console(console)
            if changes:
                normalizations.append(dict(case=name, raw_console_sha256=SHA(case/'console.log'), changes=changes))
            result = observe(obs, execution['variant'], specs[execution['case_id']], console, isolated)
            files = ['console.log', 'wire/observations.json', 'wire/uart-isolated.json', 'execution.json', 'commands.json']
            if not observations_only: files.append('initramfs.cpio.gz')
            result['evidence_sha256'] = {name:SHA(case/name) for name in files}
            results.append(result)
        except Exception as error:
            failures.append(dict(case=name, error=str(error)))
    discrepancies = [dict(case=result['variant']+'-'+result['case_id'], **d)
                     for result in results for d in result['discrepancies']]
    declared = sum(case['prediction_mode'] == 'predeclared' for case in results)
    return dict(schema='short-pulse-reusable-audit-v1', status='qualified' if not failures else 'qualification_failed',
                hardware_profile='flex-v3', engine=1, cases=results, qualification_failures=failures,
                prediction_discrepancies=discrepancies,
                prediction_comparison='incomplete' if failures else 'discrepancies' if discrepancies else
                    'all_declared_matched' if declared else 'observed_only',
                predeclared_cases=declared,
                observed_only_cases=sum(case['prediction_mode'] == 'observed_only' for case in results),
                recipe_sha256=SHA(directory/'recipe.json'), plan_sha256=SHA(directory/'plan.json'),
                source_manifest_sha256=SHA(directory/'source-manifest.json'), programs_sha256=SHA(directory/'programs.json'),
                qualified_cases=len(results), uart_comparisons=len(results),
                complete_uart_frames=sum(result['uart']['complete_frames'] for result in results),
                runtime_image=freeze['runtime_image'], source_parent_commit=freeze['source_parent_commit'],
                source_identity_note='The parent commit is context; exact executed files, including new files, are bound by the frozen source manifest.',
                observation_reaudit_only=bool(observations_only), omitted_boot_binaries_rechecked=not observations_only,
                observer_corrections=dict(frozen_before_this_execution=True, startup_adapter_sha256=repair.STARTUP_SHA256,
                    console_normalizer_sha256=repair.NORMALIZER_SHA256, console_normalizations=normalizations,
                    development_origin='Reviewed corrections developed after original twenty-case execution; original failures retained there.'),
                limits=plan['not_established'])


def report_markdown(report):
    lines = ['# Short-pulse Linux regression', '',
             'Fixture qualification: **'+report['status']+'**. Declared expectations: **'+
             report['prediction_comparison']+'**. Observed-only cases have no success prediction.', '',
             '| Case / driver | Delay / width (us) | Fixture | Notifications | Expectation | GPIO read | Pending IRQ | UART frames |',
             '|---|---:|---|---:|---|---|---:|---:|']
    for case in report['cases']:
        width = 'n/a' if case['actual_pulse_width_ps'] is None else f"{case['actual_pulse_width_ps']/1e6:g}"
        prediction = case['predicted'].get('notifications')
        expectation = case['expectation_outcome'] + (f' (expected {prediction})' if prediction is not None else '')
        lines.append(f"| {case['case_id']} / {case['variant']} | {case['delay_us']} / {width} | {case['qualification']} | "
                     f"{case['observed']['notifications']} | {expectation} | "
                     f"{'completed' if case['observed']['post_read_done'] else 'blocked'} | "
                     f"{case['observed']['pending']} | {case['uart']['complete_frames']} |")
    lines += ['', 'Each UART value, output-enable and edge-time trace is compared against a separate isolated run of equal duration.',
              'Partial final frames are not counted as complete frames.', '',
              'These are RTL results for the pinned historical drivers and ideal digital MCP23017 model. '
              'The common anchor is the first INTFA read-address ACK falling edge. Linux execution and IPC waiting '
              'do not advance chip clocks; declared bus transfers and query idles do. No SDF, pad, board or silicon '
              'measurements; no claim of a newly discovered current Linux defect or a comparative debugging advantage.', '']
    if report['observation_reaudit_only']:
        lines += ['This report re-audits retained observations and identities. Omitted boot binaries were not rechecked.', '']
    if report['qualification_failures']:
        lines += ['Fixture failures (not driver findings):', '', '```json', json.dumps(report['qualification_failures'], indent=2), '```', '']
    if report['prediction_discrepancies']:
        lines += ['Retained disagreements with predictions:', '', '```json', json.dumps(report['prediction_discrepancies'], indent=2), '```', '']
    return '\n'.join(lines)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--report-md', type=Path)
    parser.add_argument('--observations-only', action='store_true')
    parser.add_argument('--controls', action='store_true')
    args = parser.parse_args()
    REQUIRE(not args.output.exists() and (args.report_md is None or not args.report_md.exists()), 'refusing existing report')
    try:
        if args.controls:
            from experiments.short_pulse_linux.test_recipe_audit import run
            result = run(args.directory)
        else:
            result = audit(args.directory, args.observations_only)
    except Exception as error:
        result = dict(schema='short-pulse-reusable-audit-v1', status='qualification_failed', error=str(error))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2)+'\n')
    if args.report_md is not None and 'cases' in result:
        args.report_md.parent.mkdir(parents=True, exist_ok=True)
        args.report_md.write_text(report_markdown(result))
    print(json.dumps({key:result[key] for key in ('status', 'prediction_comparison', 'qualified_cases',
          'observed_only_cases', 'complete_uart_frames', 'rejected_count', 'error') if key in result}))
    if result['status'] not in ('qualified', 'passed'): sys.exit(1)
    if result.get('prediction_discrepancies'): sys.exit(2)
