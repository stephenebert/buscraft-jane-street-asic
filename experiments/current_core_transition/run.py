#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the current core against an independent one-step oracle and twelve defects.

The plan and source hashes are fixed. Output must be a new directory; failures,
commands, logs, tool identities and source copies are retained there. No Git,
network access or production-source edits are needed.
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
PLAN_SHA256 = 'dc397a1afe2e7274dc16670fdcee03052bac095691ea952a74b8d0e4a9403fde'
TRANSITIONS = 1311232
CONTROL_CASES = 32
COVERAGE = {'encoding_cases': 1048576, 'encoding_legal_cases': 177008,
            'encoding_invalid_cases': 871568, 'byte_cases': 262144,
            'transfer_cases': 512, 'control_cases': CONTROL_CASES}
CHECK_MARKERS = ('CHECK current encoding cases 1048576 legal=177008 invalid=871568',
                 'CHECK current byte cases 262144', 'CHECK current transfer cases 512')
MUTATIONS = (
    'mutant-fault-drive', 'mutant-jpin-upper', 'mutant-rx-reverse',
    'mutant-xor-as-or', 'mutant-add-as-xor', 'mutant-crc-msb-bit',
    'mutant-crc-lsb-bit', 'mutant-acc-to-tx', 'mutant-acc-to-rx',
    'mutant-reserved-xor', 'mutant-fetch-address', 'mutant-readback-running',
)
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
    require(plan['schema'] == 'buscraft-current-core-transition-plan-v1', 'Plan schema differs')
    require(plan['core_sha256'] == CORE_SHA256, 'Plan core differs')
    require(plan['transitions'] == TRANSITIONS, 'Plan transition count differs')
    require(plan['coverage'] == COVERAGE, 'Plan category counts differ')
    require(plan['pass_marker'] == f'PASS current instruction transition cases {TRANSITIONS}',
            'Plan pass marker differs')
    require(type(plan['control_cases']) is int and plan['control_cases'] == CONTROL_CASES,
            'Plan control-case count differs')
    require(plan['control_marker'] == f"PASS current control cases {plan['control_cases']}",
            'Plan control marker differs')
    require(tuple(m['name'] for m in plan['mutations']) == MUTATIONS,
            'Complete ordered mutation catalog required')
    require(plan['testbench']['path'] == 'core_transition_tb.v', 'Unexpected testbench path')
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


def run(args):
    output = args.output.resolve()
    require(not output.exists(), 'Output exists; choose a new directory')
    output.mkdir(parents=True)
    report = {'schema': 'buscraft-current-core-transition-result-v1',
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
                  plan_path: PLAN_SHA256, Path(__file__).resolve(): sha(Path(__file__))}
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
        compiler, runtime = executable(args.iverilog), executable(args.vvp)
        for name, tool in (('iverilog', compiler), ('vvp', runtime)):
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
        for path, expected in inputs.items():
            require(sha(path) == sha(snapshots[path]) == expected, 'Input changed during replay: ' + str(path))
        for name, tool in (('iverilog', compiler), ('vvp', runtime)):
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
    args = parser.parse_args(argv)
    report = run(args)
    print(f"PASS: {report['transitions']} transitions, {report['control_cases']} controls and "
          f"{len(MUTATIONS)} rejected defects; {args.output.resolve() / 'report.json'}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
