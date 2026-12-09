#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check current-core RX transfers, host strobes, write protection and disabled watchdog.

This additive experiment preserves the preceding independent replay and its
receipt. A new output directory retains all commands, copied sources and failures.
"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
CORE_SHA256 = '99caff2bcd0daf19fc7cf9e64e27409d9a60257445b2ef505e833f1cc7c514e5'
PLAN_SHA256 = '26392e9ef84a8e7eb9c3d15297c568fa023dd2403422117d150983fae4964034'
TRANSITIONS = 512
CONTROL_CASES = 20
COVERAGE = {'rx_transfer_cases': 512, 'watchdog_zero_controls': 6, 'individual_host_strobe_controls': 6, 'active_program_write_controls': 4, 'stopped_readback_checks': 4, 'control_cases': 20}
CHECK_MARKERS = ()
MUTATIONS = ('mutant-watchdog-wrap', 'mutant-tx-from-pc-strobe', 'mutant-pc-from-count-strobe', 'mutant-count-from-tx-strobe', 'mutant-active-program-data', 'mutant-active-program-valid', 'mutant-rx-copy-swap', 'mutant-rx-reverse-swap')
COMPILE_SECONDS = 60
RUN_SECONDS = 600


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, 'Repeated JSON key: ' + key)
        result[key] = value
    return result


def load_plan(path):
    require(path.is_file() and not path.is_symlink(), 'Plan must be a regular file')
    require(sha(path) == PLAN_SHA256, 'Pinned plan differs')
    plan = json.loads(path.read_text(), object_pairs_hook=unique)
    require(plan['schema'] == 'buscraft-current-core-followup-plan-v1', 'Plan schema differs')
    require(plan['core_sha256'] == CORE_SHA256, 'Plan core differs')
    require(plan['transitions'] == TRANSITIONS, 'Plan transition count differs')
    require(plan['coverage'] == COVERAGE, 'Plan category counts differ')
    require(plan['pass_marker'] == f'PASS followup RX transfer cases {TRANSITIONS}',
            'Plan pass marker differs')
    require(type(plan['control_cases']) is int and plan['control_cases'] == CONTROL_CASES,
            'Plan control-case count differs')
    require(plan['control_marker'] == f"PASS followup control cases {plan['control_cases']}",
            'Plan control marker differs')
    require(tuple(m['name'] for m in plan['mutations']) == MUTATIONS,
            'Complete ordered mutation catalog required')
    require(plan['testbench']['path'] == 'followup_tb.v', 'Unexpected testbench path')
    require(re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', plan['testbench']['top']) is not None,
            'Invalid testbench module name')
    for mutation in plan['mutations']:
        require(bool(mutation['changes']), 'Mutation needs an exact change')
        for change in mutation['changes']:
            require(isinstance(change['old'], str) and bool(change['old']) and
                    isinstance(change['new'], str) and change['old'] != change['new'] and
                    type(change['count']) is int and change['count'] > 0,
                    'Invalid mutation replacement')
    return plan


def mutate(source, specification):
    changed = source
    for replacement in specification['changes']:
        old, new, count = (replacement[key] for key in ('old', 'new', 'count'))
        require(changed.count(old) == count,
                'Mutation anchor count differs: ' + specification['name'])
        changed = changed.replace(old, new)
    require(changed != source, 'Mutation did not change source')
    return changed


def classify(returncode, output, plan, mutant=False):
    lines = [line.strip() for line in output.splitlines()]
    markers = (plan['pass_marker'], plan['control_marker'])
    mismatch = output.count('transition mismatch')
    if mutant:
        return (returncode == 1 and mismatch == 1 and
                any(line.startswith('FATAL: ') and line.endswith('transition mismatch') for line in lines) and
                any(re.match(r'^phase=\d+ case=\d+ word=[0-9a-fA-F]{4} origin=\d+ ', line) for line in lines) and
                any(line.startswith('actual pin=') for line in lines) and
                any(line.startswith('expect pin=') for line in lines) and
                not any(line.startswith('PASS ') for line in lines))
    return (returncode == 0 and mismatch == 0 and
            all(lines.count(marker) == 1 for marker in (*markers, *CHECK_MARKERS)) and
            sum(line.startswith('PASS ') for line in lines) == len(markers))


def executable(value):
    resolved = shutil.which(value)
    require(resolved is not None, 'Required executable unavailable: ' + value)
    path = Path(resolved).resolve()
    require(path.is_file(), 'Executable must be a regular file: ' + str(path))
    return path


def text(value):
    return value.decode(errors='replace') if isinstance(value, bytes) else (value or '')


def command_record(command, output, timeout):
    """Save output even for a timeout; the caller decides whether a result passes."""
    try:
        run = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
        record = {'command': command, 'returncode': run.returncode, 'timed_out': False}
        content = run.stdout + run.stderr
    except subprocess.TimeoutExpired as error:
        record = {'command': command, 'returncode': None, 'timed_out': True}
        content = text(error.stdout) + text(error.stderr)
    output.write_text(content)
    record.update(timeout_seconds=timeout, log=output.name, log_sha256=sha(output))
    return record, content


def shown_value(log, step, signal):
    matches = []
    for line in log.splitlines():
        fields = line.split()
        if len(fields) == 5 and fields[:2] == [str(step), '\\' + signal]:
            require(fields[-1] and set(fields[-1]) <= {'0', '1'}, 'Undefined counterexample value')
            matches.append(int(fields[-1], 2))
    require(len(matches) == 1, 'Missing or duplicate counterexample signal: ' + signal)
    return matches[0]


def check_formal(record, log, directory, mutation):
    marker = ('SAT proof finished - model found: FAIL!' if mutation else
              'SAT proof finished - no model found: SUCCESS!')
    require(not record['timed_out'] and record['returncode'] == 0 and log.count(marker) == 1,
            'Solver did not establish the required outcome')
    require(not re.search(r'^Warning:|^ERROR:', log, re.MULTILINE), 'Solver reported a warning or error')
    if not mutation:
        return {'status': 'passed', 'kind': 'universal_binary_transition_proof'}
    values = {name: shown_value(log, 2, name) for name in
              ['disabled_valid', 'disabled_condition', 'disabled_previous_watchdog', 'watchdog']}
    require(values['disabled_valid'] == values['disabled_condition'] == 1 and
            values['disabled_previous_watchdog'] == 0 and values['watchdog'] != 0,
            'Counterexample does not demonstrate a disabled-watchdog violation')
    traces = {}
    for suffix in ('json', 'vcd'):
        path = directory / ('counterexample.' + suffix)
        require(path.is_file() and path.stat().st_size > 0, 'Missing formal counterexample')
        traces[suffix] = sha(path)
    return {'status': 'passed', 'kind': 'mutation_counterexample', 'values': values, 'trace_sha256': traces}


def formal_jobs(core, properties, mutant, solver, output):
    results = []
    for name, source, broken in [('disabled-watchdog', core, False),
                                 ('disabled-watchdog-mutant', mutant, True)]:
        folder = output / 'formal' / name
        folder.mkdir(parents=True, exist_ok=False)
        design = source.read_text()
        require(design.count('endmodule') == 1, 'Unique instrumentation site required')
        model = folder / 'model.v'
        model.write_text(design.replace('endmodule', properties.read_text() + '\nendmodule'))
        script = folder / 'job.ys'
        script.write_text('\n'.join([
            'read_verilog -formal ' + json.dumps(str(model)),
            'prep -top flex_core -flatten', 'chformal -lower', 'memory_map', 'opt', 'check -assert',
            'sat -seq 2 -set-init-def -set-def-inputs -prove-asserts -prove-skip 1 ' +
            ('-falsify' if broken else '-verify') + ' -show-inputs -show-outputs ' +
            ' '.join('-show ' + signal for signal in ['disabled_valid', 'disabled_condition',
                'disabled_previous_watchdog', 'disabled_previous_instruction', 'watchdog', 'pc']) +
            ' -dump_vcd ' + json.dumps(str(folder / 'counterexample.vcd')) +
            ' -dump_json ' + json.dumps(str(folder / 'counterexample.json'))]) + '\n')
        record, log = command_record([str(solver), '-Q', '-T', '-s', str(script)], folder / 'yosys.log', 120)
        result = {'name': name, 'status': 'failed', 'command': record,
                  'design_sha256': sha(source), 'model_sha256': sha(model), 'script_sha256': sha(script)}
        try:
            result.update(check_formal(record, log, folder, broken))
        finally:
            save(folder / 'result.json', result)
        results.append(result)
    require(len(results) == 2 and all(row['status'] == 'passed' for row in results), 'Incomplete formal results')
    return results


def run(args):
    output = args.output.resolve()
    require(not output.exists(), 'Output exists; choose a new directory')
    output.mkdir(parents=True)
    report = {'schema': 'buscraft-current-core-followup-result-v1',
              'status': 'incomplete', 'core_sha256': CORE_SHA256,
              'transitions': TRANSITIONS, 'runs': [], 'tools': {},
              'source_sha256': {}}

    def checkpoint():
        save(output / 'report.json', report)

    checkpoint()
    try:
        plan_path = HERE / 'plan.json'
        plan = load_plan(plan_path)
        report.update(control_cases=plan['control_cases'], coverage=plan['coverage'], limits=plan['limits'],
                      frozen_baseline=plan['frozen_baseline'])
        inputs = {ROOT / 'hardware/build3/src/flex_core.v': CORE_SHA256,
                  HERE / plan['testbench']['path']: plan['testbench']['sha256'],
                  plan_path: PLAN_SHA256, Path(__file__).resolve(): sha(Path(__file__)),
                  HERE / plan['property']['path']: plan['property']['sha256']}
        snapshots = {}
        for path, expected in inputs.items():
            require(path.is_file() and not path.is_symlink(), 'Regular input required: ' + str(path))
            actual = sha(path)
            report['source_sha256'][str(path.relative_to(ROOT))] = actual
            checkpoint()
            require(actual == expected, 'Pinned input differs: ' + str(path.relative_to(ROOT)))
            destination = output / 'source' / path.relative_to(ROOT)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, destination)
            require(sha(destination) == expected, 'Input changed while copying: ' + str(path))
            snapshots[path] = destination
        compiler, runtime, solver = executable(args.iverilog), executable(args.vvp), executable(args.yosys)
        for name, tool in (('iverilog', compiler), ('vvp', runtime), ('yosys', solver)):
            version, _ = command_record([str(tool), '-V'], output / (name + '-version.log'), 30)
            report['tools'][name] = {'path': str(tool), 'sha256': sha(tool), 'version': version}
            checkpoint()
            require(not version['timed_out'] and version['returncode'] == 0,
                    'Cannot identify tool version: ' + name)
        core = snapshots[ROOT / 'hardware/build3/src/flex_core.v']
        fixture = snapshots[HERE / plan['testbench']['path']]
        baseline_text = core.read_text()
        candidates = [('baseline', core)]
        for specification in plan['mutations']:
            path = output / 'mutants' / (specification['name'] + '.v')
            path.parent.mkdir(exist_ok=True)
            path.write_text(mutate(baseline_text, specification))
            candidates.append((specification['name'], path))
        for name, source in candidates:
            binary = output / (name + '.vvp')
            row = {'name': name, 'source_sha256': sha(source), 'accepted': False}
            report['runs'].append(row)
            command = [str(compiler), '-g2012', '-s', plan['testbench']['top'], '-o', str(binary),
                       str(source), str(fixture)]
            row['compile'], _ = command_record(command, output / (name + '-compile.log'), COMPILE_SECONDS)
            checkpoint()
            require(not row['compile']['timed_out'] and row['compile']['returncode'] == 0,
                    'Compilation failed; this is not defect detection: ' + name)
            require(binary.is_file(), 'Compiler produced no executable: ' + name)
            row['executable_sha256'] = sha(binary)
            row['execution'], stdout = command_record([str(runtime), str(binary)], output / (name + '.log'), RUN_SECONDS)
            row['accepted'] = (not row['execution']['timed_out'] and
                               classify(row['execution']['returncode'], stdout, plan, name != 'baseline'))
            checkpoint()
            require(row['accepted'], 'Unexpected simulation result: ' + name)
        report['formal'] = formal_jobs(core, snapshots[HERE / plan['property']['path']],
                                       output / 'mutants/mutant-watchdog-wrap.v', solver, output)
        checkpoint()
        for path, expected in inputs.items():
            require(sha(path) == sha(snapshots[path]) == expected, 'Input changed during replay: ' + str(path))
        for name, tool in (('iverilog', compiler), ('vvp', runtime), ('yosys', solver)):
            require(sha(tool) == report['tools'][name]['sha256'], 'Tool changed during replay: ' + name)
        require(len(report['runs']) == len(MUTATIONS) + 1, 'Incomplete execution inventory')
        report.update(status='passed', sources_unchanged=True, tools_unchanged=True)
        checkpoint()
        return report
    except Exception as error:
        report.update(status='failed', error=str(error), error_type=type(error).__name__)
        checkpoint()
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--iverilog', default='iverilog')
    parser.add_argument('--vvp', default='vvp')
    parser.add_argument('--yosys', default='yosys')
    args = parser.parse_args(argv)
    report = run(args)
    print(f"PASS: {report['transitions']} transitions, {report['control_cases']} controls and "
          f"{len(MUTATIONS)} rejected defects, one proof and its counterexample; {args.output.resolve() / 'report.json'}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
