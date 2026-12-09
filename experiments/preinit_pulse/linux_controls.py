# SPDX-License-Identifier: Apache-2.0
"""Reject copied evidence defects without editing or rerunning the Linux cases.

Usage: python3 -m experiments.preinit_pulse.linux_controls --run RUN_DIRECTORY

The baseline goes through the complete auditor, including boot-archive checks.
Each negative control replaces one JSON document only in memory. These checks
test evidence rejection, not extra DUT behavior or independent Linux boots.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
from unittest.mock import patch

from experiments.preinit_pulse import linux_run


def require(value, message):
    if not value:
        raise AssertionError(message)


def run_case(directory, spec, freeze):
    directory = Path(directory).resolve()
    original_read = linux_run.read
    baseline = linux_run.audit_case(directory, spec, freeze)
    require(baseline['status'] == 'qualified', 'controls need qualified source evidence')
    observations_path = directory/'wire/observations.json'
    execution_path = directory/'execution.json'
    observations = original_read(observations_path)
    execution = original_read(execution_path)
    controls = []

    def reject(name, path, value, expected_reason):
        replacement_path = path.resolve()

        def copied_read(requested):
            if Path(requested).resolve() == replacement_path:
                return copy.deepcopy(value)
            return original_read(requested)

        with patch.object(linux_run, 'read', side_effect=copied_read):
            try:
                linux_run.audit_case(directory, spec, freeze)
            except ValueError as error:
                require(expected_reason in str(error),
                        name+' rejected for an unintended reason: '+str(error))
                controls.append(dict(name=name, rejected=True, reason=str(error)))
            else:
                raise AssertionError('auditor accepted copied defect: '+name)

    changed = copy.deepcopy(observations)
    changed['armed_ps'] = changed['transfers'][0]['begin_ps']
    reject('claimed arm delayed until first kernel transfer', observations_path, changed,
           'claimed pre-arm epoch lacks public request/ACK evidence')

    changed = copy.deepcopy(observations)
    row = next(row for row in changed['pin_rows']
               if row['t_ps'] > changed['arm_completed_ps']+2_000_000)
    # Change a data bit, keeping the implementation's request toggle intact.
    row['ui_in'] ^= 1 if spec['implementation'] == 'tempo' else 2
    reject('loader data changed after arm', observations_path, changed, 'host changed after arm')

    changed = copy.deepcopy(observations)
    row = next(row for row in changed['pin_rows']
               if row['t_ps'] > changed['arm_completed_ps']+2_000_000 and row['uio_oe'] & 8)
    # Preserve latch/input consistency so this tests the busy/idle waveform
    # comparison, rather than merely an inconsistent resolved-input alias.
    row['uio_out'] ^= 8
    row['uio_in'] ^= 8
    reject('concurrent UART bit differs from its isolated reference', observations_path, changed,
           'concurrent UART value/OE/edge trace differs from isolated run')

    changed = copy.deepcopy(observations)
    changed['program']['engines'][1]['words'][0] ^= 1
    reject('claimed loaded program differs from frozen program', observations_path, changed,
           'observed program identity differs')

    changed = copy.deepcopy(observations)
    del changed['transfers'][0]
    reject('first kernel configuration transfer omitted', observations_path, changed,
           'transport/transfer inventory differs')

    changed = copy.deepcopy(execution)
    digest = changed['kernel_sha256']
    changed['kernel_sha256'] = ('0' if digest[0] != '0' else '1')+digest[1:]
    reject('executed kernel identity differs from frozen binary', execution_path, changed,
           'execution binary identity differs: kernel_sha256')

    # A soundly observed unfavorable outcome must remain publishable. Changing
    # only the expected count cannot turn evidence into a qualification error.
    contrary = copy.deepcopy(spec)
    contrary['expected_notifications'] = baseline['actual_notifications']+1
    result = linux_run.audit_case(directory, contrary, freeze)
    require(result['status'] == 'qualified' and result['expectation_outcome'] == 'mismatch' and
            result['actual_notifications'] == baseline['actual_notifications'],
            'an unfavorable notification result was not retained as qualified evidence')
    return dict(id=spec['id'], baseline_status=baseline['status'],
                baseline_expectation_outcome=baseline['expectation_outcome'],
                rejected_controls=controls,
                expectation_policy=dict(passed=True, status=result['status'],
                    expectation_outcome=result['expectation_outcome'],
                    expected_notifications=result['expected_notifications'],
                    actual_notifications=result['actual_notifications']))


def run(directory):
    directory = Path(directory).resolve()
    freeze = linux_run.read(directory/'freeze.json')
    require(freeze['cases'] == linux_run.CASES, 'wrong retained four-case matrix')
    reports = [run_case(directory/spec['id'], spec, freeze) for spec in freeze['cases']]
    return dict(schema='preinit-linux-observer-controls-v1', status='passed',
                run_directory=str(directory),
                control_source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                freeze_sha256=hashlib.sha256((directory/'freeze.json').read_bytes()).hexdigest(),
                cases=reports, rejected_controls=sum(len(case['rejected_controls']) for case in reports),
                expectation_policy_checks=len(reports),
                original_evidence_modified=False, additional_linux_boots=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.run), indent=2))


if __name__ == '__main__':
    main()
