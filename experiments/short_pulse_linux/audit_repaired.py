# SPDX-License-Identifier: Apache-2.0
"""Two disclosed observer repairs over untouched frozen Linux pulse evidence.

1. OUT-then-DIR startup latency, replacing one hash-pinned assertion.
2. The previously documented exact printk suffix after complete RPC JSON,
   using the unchanged, hash-pinned historical console normalizer.

The original failed full audit and all raw files are required and preserved.
The plan, programs, binary inputs and predictions are never modified.
The repairs originated after the first run began. A subsequent reproduction
may include them in its source freeze; its receipt identifies that distinction.
"""
import argparse
import copy
from contextlib import contextmanager
import hashlib
import importlib
import importlib.util
import json
from pathlib import Path
import sys

from experiments.short_pulse_linux import audit as frozen
from experiments.race_window import audit_console as console_adapter

STARTUP_SHA256 = '989d4170d220fbaf529a3a3d353e057560c04cb658f4e4dbe5e758c08c21666f'
NORMALIZER_SHA256 = '9663eefbda050034b71950961bfcee104545e7d647366c936ed2621b3258190d'
NORMALIZER_BASE_SHA256 = '9635b542d30707c198083436f183a73ab66e55551c1858f4b249a481a09366dc'
startup_path = Path(__file__).with_name('startup_adapter.py')
frozen.require(frozen.sha(startup_path) == STARTUP_SHA256, 'startup adapter differs from retained repair01')
module_spec = importlib.util.spec_from_file_location('pulse_startup_adapter', startup_path)
startup = importlib.util.module_from_spec(module_spec)
module_spec.loader.exec_module(startup)
ORIGINAL_OBSERVER = frozen.audit_observations


def check_helpers(manifest=None):
    frozen.require(frozen.sha(Path(console_adapter.__file__)) == NORMALIZER_SHA256,
                   'exact console normalizer hash changed')
    frozen.require(frozen.sha(Path(console_adapter.frozen.__file__)) == NORMALIZER_BASE_SHA256,
                   'console normalizer base helper changed')
    if manifest is not None:
        frozen.require(manifest['experiments/race_window/audit_console.py'] == NORMALIZER_SHA256 and
                       manifest['experiments/race_window/audit.py'] == NORMALIZER_BASE_SHA256,
                       'console helper was not among frozen source identities')


@contextmanager
def adapted():
    check_helpers()
    frozen.require(frozen.audit_observations is ORIGINAL_OBSERVER, 'nested or replaced original observer')
    observer, patched_sha = startup.repaired_observer()
    def observed(obs, variant, spec, console, isolated):
        normalized, changes = console_adapter.normalize_console(console)
        result = observer(obs, variant, spec, normalized, isolated)
        result['startup_output_enable'] = startup.startup_measurement(obs)
        result['console_suffix_changes'] = len(changes)
        return result
    frozen.audit_observations = observed
    try:
        yield observed, patched_sha
    finally:
        frozen.audit_observations = ORIGINAL_OBSERVER


def normalizations(directory):
    result = []
    for case in frozen.read(directory/'execution-summary.json')['cases']:
        name = case['variant']+'-'+case['case_id']
        path = directory/name/'console.log'
        raw = path.read_bytes()
        normalized, changes = console_adapter.normalize_console(raw.decode('utf-8'))
        if changes:
            result.append(dict(case=name, raw_console_sha256=hashlib.sha256(raw).hexdigest(),
                               normalized_console_utf8_sha256=hashlib.sha256(normalized.encode()).hexdigest(),
                               raw_file_unchanged=True, changes=changes))
    return result


def validate_original(directory, original_path, changes):
    original = frozen.read(original_path)
    manifest = frozen.read(directory/'source-manifest.json')
    check_helpers(manifest)
    frozen.require(manifest['experiments/short_pulse_linux/audit.py'] == startup.ORIGINAL_SHA256,
                   'wrong frozen original auditor')
    frozen.require(original['status'] == 'qualification_failed', 'original failed full audit must be retained')
    frozen.require(original['plan_sha256'] == frozen.sha(directory/'plan.json') and
                   original['source_manifest_sha256'] == frozen.sha(directory/'source-manifest.json') and
                   original['programs_sha256'] == frozen.sha(directory/'programs.json'),
                   'original full audit belongs to different inputs')
    failures = original['qualification_failures']
    allowed = lambda message: message == startup.ORIGINAL_ERROR or message.startswith('Extra data: line 1 column ')
    frozen.require(failures and all(allowed(item['error']) for item in failures),
                   'original audit contains failure outside the two exact repair classes')
    extra_cases = {item['case'] for item in failures if item['error'].startswith('Extra data: line 1 column ')}
    frozen.require(extra_cases == {item['case'] for item in changes},
                   'original JSON failure cases do not exactly equal known suffix collision cases')
    suite = frozen.read(directory/'execution-summary.json')
    names = {case['variant']+'-'+case['case_id'] for case in suite['cases']}
    failed_names = {item['case'] for item in failures}
    passed_names = {item['variant']+'-'+item['case_id'] for item in original['cases']}
    frozen.require(len(failures) == len(failed_names) and not failed_names & passed_names and
                   failed_names | passed_names == names and len(names) == 20,
                   'original audit does not cover exact full matrix')
    return original


def audit(directory, original_report):
    directory = Path(directory); original_report = Path(original_report)
    changes = normalizations(directory)
    original = validate_original(directory, original_report, changes)
    manifest = frozen.read(directory/'source-manifest.json')
    adapter_key = 'experiments/short_pulse_linux/audit_repaired.py'
    pre_frozen = adapter_key in manifest
    if pre_frozen:
        frozen.require(manifest[adapter_key] == frozen.sha(Path(__file__)),
                       'executed repair adapter differs from pre-execution source freeze')
    original_sha = frozen.sha(original_report)
    raw_sha = {item['case']:item['raw_console_sha256'] for item in changes}
    with adapted() as (_, patched_sha):
        report = frozen.audit(directory)
    frozen.require(frozen.sha(original_report) == original_sha, 'original failed report was modified')
    frozen.require(all(frozen.sha(directory/name/'console.log') == digest for name, digest in raw_sha.items()),
                   'raw collided console changed')
    report['post_execution_auditor_repair'] = dict(
        declared_after_first_observation=not pre_frozen,
        adapter_was_frozen_for_this_run=pre_frozen,
        development_origin='The startup assertion repair and composition with the existing console normalizer were developed after the first twenty-case experiment began; its original failures are retained.',
        original_auditor_sha256=startup.ORIGINAL_SHA256,
        original_full_audit_sha256=original_sha,
        original_full_audit_status=original['status'],
        original_failure_count=len(original['qualification_failures']),
        adapter_sha256=frozen.sha(Path(__file__)), startup_adapter_sha256=STARTUP_SHA256,
        executed_in_memory_auditor_sha256=patched_sha,
        startup=dict(reason='The frozen assertion incorrectly equated START acknowledgement with completion of firmware DIR.',
                     original_assertion=startup.OLD_ASSERTION, replacement_assertion=startup.NEW_ASSERTION,
                     maximum_enable_latency_ps=100002,
                     basis='flex_core START resets execution; OUT 0 and DIR 4 execute on the next two instruction edges. The observer permits at most two 50ns clocks plus 2ps recorder settle after arm completion, with GPA0 low throughout startup and continuous event OE thereafter.'),
        console=dict(normalizer_sha256=NORMALIZER_SHA256, normalizer_base_sha256=NORMALIZER_BASE_SHA256,
                     exact_allowed_suffix=console_adapter.SUFFIX,
                     rule='Split only this exact suffix after a complete LI_REQUEST/LI_RESPONSE JSON object; preserve JSON bytes and reject any other trailing content.',
                     changed_line_count=sum(len(item['changes']) for item in changes), normalizations=changes,
                     normalization_only_in_memory=True),
        modified_files_in_frozen_run=[], predictions_changed=False, simulation_rerun=False,
        scope='Two observer corrections; any unrelated provenance, pulse, kernel, device-contract or UART failure still fails qualification.')
    return report


def controls(directory, original_report):
    directory = Path(directory)
    baseline = audit(directory, original_report)
    frozen.require(baseline['status'] == 'qualified', 'controls require repaired full audit to qualify')
    tests = importlib.import_module('experiments.short_pulse_linux.test_audit')
    old_observer = tests.audit_observations
    with adapted() as (observer, _):
        tests.audit_observations = observer
        try: report = tests.run(directory)
        finally: tests.audit_observations = old_observer
    spec = next(s for s in frozen.read(directory/'plan.json')['cases']
                if s['delay_clocks'] == 200 and s['pulse_width_clocks'] == 1000)
    case = directory/('old-'+spec['id'])
    obs = frozen.read(case/'wire/observations.json')
    isolated = frozen.read(case/'wire/uart-isolated.json')
    console, _ = console_adapter.normalize_console((case/'console.log').read_text())
    negative = []; positive = []
    with adapted() as (observer, _):
        reference = observer(obs, 'old', spec, console, isolated)
        def reject(name, changed=obs, text=console):
            try: observer(changed, 'old', spec, text, isolated)
            except (ValueError, KeyError, IndexError, TypeError) as error:
                negative.append(dict(name=name, rejected=True, reason=str(error)))
            else: raise AssertionError('adapter control accepted invalid evidence: '+name)

        changed = copy.deepcopy(obs)
        for row in changed['pin_rows']:
            if obs['arm_completed_ps'] <= row['t_ps'] <= obs['arm_completed_ps']+100002:
                row['uio_oe'] &= ~2; row['output_mask'] &= ~4
        reject('delay initial DIR beyond two startup clocks', changed=changed)
        changed = copy.deepcopy(obs)
        first = next(row for row in changed['pin_rows'] if row['t_ps'] >= obs['arm_completed_ps'] and row['uio_oe'] & 2)
        row = next(row for row in changed['pin_rows'] if row['t_ps'] > first['t_ps'])
        row['uio_oe'] &= ~2; row['output_mask'] &= ~4
        reject('drop event OE after initial DIR before pulse', changed=changed)
        changed = copy.deepcopy(obs)
        row = next(row for row in changed['pin_rows'] if row['t_ps'] >= obs['arm_completed_ps'])
        row['gpa0'] = row['event'] = 1; row['uio_in'] |= 2
        reject('introduce event while startup output is disabled', changed=changed)

        def suffix(prefix, tail, transform=lambda value:value):
            lines = console.splitlines(keepends=True)
            index = next(i for i, line in enumerate(lines) if line.startswith(prefix))
            line = lines[index].rstrip('\r\n')
            body = line[len(prefix):]
            body = transform(body)
            lines[index] = prefix+body+tail+'\n'
            return ''.join(lines)
        for prefix in ('LI_REQUEST ', 'LI_RESPONSE '):
            changed_text = suffix(prefix, console_adapter.SUFFIX)
            observed = observer(obs, 'old', spec, changed_text, isolated)
            frozen.require(observed['observed'] == reference['observed'] and
                           observed['uart'] == reference['uart'] and observed['console_suffix_changes'] == 1,
                           'known-suffix repair changed result')
            positive.append(dict(name='exact known suffix after '+prefix.strip(), passed=True))
        reject('unknown suffix after complete RPC JSON', text=suffix('LI_RESPONSE ', 'unknown printk'))
        reject('extra text after known suffix', text=suffix('LI_RESPONSE ', console_adapter.SUFFIX+' EXTRA'))
        reject('second JSON object before known suffix', text=suffix('LI_RESPONSE ', '{}'+console_adapter.SUFFIX))
        def changed_json(body):
            value = json.loads(body); value['id'] += 1
            return json.dumps(value, separators=(',', ':'))
        reject('changed complete JSON hidden behind known suffix', text=suffix('LI_RESPONSE ', console_adapter.SUFFIX, changed_json))
    report['negative_controls'].extend(negative); report['rejected_count'] += len(negative)
    report['positive_controls'].extend(positive)
    report['post_execution_adapter_negative_controls'] = negative
    report['post_execution_adapter_positive_controls'] = positive
    report['post_execution_auditor_repair'] = baseline['post_execution_auditor_repair']
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('directory', type=Path)
    parser.add_argument('--original-report', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--controls', action='store_true')
    args = parser.parse_args(); frozen.require(not args.output.exists(), 'refusing existing repair report')
    report = (controls if args.controls else audit)(args.directory, args.original_report)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps({key:report[key] for key in ('status', 'qualification_failures', 'prediction_discrepancies', 'rejected_count') if key in report}))
    if report['status'] not in ('qualified', 'passed'): sys.exit(1)
