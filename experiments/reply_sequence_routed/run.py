#!/usr/bin/env python3
"""One bounded, source-bound full89 functional final-netlist reply replay."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import itertools
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
SELF = 'experiments/reply_sequence_routed/run.py'
PLAN = 'experiments/reply_sequence_routed/PLAN.md'
NETLIST = '656710879ddec533854adedc08bdba80c3f0ff79e4cbef399f67e1408dad4de2'
REFERENCE_RESULT = 'f1dfa581313ddb66b9a14f9ef5021c4643a2f67b044d4050f68d40df711c02d9'
RTL = {
    'src/flex_core.v': '99caff2bcd0daf19fc7cf9e64e27409d9a60257445b2ef505e833f1cc7c514e5',
    'src/flex_loader.v': '6767da25c2a206116e5a3894d1fddc0edfca32e678a60ac2886901ccc2e3e117',
    'src/flex_top.v': '5b23fa519bdc061b959e2396bd9f692ce8db9b7269a8c497ba1487e496d4192f',
}
MODELS = {
    'sg13cmos5l_stdcell.v': 'b0adbc84c8f78feb01c3d8d9d55e9818ee6502347d336f3a1f846e6a5d64e0a2',
    'sg13cmos5l_udp.v': '5491a3edf7468792b5222e7abe057e0583a407c01b2086d4fd44a55b6cf88055',
}
CONTROLS = ('no_advance', 'advance_abort', 'wrong_data', 'advance_extra', 'no_watchdog')
TIMING = dict(clock_period_ns=25, phase_offsets_ns=[1, 13, 24],
              profile='reply-sequence-40mhz-scaled-v1', spi_half_clocks=128,
              temporary_stall_clocks=4096, uart_period_clocks=256,
              watchdog_units=128, watchdog_wait_clocks=34000)
MAPS = {0: [5, 0, 7, 2], 1: [1, 4, 3, 6]}
UART_PINS = {0: 1, 1: 7}
FRAMES = [0x01941400, 0x01951401, 0xff5c1400]


def need(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def save(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')
    temporary.replace(path)


def inventory():
    cases = []
    specs = [('cycle', 'transport'), ('hold_last', 'exhaustion'), ('arbitrary', 'exhaustion')]
    specs += [('cycle', 'watchdog-' + str(n)) for n in (0, 8, 31, 32)]
    for engine in (0, 1):
        for phase in (1, 13, 24):
            for image, suite in specs:
                base = f'e{engine}-p{phase}-{image}-{suite}'
                for alone in (False, True):
                    cases.append(dict(name=base + ('-isolated' if alone else ''),
                        engine=engine, phase=phase, image=image, suite=suite, alone=alone,
                        restart=suite.startswith('watchdog-') and not alone,
                        kind='isolated' if alone else 'positive'))
    for image in CONTROLS:
        cases.append(dict(name='control-' + image, engine=0, phase=1, image=image,
            suite='watchdog-8' if image == 'no_watchdog' else 'transport', alone=False,
            restart=False, kind='control'))
    need(len(cases) == 89 and sum(c['restart'] for c in cases) == 24, 'internal inventory differs')
    return cases


def plusargs(command):
    return dict(v[1:].split('=', 1) for v in command if v.startswith('+') and '=' in v)


def expected_metadata(case):
    return dict(timing=TIMING, mapping=MAPS[case['engine']], uart_pin=UART_PINS[case['engine']],
        frames=[0x12345678, 0xabcdef01, 0x98765432] if case['image'] == 'arbitrary' else FRAMES,
        policy='hold_last' if case['image'] == 'hold_last' else 'cycle')


def check_reference(reference, prior, cases):
    need(sha(reference/'result.json') == REFERENCE_RESULT, 'reference report is not the bound main40 full result')
    need(prior['status'] == 'passed' and prior['quick'] is False and prior['timing'] == TIMING,
         'reference full40 status/timing differs')
    names = [c['name'] for c in cases]
    records = prior['simulations']
    need([r['name'] for r in records] == names, 'reference89 exact ordered inventory differs')
    need({p.name for p in reference.iterdir() if p.is_dir() and (p/'stimulus.dat').exists()} == set(names),
         'reference contains missing or unexpected simulation folders')
    positives = [c['name'] for c in cases if c['kind'] == 'positive']
    restarts = [c['name'] for c in cases if c['restart']]
    need([r['name'] for r in prior['comparisons']] == positives and
         all(r['passed'] for r in prior['comparisons']), 'reference UART42 inventory differs')
    need([r['name'] for r in prior['restart_audits']] == restarts and
         all(r['passed'] and r['first_word'] == '01941400' for r in prior['restart_audits']),
         'reference restart24 inventory differs')
    need([c['image'] for c in prior['controls']] == list(CONTROLS) and
         all(c['rejected'] for c in prior['controls']), 'reference control5 inventory differs')
    need({k: prior['source_hashes'][k] for k in RTL} == RTL, 'reference RTL source binding differs')
    for name, digest in prior['source_hashes'].items():
        need(sha(reference/'source'/name) == digest, 'reference source changed: ' + name)
    for image, binding in prior['image_binding'].items():
        image_path = reference/(image + '.hex')
        need(sha(image_path) == binding['sha256'], 'reference firmware changed: ' + image)
        need(len(image_path.read_text().splitlines()) == prior['program_words'][image], 'firmware word count differs')
    need(set(prior['image_binding']) == {'cycle', 'hold_last', 'arbitrary', *CONTROLS}, 'image inventory differs')
    need(sha(reference/'uart.hex') == prior['uart_binding']['sha256'] and
         prior['uart_binding']['words'] == 20 and len((reference/'uart.hex').read_text().splitlines()) == 20 and
         prior['uart_binding']['bit_period_ns'] == 6400, 'reference UART image differs')
    for case, record in zip(cases, records):
        folder = reference/case['name']
        args = plusargs(record['command'])
        expected = dict(ENGINE=str(case['engine']), PHASE=str(case['phase']), ALONE=str(int(case['alone'])),
                        RESTART=str(int(case['restart'])), SENSOR_WORDS=str(prior['program_words'][case['image']]), UART_WORDS='20')
        need(all(args[k] == v for k, v in expected.items()), 'reference launch differs: ' + case['name'])
        need(Path(args['PROGRAM']).name == case['image'] + '.hex' and Path(args['OUT']).name == case['name'] and
             Path(args['STIMULUS']).parent.name == case['name'], 'reference input paths differ')
        need(sha(folder/'trace.csv') == record['trace_sha256'], 'reference trace changed: ' + case['name'])
        need((folder/'restart').is_dir() == case['restart'], 'reference restart folder inventory differs')
        for capture in [folder] + ([folder/'restart'] if case['restart'] else []):
            observed, meta, schedule = (read(capture/n) for n in ('observed.json', 'meta.json', 'schedule.json'))
            need(meta == dict(observed, **expected_metadata(case)), 'reference metadata differs: ' + str(capture))
            need(schedule['timing'] == TIMING, 'reference stimulus timing differs')
            elapsed, events = 0, []
            for line in (capture/'stimulus.dat').read_text().splitlines():
                delay, value = line.split(); elapsed += int(delay); events.append([elapsed, int(value, 16)])
            need(events == schedule['events'] and elapsed == schedule['duration_ns'], 'reference stimulus/schedule mismatch')
            need((capture/'clock-edges.csv').is_file(), 'reference clock trace absent')
            if case['kind'] != 'isolated':
                recorded = read(capture/'audit.json')
                need(recorded['passed'] == (case['kind'] == 'positive'), 'reference audit outcome differs')
                if capture == folder:
                    need(record['audit'] == recorded, 'reference embedded audit differs')


def prepare(args):
    out = args.output.resolve()
    need(not out.exists(), 'output exists; preserve it and choose a new directory')
    need(1 <= args.jobs <= 4, 'jobs must be 1 through 4')
    need(60 <= args.timeout_seconds <= 1800 and 60 <= args.budget_seconds <= 7200,
         'command timeout must be 60..1800 seconds; total budget 60..7200 seconds')
    out.mkdir(parents=True)
    report = dict(schema='reply-sequence-final-gate-full89-v1', status='preparing', simulations=[],
                  comparisons=[], controls=[], restart_audits=[], failures=[])
    save(out/'result.json', report)
    captured = {}

    def copy(src, name):
        src = Path(src).resolve(); dest = out/name
        need(src.is_file(), 'input absent: ' + str(src))
        before = sha(src); dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(src.read_bytes())
        need(sha(dest) == before == sha(src), 'input changed during snapshot: ' + str(src))
        captured[name] = dict(origin=str(src), sha256=before)
        return dest

    try:
        reference, physical, netlist = args.reference.resolve(), args.physical.resolve(), args.netlist.resolve()
        need(netlist == physical/'runs/candidate/final/nl/tt_um_stephen_ebert_flex.nl.v', 'expected final exported netlist')
        need(sha(netlist) == NETLIST, 'final netlist hash differs')
        build = read(args.build_binding)
        physical_record = ROOT/build['physical_record']['path']
        need(sha(physical_record) == build['physical_record']['sha256'], 'build binding physical receipt differs')
        receipt = read(physical_record); gate_receipt = read(ROOT/'experiments/identity_regression/gate_receipt.json')
        need(receipt['status'] == gate_receipt['status'] == 'passed' and
             receipt['candidate_rtl_sha256'] == gate_receipt['candidate_rtl_sha256'] == RTL and
             receipt['netlist_sha256'] == gate_receipt['netlist_sha256'] == NETLIST, 'qualified physical identity differs')
        prep, completion = read(physical/'preparation.json'), read(physical/'completion.json')
        need(sha(physical/'preparation.json') == gate_receipt['physical_preparation_sha256'] and
             sha(physical/'completion.json') == gate_receipt['physical_completion_sha256'], 'physical receipt hashes differ')
        need(prep['candidate_rtl_sha256'] == RTL and prep['fresh_synthesis'] is True and
             prep['initial_state_imported'] is False and prep['clock_period_ns'] == 25 and
             completion['status'] == 'passed' and completion['exit_code'] == 0 and completion['inputs_unchanged'],
             'physical provenance differs')
        copy(args.build_binding, 'bindings/build.json'); copy(physical_record, 'bindings/qualification.json')
        copy(ROOT/'experiments/identity_regression/gate_receipt.json', 'bindings/prior-gate.json')
        copy(ROOT/'experiments/identity_regression/replay_controls.py', 'source/experiments/identity_regression/replay_controls.py')
        copy(physical/'preparation.json', 'bindings/preparation.json'); copy(physical/'completion.json', 'bindings/completion.json')
        copy(netlist, 'gates/candidate.v')
        for name, digest in RTL.items():
            need(sha(ROOT/name) == sha(physical/'input'/Path(name).name) == digest, 'current/physical RTL differs: ' + name)
            copy(ROOT/name, 'source/' + name)
            copy(physical/'input'/Path(name).name, 'physical-input/' + Path(name).name)
        for name, digest in MODELS.items():
            model = args.pdk/'ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog'/name
            need(sha(model) == digest == gate_receipt['gate_controls']['source_hashes']['models/' + name],
                 'qualified functional model differs: ' + name)
            copy(model, 'models/' + name)
        prior = read(reference/'result.json'); cases = inventory(); check_reference(reference, prior, cases)
        for path in sorted(reference.rglob('*')):
            if path.is_file() and '__pycache__' not in path.parts:
                copy(path, 'reference/' + str(path.relative_to(reference)))
        copy(ROOT/SELF, 'source/' + SELF); copy(ROOT/PLAN, 'source/' + PLAN)
        tools = {name: str(getattr(args, name).resolve()) for name in ('iverilog', 'vvp')}
        tool_hashes = {path: sha(path) for path in [*tools.values(), str(Path(sys.executable).resolve())]}
        for path in tools.values():
            native = Path(path).parent.parent/'libexec'/Path(path).name
            if native.is_file():
                tool_hashes[str(native)] = sha(native)
        save(out/'inventory.json', dict(counts=dict(positive=42, isolated=42, controls=5, restarts=24, uart_pairs=42), cases=cases))
        save(out/'input-manifest.json', captured)
        declaration = dict(schema='reply-sequence-final-gate-declaration-v1', created_utc=datetime.now(timezone.utc).isoformat(),
            reference=str(reference), reference_result_sha256=REFERENCE_RESULT, physical=str(physical), netlist_sha256=NETLIST,
            candidate_rtl_sha256=RTL, functional_model_sha256=MODELS, tools=tools, tool_sha256=tool_hashes,
            jobs=args.jobs, timeout_seconds=args.timeout_seconds, budget_seconds=args.budget_seconds,
            input_manifest_sha256=sha(out/'input-manifest.json'), inventory_sha256=sha(out/'inventory.json'),
            retry_count=0, sdf_annotation=False, scope='Functional final-netlist replay compared with exact saved current-RTL matrix; no fresh RTL run, SDF, physical timing, board or silicon test.')
        save(out/'declaration.json', declaration)
        report.update(status='prepared', declaration_sha256=sha(out/'declaration.json'), planned=89, expected_restarts=24)
        save(out/'result.json', report)
        if args.prepare_only:
            print(json.dumps(dict(status='prepared', output=str(out), execute=[sys.executable, '-I', '-B', str(out/'source'/SELF), '--execute-snapshot', str(out)])))
            return
        os.execv(sys.executable, [sys.executable, '-I', '-B', str(out/'source'/SELF), '--execute-snapshot', str(out)])
    except BaseException as error:
        report.update(status='failed', error=repr(error)); save(out/'result.json', report)
        raise


def compare_file(reference, actual):
    result = dict(reference_sha256=sha(reference), actual_sha256=sha(actual))
    result['passed'] = result['reference_sha256'] == result['actual_sha256']
    if not result['passed']:
        with reference.open() as left, actual.open() as right:
            for line, (a, b) in enumerate(itertools.zip_longest(left, right), 1):
                if a != b:
                    result['first_difference'] = dict(line=line, reference=a, actual=b)
                    break
    return result


def execute(out):
    out = out.resolve()
    need(Path(__file__).resolve() == out/'source'/SELF, 'execution must use captured runner')
    report, declaration = read(out/'result.json'), read(out/'declaration.json')
    need(report['status'] == 'prepared' and not (out/'execution-started.json').exists(), 'snapshot was already executed; no retry allowed')
    need(report['declaration_sha256'] == sha(out/'declaration.json'), 'declaration changed')
    manifest, planned = read(out/'input-manifest.json'), read(out/'inventory.json')
    need(sha(out/'input-manifest.json') == declaration['input_manifest_sha256'] and
         sha(out/'inventory.json') == declaration['inventory_sha256'] and planned['cases'] == inventory(), 'declared inputs/inventory changed')
    started = time.monotonic(); deadline = started + declaration['budget_seconds']
    save(out/'execution-started.json', dict(utc=datetime.now(timezone.utc).isoformat(), pid=os.getpid()))

    def verify_inputs():
        for name, record in manifest.items():
            need(sha(out/name) == record['sha256'], 'captured input changed: ' + name)
        for path, digest in declaration['tool_sha256'].items():
            need(sha(path) == digest, 'tool changed: ' + path)

    def invoke(command, folder, label):
        command = list(map(str, command)); log = folder/(label + '.log')
        entry = dict(command=command, timeout_seconds=declaration['timeout_seconds'], started_utc=datetime.now(timezone.utc).isoformat())
        save(folder/(label + '-command.json'), entry)
        begin = time.monotonic(); remaining = deadline - begin
        try:
            need(remaining > 0, 'overall wall-clock budget exhausted before command launch')
            with log.open('wb') as stream:
                proc = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT, cwd=out,
                                        start_new_session=True, env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))
                try:
                    entry['exit_code'] = proc.wait(timeout=min(declaration['timeout_seconds'], remaining))
                except BaseException:
                    os.killpg(proc.pid, signal.SIGKILL); proc.wait()
                    entry.update(exit_code=proc.returncode, interrupted_or_timed_out=True)
                    raise
            need(entry['exit_code'] == 0, 'command failed: ' + str(log))
        except BaseException as error:
            entry['error'] = repr(error)
            raise
        finally:
            entry['elapsed_seconds'] = time.monotonic() - begin
            if log.exists(): entry['log_sha256'] = sha(log)
            save(folder/(label + '-command.json'), entry)
        return entry

    try:
        verify_inputs()
        reference = out/'reference'; prior = read(reference/'result.json'); cases = planned['cases']
        check_reference(reference, prior, cases)
        # -I removes the live working tree; imports resolve solely to retained sources.
        sys.path.insert(0, str(reference/'source'))
        from experiments.reply_sequence.audit import audit
        from experiments.max31855.audit import compare_uart
        need(Path(sys.modules[audit.__module__].__file__).resolve() == reference/'source/experiments/reply_sequence/audit.py', 'audit imported outside captured sources')
        need(Path(sys.modules[compare_uart.__module__].__file__).resolve() == reference/'source/experiments/max31855/audit.py', 'UART audit imported outside captured sources')
        report.update(status='running', scope=declaration['scope'], netlist_sha256=NETLIST,
            candidate_rtl_sha256=RTL, reference_result_sha256=REFERENCE_RESULT, source_hashes={n:r['sha256'] for n,r in manifest.items()})
        save(out/'result.json', report)
        compiler = [declaration['tools']['iverilog'], '-g2012', '-DFUNCTIONAL', '-DSIM', '-s', 'max31855_tb',
            '-Pmax31855_tb.CLOCK_PERIOD_NS=25', '-o', out/'test.vvp',
            *[out/'models'/n for n in MODELS], out/'gates/candidate.v', reference/'source/experiments/reply_sequence/testbench.v']
        report['compile'] = invoke(compiler, out, 'compile'); report['compiled_sha256'] = sha(out/'test.vvp')
        (out/'uart.hex').write_bytes((reference/'uart.hex').read_bytes())
        control_expected = {c['image']: c['errors'] for c in prior['controls']}

        def run_case(case):
            folder = out/case['name']; folder.mkdir()
            row = dict(**case, status='running', captures=[])
            try:
                for suffix in ('', 'restart') if case['restart'] else ('',):
                    dest, src = folder/suffix, reference/case['name']/suffix
                    dest.mkdir(exist_ok=True)
                    for name in ('stimulus.dat', 'schedule.json'):
                        (dest/name).write_bytes((src/name).read_bytes())
                command = [declaration['tools']['vvp'], out/'test.vvp', '+OUT=' + str(folder),
                    '+PROGRAM=' + str(reference/(case['image'] + '.hex')), '+STIMULUS=' + str(folder/'stimulus.dat'),
                    '+ENGINE=' + str(case['engine']), '+SENSOR_WORDS=' + str(prior['program_words'][case['image']]),
                    '+UART_WORDS=20', '+ALONE=' + str(int(case['alone'])), '+PHASE=' + str(case['phase']),
                    '+RESTART=' + str(int(case['restart']))]
                row['execution'] = invoke(command, folder, 'simulation')
                log = (folder/'simulation.log').read_text()
                need(f"COMPLETE engine={case['engine']} alone={int(case['alone'])} phase={case['phase']}" in log,
                     'simulation completion marker absent')
                capture_passes = []
                for suffix in ('', 'restart') if case['restart'] else ('',):
                    dest, src = folder/suffix, reference/case['name']/suffix
                    observed = read(dest/'observed.json'); save(dest/'meta.json', dict(observed, **expected_metadata(case)))
                    comparison = {name: compare_file(src/name, dest/name) for name in
                                  ('trace.csv', 'clock-edges.csv', 'stimulus.dat', 'schedule.json')}
                    comparison['observed.json'] = dict(passed=observed == read(src/'observed.json'),
                        reference_sha256=sha(src/'observed.json'), actual_sha256=sha(dest/'observed.json'))
                    capture = dict(name=case['name'] + ('/restart' if suffix else ''), comparisons=comparison,
                                   passed=all(v['passed'] for v in comparison.values()))
                    if case['kind'] != 'isolated':
                        result = audit(dest); save(dest/'audit.json', result)
                        retained = read(src/'audit.json')
                        expected_pass = case['kind'] == 'positive'
                        matches = result == retained
                        capture.update(audit_passed=result['passed'], audit_equal_reference=matches,
                            failure_counts=result['failure_counts'], transactions=len(result['metrics']['transactions']),
                            first_word=result['metrics']['transactions'][0].get('observed_word'), audit_sha256=sha(dest/'audit.json'))
                        capture['passed'] &= result['passed'] == expected_pass and matches
                        if case['kind'] == 'control':
                            code = 'watchdog_inventory' if case['image'] == 'no_watchdog' else 'reply_bit'
                            capture['control_rejected'] = (not result['passed'] and code in result['failure_counts'] and
                                                           result['failure_counts'] == control_expected[case['image']])
                            capture['passed'] &= capture['control_rejected']
                        if suffix:
                            capture['passed'] &= capture['first_word'] == '01941400'
                    save(dest/'rtl-comparison.json', capture); row['captures'].append(capture); capture_passes.append(capture['passed'])
                row['status'] = 'passed' if all(capture_passes) else 'failed'
            except Exception as error:
                row.update(status='failed', error=repr(error))
            save(folder/'result.json', row)
            return row

        by_name = {}
        with ThreadPoolExecutor(max_workers=declaration['jobs']) as pool:
            pending = {pool.submit(run_case, case): case for case in cases}
            for future in as_completed(pending):
                case = pending[future]
                try: row = future.result()
                except Exception as error: row = dict(**case, status='failed', captures=[], error=repr(error))
                by_name[case['name']] = row
                report['simulations'] = [by_name[c['name']] for c in cases if c['name'] in by_name]
                save(out/'result.json', report)
                print(json.dumps(dict(completed=len(by_name), planned=89, name=case['name'], status=row['status'],
                                      elapsed_seconds=round(time.monotonic() - started, 2))), flush=True)
        for case in cases:
            row = by_name[case['name']]
            if row['status'] != 'passed': report['failures'].append(dict(name=case['name'], error=row.get('error', 'capture/audit/reference mismatch')))
            if case['restart']:
                report['restart_audits'].extend(c for c in row['captures'] if c['name'].endswith('/restart'))
            if case['kind'] == 'control':
                report['controls'].append(dict(image=case['image'], passed=row['status'] == 'passed', captures=row['captures']))
            if case['kind'] == 'positive':
                folder = out/case['name']
                uart = compare_uart([out/(case['name'] + '-isolated'), folder])
                uart['metrics'].update(period_core_clocks=256, period_ns=6400)
                save(folder/'uart.json', uart)
                prior_uart = read(reference/case['name']/'uart.json')
                # Decoder paths are provenance labels; compare every other decoder result.
                normalized = lambda value: {**value, 'metrics': {**value['metrics'], 'runs':
                    [{k:v for k,v in r.items() if k != 'folder'} for r in value['metrics']['runs']]}}
                equal = normalized(uart) == normalized(prior_uart)
                pair = dict(name=case['name'], passed=uart['passed'] and equal,
                    equal_reference=equal, frame_counts=[r['decoded']['frame_count'] for r in uart['metrics']['runs']],
                    sha256=sha(folder/'uart.json'))
                report['comparisons'].append(pair)
                if not pair['passed']: report['failures'].append(dict(name=case['name'], error='peer UART audit/reference mismatch'))
        need(len(by_name) == 89 and len(report['comparisons']) == 42 and len(report['controls']) == 5 and
             len(report['restart_audits']) == 24, 'completed inventory missing cases/captures')
        verify_inputs()
        need(sha(out/'uart.hex') == prior['uart_binding']['sha256'] and sha(out/'test.vvp') == report['compiled_sha256'],
             'simulation runtime input changed')
        report['input_check'] = dict(passed=True, captured_files=len(manifest), tools=len(declaration['tool_sha256']))
        report['counts'] = dict(simulations=89, positive=42, isolated=42, controls=5, restart_observations=24,
                                public_trace_comparisons=sum(len(r['captures']) for r in by_name.values()), uart_pairs=42)
        need(not report['failures'], 'matrix contains retained failures')
        report['status'] = 'passed'
    except BaseException as error:
        report.update(status='failed', error=repr(error))
        raise
    finally:
        report['elapsed_seconds'] = time.monotonic() - started
        save(out/'result.json', report)
    print(json.dumps(dict(status=report['status'], counts=report['counts'], output=str(out))), flush=True)


def main():
    if len(sys.argv) == 3 and sys.argv[1] == '--execute-snapshot':
        execute(Path(sys.argv[2])); return
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('output', 'reference', 'netlist', 'physical', 'pdk', 'iverilog', 'vvp', 'build-binding'):
        parser.add_argument('--' + option, type=Path, required=True)
    parser.add_argument('--jobs', type=int, default=4)
    parser.add_argument('--timeout-seconds', type=int, default=900)
    parser.add_argument('--budget-seconds', type=int, default=3600)
    parser.add_argument('--prepare-only', action='store_true', help='Snapshot and validate inputs without compiling or simulating')
    prepare(parser.parse_args())


if __name__ == '__main__':
    main()
