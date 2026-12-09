#!/usr/bin/env python3
"""Manually finish only a timed-out advance_extra control; preserve the failed run."""
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

TARGET = 'control-advance_extra'
RUNNER = 'source/experiments/reply_sequence_routed/run.py'


def need(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def validate(prior):
    report, declaration = read(prior/'result.json'), read(prior/'declaration.json')
    need(report['status'] == 'failed', 'original run must already be terminal failed')
    need(report['declaration_sha256'] == sha(prior/'declaration.json'), 'original declaration changed')
    need(sha(prior/'input-manifest.json') == declaration['input_manifest_sha256'] and
         sha(prior/'inventory.json') == declaration['inventory_sha256'], 'original input/inventory binding changed')
    for name, item in read(prior/'input-manifest.json').items():
        need(sha(prior/name) == item['sha256'], 'original captured input changed: ' + name)
    for path, digest in declaration['tool_sha256'].items():
        need(sha(Path(path)) == digest, 'original tool changed: ' + path)
    need(sha(prior/'test.vvp') == report['compiled_sha256'], 'original compiled VVP changed')
    spec = importlib.util.spec_from_file_location('captured_full89_runner', prior/RUNNER)
    frozen = importlib.util.module_from_spec(spec); spec.loader.exec_module(frozen)
    cases = frozen.inventory(); reference = prior/'reference'; reference_report = read(reference/'result.json')
    frozen.check_reference(reference, reference_report, cases)
    need(read(prior/'inventory.json')['cases'] == cases, 'original inventory differs')
    rows = report['simulations']
    need([r['name'] for r in rows] == [c['name'] for c in cases], 'original full89 terminal inventory missing')
    failed = [r for r in rows if r['status'] != 'passed']
    need(len(failed) == 1 and failed[0]['name'] == TARGET and len(rows) - len(failed) == 88,
         'completion requires exactly88 passed and only advance_extra failed')
    need('TimeoutExpired(' in failed[0].get('error', '') and not failed[0]['captures'],
         'control did not fail solely before capture auditing with TimeoutExpired')
    need(len(report['failures']) == 1 and report['failures'][0]['name'] == TARGET and
         'TimeoutExpired(' in report['failures'][0]['error'], 'original failure inventory differs')
    timeout = read(prior/TARGET/'simulation-command.json')
    need(timeout.get('interrupted_or_timed_out') is True and timeout.get('exit_code') == -signal.SIGKILL and
         'TimeoutExpired(' in timeout.get('error', '') and
         timeout['log_sha256'] == sha(prior/TARGET/'simulation.log'), 'original retained timeout is not valid')
    need(read(prior/TARGET/'result.json') == failed[0], 'original failed case record differs')
    need(len(report['comparisons']) == 42 and all(r['passed'] for r in report['comparisons']) and
         len(report['restart_audits']) == 24 and all(r['passed'] for r in report['restart_audits']),
         'original UART42/restart24 acceptance incomplete')
    need(len(report['controls']) == 5 and
         [r['image'] for r in report['controls'] if not r['passed']] == ['advance_extra'],
         'original incorrect-firmware controls differ')
    for row in rows:
        if row['name'] == TARGET:
            continue
        need(read(prior/row['name']/'result.json') == row, 'original case result changed')
        need(row['captures'] and all(c['passed'] for c in row['captures']), 'original passed capture missing')
        for capture in row['captures']:
            actual, retained = prior/capture['name'], reference/capture['name']
            for name, comparison in capture['comparisons'].items():
                need(comparison['passed'] and sha(actual/name) == comparison['actual_sha256'] and
                     sha(retained/name) == comparison['reference_sha256'], 'original accepted capture changed')
            if 'audit_sha256' in capture:
                need(sha(actual/'audit.json') == capture['audit_sha256'] and
                     read(actual/'audit.json') == read(retained/'audit.json'), 'original accepted audit changed')
    for comparison in report['comparisons']:
        need(sha(prior/comparison['name']/'uart.json') == comparison['sha256'], 'original UART audit changed')
    need(sha(prior/'uart.hex') == reference_report['uart_binding']['sha256'], 'original UART image changed')
    return frozen, report, declaration, timeout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prior', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--timeout-seconds', required=True, type=int, choices=(1200,))
    args = parser.parse_args(); prior, out = args.prior.resolve(), args.output.resolve()
    need(not out.exists(), 'output exists; preserve evidence and choose a new directory')
    need(prior not in out.parents and out not in prior.parents, 'completion output must be separate from original run')
    sys.dont_write_bytecode = True
    frozen, original, declaration, timeout = validate(prior)
    out.mkdir(parents=True)
    report = dict(schema='reply-sequence-single-control-completion-v1', status='running', prior=str(prior),
        target=TARGET, original_status='failed', original_result_sha256=sha(prior/'result.json'),
        original_timeout=timeout, timeout_seconds=1200, simulation_count=1, automatic_retry=False,
        scope='One manually launched functional gate control after a retained timeout; original full89 result remains failed.')
    save(out/'result.json', report)
    protected = {}

    def capture(source, relative):
        digest = sha(source); target = out/relative; target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())
        need(sha(target) == digest == sha(source), 'input changed while capturing: ' + str(source))
        protected[str(source)] = digest
        return target

    started = time.monotonic()
    try:
        for name in ('result.json', 'declaration.json', 'input-manifest.json', 'inventory.json'):
            capture(prior/name, 'original/' + name)
        for path in sorted((prior/TARGET).rglob('*')):
            if path.is_file(): capture(path, 'original/' + TARGET + '/' + str(path.relative_to(prior/TARGET)))
        capture(Path(__file__).resolve(), 'source/finish_control.py')
        reference = prior/'reference'; src = reference/TARGET; folder = out/TARGET; folder.mkdir()
        for name in ('stimulus.dat', 'schedule.json'):
            capture(src/name, TARGET + '/' + name)
        capture(prior/'uart.hex', 'uart.hex')
        for name in ('trace.csv', 'clock-edges.csv', 'observed.json', 'meta.json', 'audit.json'):
            capture(src/name, 'reference/' + name)
        case = next(c for c in frozen.inventory() if c['name'] == TARGET)
        expected = [declaration['tools']['vvp'], str(prior/'test.vvp'), '+OUT=' + str(prior/TARGET),
            '+PROGRAM=' + str(reference/'advance_extra.hex'), '+STIMULUS=' + str(prior/TARGET/'stimulus.dat'),
            '+ENGINE=0', '+SENSOR_WORDS=86', '+UART_WORDS=20', '+ALONE=0', '+PHASE=1', '+RESTART=0']
        need(timeout['command'] == expected, 'original timeout command differs from exact bound control')
        command = [('+OUT=' + str(folder) if arg.startswith('+OUT=') else
                    '+STIMULUS=' + str(folder/'stimulus.dat') if arg.startswith('+STIMULUS=') else arg)
                   for arg in expected]
        report['command'] = command; report['compiled_sha256'] = original['compiled_sha256']
        save(out/'retained-inputs.json', protected); save(out/'result.json', report)
        entry = dict(command=command, timeout_seconds=1200, started_utc=datetime.now(timezone.utc).isoformat())
        save(folder/'simulation-command.json', entry)
        try:
            with (folder/'simulation.log').open('wb') as stream:
                proc = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT, cwd=out,
                                        start_new_session=True, env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))
                try: entry['exit_code'] = proc.wait(timeout=1200)
                except BaseException:
                    os.killpg(proc.pid, signal.SIGKILL); proc.wait()
                    entry.update(exit_code=proc.returncode, interrupted_or_timed_out=True)
                    raise
        except BaseException as error:
            entry['error'] = repr(error)
            raise
        finally:
            entry['elapsed_seconds'] = time.monotonic() - started
            if (folder/'simulation.log').exists(): entry['log_sha256'] = sha(folder/'simulation.log')
            save(folder/'simulation-command.json', entry)
        need(entry['exit_code'] == 0 and 'COMPLETE engine=0 alone=0 phase=1' in (folder/'simulation.log').read_text(),
             'single-control simulator failed or completion marker absent')
        observed = read(folder/'observed.json'); save(folder/'meta.json', dict(observed, **frozen.expected_metadata(case)))
        sys.path.insert(0, str(reference/'source'))
        from experiments.reply_sequence.audit import audit
        from experiments.max31855.audit import compare_uart
        need(Path(sys.modules[audit.__module__].__file__).resolve() == reference/'source/experiments/reply_sequence/audit.py' and
             Path(sys.modules[compare_uart.__module__].__file__).resolve() == reference/'source/experiments/max31855/audit.py',
             'observer imported outside original captured sources')
        result = audit(folder); save(folder/'audit.json', result)
        comparisons = {name: frozen.compare_file(src/name, folder/name) for name in
                      ('trace.csv', 'clock-edges.csv', 'observed.json', 'stimulus.dat', 'schedule.json', 'meta.json', 'audit.json')}
        intended = next(c['errors'] for c in read(reference/'result.json')['controls'] if c['image'] == 'advance_extra')
        report.update(comparisons=comparisons, audit=result,
            control_rejected=not result['passed'] and 'reply_bit' in result['failure_counts'] and result['failure_counts'] == intended)
        save(folder/'rtl-comparison.json', dict(comparisons=comparisons, control_rejected=report['control_rejected']))
        need(all(c['passed'] for c in comparisons.values()) and report['control_rejected'],
             'single-control raw capture/audit/rejection differs from reference')
        validate(prior)
        for path, digest in protected.items(): need(sha(Path(path)) == digest, 'original/protected input changed')
        need(sha(out/'uart.hex') == sha(prior/'uart.hex'), 'completion UART input changed')
        report.update(status='passed', original_evidence_unchanged=True)
    except BaseException as error:
        report.update(status='failed', error=repr(error))
        raise
    finally:
        report['elapsed_seconds'] = time.monotonic() - started
        save(out/'result.json', report)
    print(json.dumps(dict(status=report['status'], target=TARGET, original_status='failed', output=str(out))))


if __name__ == '__main__':
    main()
