#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Pair the frozen SPI recovery experiment on RTL and the qualified routed circuit.

Only functional cell models are used (no SDF). Every input, failed control,
timing characterization and raw observation is retained in a fresh directory.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
import hashlib
import importlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
BASELINE = '39baefd6d366a2acd9d109141b951e8599530738'
SUPPLEMENT = '1344345a4bc08b3b7bd05571d2e3127c7087167e'
TOP = 'tt_um_stephen_ebert_flex'
BASELINE_FILES = ['src/flex_core.v', 'src/flex_loader.v', 'src/flex_top.v',
                  'tools/protocol_program.py', 'tools/hardware_profile.py',
                  'tools/uart_program.py']
SUPPLEMENT_FILES = ['experiments/spi_recovery/' + name for name in
                    ('program.py', 'testbench.v', 'run.py', 'audit.py', 'plan.md')]
BINDING_FILES = ['results/pin_routing_evidence/physical_qualification.json',
                 'results/pin_routing_release_evidence/physical/preflight.json',
                 'results/pin_routing_evidence/routed.json']
PUBLIC_FIELDS = ('pins', 'oe', 'ext', 'inputs', 'status')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    with Path(path).open('rb') as handle:
        digest = hashlib.sha256()
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT, env={**os.environ,
        'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': '/dev/null',
        'GIT_NO_REPLACE_OBJECTS': '1'})


def invoke(command, cwd, log):
    started = time.monotonic()
    with log.open('w') as stream:
        completed = subprocess.run([str(part) for part in command], cwd=cwd,
                                   stdout=stream, stderr=subprocess.STDOUT)
    return dict(command=list(map(str, command)), returncode=completed.returncode,
                elapsed_seconds=time.monotonic() - started,
                log=str(log), log_sha256=sha(log))


def frozen_sources(output):
    records = {}
    for names, commit in ((BASELINE_FILES, BASELINE), (SUPPLEMENT_FILES, SUPPLEMENT),
                          (BINDING_FILES, BASELINE)):
        for name in names:
            expected = git('show', commit + ':' + name)
            require((ROOT / name).read_bytes() == expected,
                    'Working source differs from frozen commit: ' + name)
            destination = output / 'source' / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(expected)
            records[name] = dict(commit=commit, sha256=sha(destination))
    for name in ('experiments/spi_recovery/run_routed.py',
                 'experiments/spi_recovery/routed-plan.md', 'LICENSE', 'NOTICE',
                 'experiments/repair_routed/physical_inputs/LICENSE-IHP'):
        source = ROOT / name
        require(source.is_file(), 'Missing orchestration or attribution input: ' + name)
        destination = output / 'source' / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        records[name] = dict(commit=None, sha256=sha(destination))
    return records


def bind_physical(output, netlist, pdk):
    source = output / 'source'
    qualification = json.loads((source / BINDING_FILES[0]).read_text())
    require(sha(netlist) == qualification['exports']['nl']['sha256'],
            'Netlist differs from the qualified flex-v3 export')
    expected = {}
    preflight = json.loads((source / BINDING_FILES[1]).read_text())
    for name, digest in preflight['resolved_file_sha256'].items():
        if name.startswith('/assets/pdk/') and '/verilog/' in name:
            expected[name[len('/assets/pdk/'):]] = digest
    routed = json.loads((source / BINDING_FILES[2]).read_text())
    for name, digest in routed['source_hashes'].items():
        if '/pdk/' in name and '/verilog/' in name:
            relative = name.split('/pdk/', 1)[1]
            require(relative not in expected or expected[relative] == digest,
                    'Conflicting qualified model manifests: ' + relative)
            expected[relative] = digest
    models = sorted(path for library in ('sg13cmos5l_io', 'sg13cmos5l_stdcell')
                    for path in (pdk / 'ihp-sg13cmos5l/libs.ref' / library / 'verilog').glob('*.v'))
    actual = {str(path.relative_to(pdk)): sha(path) for path in models}
    require(actual == expected and actual, 'Model set differs from qualified manifests')
    directory = output / 'physical'
    directory.mkdir()
    destination = directory / (TOP + '.nl.v')
    shutil.copyfile(netlist, destination)
    copied = []
    for model in models:
        target = directory / 'pdk' / model.relative_to(pdk)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(model, target)
        copied.append(target)
    return dict(netlist_path=str(netlist), netlist_sha256=sha(destination),
                pdk_root=str(pdk), cell_model_sha256=actual,
                qualification_commit=BASELINE,
                scope='Previously qualified routed export; functional models only; no SDF.'), destination, copied


def read_trace(path):
    with path.open(newline='') as handle:
        reader = csv.DictReader(handle)
        require(reader.fieldnames == ['time_ns', *PUBLIC_FIELDS], 'Unexpected trace fields')
        rows = [(int(row['time_ns']), *(int(row[field], 16) for field in PUBLIC_FIELDS))
                for row in reader]
    require(rows and rows[0][0] == 0, 'Missing observation origin')
    require(all(a[0] <= b[0] for a, b in zip(rows, rows[1:])), 'Non-monotonic trace')
    require(all(all(0 <= value <= 255 for value in row[1:]) for row in rows),
            'Public signal is outside its eight-bit range')
    # Event propagation may emit redundant rows. Remove only repeats of the
    # complete public state. Preserve the initial and explicit final sample.
    canonical = [rows[0]]
    for row in rows[1:-1]:
        if row[1:] != canonical[-1][1:]:
            canonical.append(row)
    canonical.append(rows[-1])
    return rows, canonical


def compare_pair(rtl, gates):
    issues, observations = [], {}
    try:
        left, left_states = read_trace(rtl / 'trace.csv')
        right, right_states = read_trace(gates / 'trace.csv')
        exact = left_states == right_states
        if not exact:
            index = next((index for index, pair in enumerate(zip(left_states, right_states))
                          if pair[0] != pair[1]), min(len(left_states), len(right_states)))
            issues.append(dict(code='public_trace_difference', first_difference=index,
                rtl=left_states[index] if index < len(left_states) else None,
                gates=right_states[index] if index < len(right_states) else None))
        observations = dict(raw_rows=dict(rtl=len(left), gates=len(right)),
            canonical_rows=dict(rtl=len(left_states), gates=len(right_states)),
            redundant_rows_removed=dict(rtl=len(left)-len(left_states), gates=len(right)-len(right_states)),
            raw_byte_identical=sha(rtl / 'trace.csv') == sha(gates / 'trace.csv'),
            exact_public_state_and_timestamps=exact,
            trace_sha256=dict(rtl=sha(rtl / 'trace.csv'), gates=sha(gates / 'trace.csv')))
        for folder, rows in ((rtl, left), (gates, right)):
            metadata = json.loads((folder / 'meta.json').read_text())
            schedule = json.loads((folder / 'schedule.json').read_text())
            observed = json.loads((folder / 'observed.json').read_text())
            require(metadata['trace_end_ns'] == observed['trace_end_ns'] == rows[-1][0] ==
                    metadata['stimulus_epoch_ns'] + schedule['duration_ns'] + 2,
                    'Observation interval is incomplete: ' + str(folder))
            require(observed['stimulus_epoch_ns'] == metadata['stimulus_epoch_ns'] and
                    observed['final_spi_status'] == metadata['final_spi_status'] and
                    metadata['duration_ns'] == schedule['duration_ns'],
                    'Observation metadata differs from schedule: ' + str(folder))
            if not metadata['alone']:
                require((folder / 'audit.json').is_file(), 'Missing SPI audit: ' + str(folder))
        for name in ('observed.json', 'schedule.json', 'stimulus.dat', 'meta.json', 'audit.json'):
            left_file, right_file = rtl / name, gates / name
            if name != 'audit.json' or left_file.exists() or right_file.exists():
                if not (left_file.exists() and right_file.exists() and
                        left_file.read_bytes() == right_file.read_bytes()):
                    issues.append(dict(code='paired_file_difference', file=name))
    except (OSError, ValueError, KeyError) as error:
        issues.append(dict(code='comparison_input_error', detail=str(error)))
    return dict(passed=not issues, issues=issues, **observations,
                normalization='Only consecutive identical complete public states are removed; origin and final rows retained. No unknowns, time shifts, signal masks or initial intervals are ignored.')


def admitted_baseline(result):
    return bool(result and result.get('echoes') and
                all(row['observed'] == row['expected'] and row['driven'] for row in result['echoes']) and
                result['final_spi_status'] == 2 and
                result['failure_counts'] == {'case_execution_status': 1, 'final_spi_status': 1})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--netlist', type=Path, required=True)
    parser.add_argument('--pdk-root', type=Path, required=True)
    parser.add_argument('--iverilog', type=Path, required=True)
    parser.add_argument('--vvp', type=Path, required=True)
    parser.add_argument('--quick', action='store_true', help='Development subset; never qualification')
    parser.add_argument('--jobs', type=int, default=1, choices=range(1, 9),
                        help='Independent RTL/gate pairs in parallel (1 to 8; default 1)')
    args = parser.parse_args()
    output = args.output.resolve()
    require(not output.exists(), 'Output exists; preserve prior evidence and use a fresh directory')
    output.mkdir(parents=True)
    report = dict(schema='spi-recovery-routed-v1', status='running', qualification=not args.quick,
                  jobs=args.jobs,
                  baseline_commit=BASELINE, firmware_commit=SUPPLEMENT, simulations=[],
                  comparisons=[], uart_comparisons=[], failures=[],
                  limitations=['Functional gate simulation without SDF or analog/pad/package effects.',
                               'No new placement/routing/timing qualification; baseline circuit is unchanged.',
                               'No physical board, FPGA or manufactured silicon test.'])
    exit_code = 1
    try:
        report['working_commit'] = git('rev-parse', 'HEAD').decode().strip()
        report['source_files'] = frozen_sources(output)
        binding, netlist, models = bind_physical(output, args.netlist.resolve(), args.pdk_root.resolve())
        report['physical_binding'] = binding
        report['tool_hashes'] = {}
        for tool in (args.iverilog, args.vvp, Path(sys.executable)):
            resolved = tool.resolve()
            report['tool_hashes'][str(resolved)] = sha(resolved)
            actual = tool.parent.parent / 'libexec' / tool.name
            if actual.is_file():
                report['tool_hashes'][str(actual.resolve())] = sha(actual)
        report['tool_versions'] = []
        for tool in (args.iverilog, args.vvp):
            row = invoke([tool, '-V'], output, output / (tool.name + '-version.log'))
            report['tool_versions'].append(row)
            require(row['returncode'] == 0, 'Cannot read tool version')
        source = output / 'source'
        sys.path.insert(0, str(source))
        original = importlib.import_module('experiments.spi_recovery.run')
        audit = importlib.import_module('experiments.spi_recovery.audit')
        program = importlib.import_module('experiments.spi_recovery.program')
        protocol = importlib.import_module('tools.protocol_program')
        uart = importlib.import_module('tools.uart_program')
        for module in (original, audit, program, protocol, uart):
            require(Path(module.__file__).resolve().is_relative_to(source),
                    'Module was not loaded from frozen snapshot: ' + module.__name__)
        uart_words = uart.uart_program(b'IRQ READY\r\n', 128, 'flex-v3')
        uart_words[-1] = 0x3001
        programs = dict(candidate=program.spi_recovery_program(),
                        baseline=protocol.spi_target_program(profile='flex-v3'), uart=uart_words)
        programs['no_cs_checks'] = [0x2000 if (word >> 12 == 12 and
                (word >> 6) & 3 == 3 and (word >> 8) & 1) else word
                for word in programs['candidate']]
        save(output / 'programs.json', programs)
        report['programs'] = {}
        report['compilations'] = []
        for kind in ('rtl', 'gates'):
            directory = output / kind
            directory.mkdir()
            for name, words in programs.items():
                require(len(words) <= 128, 'Program exceeds memory: ' + name)
                path = directory / (name + '.hex')
                path.write_text(''.join(f'{word:04x}\n' for word in words))
                report['programs'][name] = dict(words=len(words), sha256=sha(path))
            command = [args.iverilog, '-g2012', '-s', 'spi_recovery_tb', '-o', directory / 'test.vvp']
            if kind == 'rtl':
                command += [source / name for name in BASELINE_FILES[:3]]
            else:
                command += ['-DFUNCTIONAL', '-DSIM', *models, netlist]
            command += [source / 'experiments/spi_recovery/testbench.v']
            row = invoke(command, directory, directory / 'compile.log')
            row['implementation'] = kind
            report['compilations'].append(row)
            require(row['returncode'] == 0, 'Compile failed: ' + kind)
        save(output / 'report.json', report)

        def run_pair(name, image, engine, half, phase, suite, alone=False):
            folders, records, failures = {}, [], []
            for kind in ('rtl', 'gates'):
                folder = output / kind / name
                folder.mkdir()
                folders[kind] = folder
                schedule = original.schedule(engine, half, suite).write(folder)
                command = [args.vvp, output / kind / 'test.vvp', f'+OUT={folder}',
                    f'+PROGRAM={output / kind / (image + ".hex")}',
                    f'+STIMULUS={folder / "stimulus.dat"}', f'+ENGINE={engine}',
                    f'+SPI_WORDS={len(programs[image])}', f'+UART_WORDS={len(programs["uart"])}',
                    f'+ALONE={int(alone)}', f'+PHASE={phase}']
                print('Running ' + kind + '/' + name, flush=True)
                record = invoke(command, output / kind, folder / 'simulation.log')
                record.update(name=name, implementation=kind, image=image, engine=engine,
                              half_period_clocks=half, phase_ns=phase, suite=suite, alone=alone)
                records.append(record)
                save(folder / 'execution.json', record)
                require(record['returncode'] == 0, 'Simulation failed: ' + kind + '/' + name)
                metadata = json.loads((folder / 'observed.json').read_text())
                metadata.update(spi_engine=engine, spi_mapping=original.MAPS[engine],
                    uart_pin=original.UART_PINS[engine], half_period_clocks=half, phase_ns=phase,
                    alone=alone, image=image, suite=suite, duration_ns=schedule['duration_ns'])
                save(folder / 'meta.json', metadata)
                result = None if alone else audit.audit_run(folder)
                record['audit'] = result
                if result is not None:
                    save(folder / 'audit.json', result)
                    if name.startswith('accepted') and not result['passed']:
                        failures.append(kind + '/' + name + ': accepted contract failed')
                    if name == 'baseline-supported':
                        record['admitted_behavior_passed'] = admitted_baseline(result)
                        if not record['admitted_behavior_passed']:
                            failures.append(kind + ': original positive control failed')
                    if suite == 'abort-control' and (result['passed'] or
                            not result['failure_counts'].get('deselection_release_bound')):
                        failures.append(kind + '/' + name + ': negative control not detected')
                save(folder / 'execution.json', record)
            comparison = compare_pair(folders['rtl'], folders['gates'])
            comparison['name'] = name
            if not comparison['passed']:
                failures.append(name + ': RTL/gate public evidence differs')
            save(output / 'comparisons' / (name + '.json'), comparison)
            return dict(simulations=records, comparison=comparison, failures=failures)

        roles = (0,) if args.quick else (0, 1)
        phases = (1,) if args.quick else (1, 13, 27, 49)
        jobs = []
        for engine in roles:
            for phase in phases:
                name = f'accepted-e{engine}-p{phase}'
                suite = 'timing' if args.quick else 'full'
                jobs.append((name, 'candidate', engine, 32, phase, suite))
                jobs.append((name + '-isolated', 'candidate', engine, 32, phase, suite, True))
        jobs.append(('baseline-supported', 'baseline', 0, 32, 1, 'baseline-positive'))
        for image in ('baseline', 'no_cs_checks'):
            jobs.append((image + '-abort-control', image, 0, 32, 1, 'abort-control'))
        if not args.quick:
            for half in (4, 6, 8, 10, 12, 16, 20, 24, 32):
                for phase in (1, 13, 27, 49):
                    jobs.append((f'timing-h{half}-p{phase}', 'candidate', 0, half, phase, 'timing'))
        report['matrix'] = [dict(name=job[0], image=job[1], engine=job[2],
            half_period_clocks=job[3], phase_ns=job[4], suite=job[5],
            alone=job[6] if len(job) > 6 else False) for job in jobs]
        save(output / 'report.json', report)
        (output / 'comparisons').mkdir()
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futures = {pool.submit(run_pair, *job): job[0] for job in jobs}
            for future in as_completed(futures):
                name = futures[future]
                try:
                    result = future.result()
                    report['simulations'].extend(result['simulations'])
                    report['comparisons'].append(result['comparison'])
                    report['failures'].extend(result['failures'])
                except Exception as error:
                    report['failures'].append(name + ': execution exception: ' + str(error))
                # Only the main thread writes the aggregate report. Workers
                # retain their own command/result files even if interrupted.
                order = {job[0]: index for index, job in enumerate(jobs)}
                report['simulations'].sort(key=lambda row: (order[row['name']], row['implementation'] != 'rtl'))
                report['comparisons'].sort(key=lambda row: order[row['name']])
                save(output / 'report.json', report)
        for engine in roles:
            for phase in phases:
                name = f'accepted-e{engine}-p{phase}'
                for kind in ('rtl', 'gates'):
                    busy = output / kind / name
                    isolated = output / kind / (name + '-isolated')
                    comparison = audit.compare_uart([isolated, busy])
                    save(busy / 'uart-comparison.json', comparison)
                    report['uart_comparisons'].append(dict(name=name, implementation=kind,
                                                          result=comparison))
                    if not comparison['passed']:
                        report['failures'].append(kind + '/' + name + ': UART differs from isolation')
                save(output / 'report.json', report)
        for name, identity in report['source_files'].items():
            require(sha(ROOT / name) == identity['sha256'] and
                    sha(source / name) == identity['sha256'], 'Source changed during run: ' + name)
        for kind in ('rtl', 'gates'):
            for name, identity in report['programs'].items():
                require(sha(output / kind / (name + '.hex')) == identity['sha256'],
                        'Loaded program image changed during run: ' + kind + '/' + name)
        require(sha(args.netlist.resolve()) == binding['netlist_sha256'] == sha(netlist),
                'Qualified netlist changed during run')
        for name, digest in binding['cell_model_sha256'].items():
            require(sha(args.pdk_root.resolve() / name) == digest == sha(output / 'physical/pdk' / name),
                    'Qualified model changed during run: ' + name)
        expected_runs = 10 if args.quick else 110
        require(len(report['simulations']) == expected_runs and
                len(report['comparisons']) == expected_runs // 2, 'Incomplete experiment matrix')
        report['inputs_unchanged'] = True
        report['status'] = 'passed' if not report['failures'] else 'failed'
        exit_code = 0 if report['status'] == 'passed' else 1
    except BaseException as error:
        report.update(status='failed', error=str(error))
    finally:
        save(output / 'report.json', report)
    print(report['status'].upper() + ' ' + str(output / 'report.json'), flush=True)
    return exit_code


if __name__ == '__main__':
    sys.exit(main())
