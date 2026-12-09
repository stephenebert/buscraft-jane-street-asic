#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Add byte-operation watchdog checks to the current-core formal rerun.

The caller supplies a frozen source snapshot and tools. This does not edit RTL,
replace historical proofs, or claim arithmetic correctness for the whole ISA.
"""
import argparse
import csv
import difflib
import hashlib
import json
from pathlib import Path
import re
import subprocess
import time

CORE_SHA256 = 'ac574a7a398fe23e1d275e266706a111628ce7dc7665e4f739ff42d31acedb39'
MUTATION_OLD = "4'h4: accumulator <= instruction[7:0];"
MUTATION_NEW = "4'h4: begin accumulator <= instruction[7:0]; watchdog <= 20'd0; end"
WORDS = [0x1000, 0xb004, 0xe001, 0x4481, 0x4a00, 0x4500,
         0x4600, 0x4707, 0x488c, 0x4900, 0x4000, 0x3003]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def command(arguments, directory, log):
    started = time.monotonic()
    record = {'command': [str(v) for v in arguments], 'timeout_seconds': 120}
    try:
        completed = subprocess.run(record['command'], cwd=directory,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   timeout=120)
        raw = completed.stdout
        record.update(returncode=completed.returncode, timed_out=False)
    except subprocess.TimeoutExpired as exc:
        raw = exc.stdout or b''
        record.update(returncode=None, timed_out=True)
    Path(log).write_bytes(raw)
    text = raw.decode(errors='replace')
    record.update(seconds=round(time.monotonic() - started, 4), log_sha256=sha(log),
                  warnings=re.findall(r'^Warning:.*$', text, re.MULTILINE))
    save(str(log) + '.command.json', record)
    return record, text


def shown_value(log, step, signal):
    """Read a defined binary value from the solver's saved trace table."""
    matches = []
    for line in log.splitlines():
        fields = line.split()
        if len(fields) == 5 and fields[:2] == [str(step), '\\' + signal]:
            require(set(fields[-1]) <= {'0', '1'} and fields[-1],
                    'undefined counterexample signal: ' + signal)
            matches.append(int(fields[-1], 2))
    require(len(matches) == 1, 'missing or duplicate counterexample signal: ' + signal)
    return matches[0]


def mutation_mechanism(directory, log):
    directory = Path(directory)
    require((directory/'counterexample.json').is_file() and
            (directory/'counterexample.vcd').is_file(), 'missing mutation traces')
    names = ['byte_valid', 'byte_condition', 'byte_previous_watchdog',
             'byte_previous_instruction', 'watchdog']
    values = {name: shown_value(log, 2, name) for name in names}
    require(values['byte_valid'] == values['byte_condition'] == 1,
            'mutation assertion monitor was not enabled')
    require(values['byte_previous_watchdog'] > 1 and values['watchdog'] == 0,
            'counterexample is not watchdog disarming from an active budget')
    require(values['byte_previous_instruction'] >> 8 == 0x44,
            'counterexample does not exercise the mutated byte operation')
    return dict(monitor_enabled_at_step=2, values=values,
                json_sha256=sha(directory/'counterexample.json'),
                vcd_sha256=sha(directory/'counterexample.vcd'),
                scope='Universal binary transition; not a reset-reachable state claim.')


def transition(source, directory, yosys, mutation=False):
    directory.mkdir(parents=True, exist_ok=False)
    original = (source/'src/flex_core.v').read_text()
    design = original
    if mutation:
        require(design.count(MUTATION_OLD) == 1, 'byte mutation site must be unique')
        design = design.replace(MUTATION_OLD, MUTATION_NEW, 1)
        (directory/'mutation.diff').write_text(''.join(difflib.unified_diff(
            original.splitlines(True), design.splitlines(True),
            fromfile='original/flex_core.v', tofile='mutant/flex_core.v')))
    properties = (source/'experiments/formal_current40/byte_properties.vh').read_text()
    require(design.count('endmodule') == 1, 'core instrumentation anchor differs')
    model = design.replace('endmodule', properties + '\nendmodule')
    (directory/'design.v').write_text(design)
    (directory/'model.v').write_text(model)
    (directory/'instrumentation.diff').write_text(''.join(difflib.unified_diff(
        design.splitlines(True), model.splitlines(True), fromfile='design.v', tofile='model.v')))
    shown = ['byte_valid', 'byte_condition', 'byte_previous_watchdog',
             'byte_previous_instruction', 'byte_previous_pins', 'byte_previous_directions',
             'watchdog', 'instruction', 'pc', 'program_valid']
    script = '\n'.join([
        'read_verilog -formal model.v', 'prep -top flex_core -flatten',
        'chformal -lower', 'memory_map', 'opt', 'check -assert',
        'sat -seq 2 -set-init-def -set-def-inputs -prove-asserts -prove-skip 1 ' +
        ('-falsify' if mutation else '-verify') + ' -show-inputs -show-outputs ' +
        ' '.join('-show ' + name for name in shown) +
        ' -dump_vcd counterexample.vcd -dump_json counterexample.json']) + '\n'
    (directory/'job.ys').write_text(script)
    record, log = command([yosys, '-Q', '-T', '-s', 'job.ys'], directory, directory/'yosys.log')
    marker = ('SAT proof finished - model found: FAIL!' if mutation else
              'SAT proof finished - no model found: SUCCESS!')
    passed = record['returncode'] == 0 and not record['warnings'] and marker in log
    result = dict(status='passed' if passed else 'failed', command=record,
                  kind='mutation_counterexample' if mutation else 'universal_binary_transition_proof',
                  design_sha256=sha(directory/'design.v'), model_sha256=sha(directory/'model.v'),
                  script_sha256=sha(directory/'job.ys'), expected_marker=marker)
    if mutation and passed:
        try:
            result['counterexample'] = mutation_mechanism(directory, log)
        except ValueError as exc:
            result.update(status='failed', mechanism_error=str(exc))
    save(directory/'result.json', result)
    return result


def audit_witness(path):
    with Path(path).open() as stream:
        rows = [{name: int(value) for name, value in row.items()}
                for row in csv.DictReader(stream)]
    require(len(rows) > 256, 'witness is too short')
    require([r['cycle'] for r in rows] == list(range(1, len(rows) + 1)), 'missing edge record')
    require(all(b['time_ps'] - a['time_ps'] == 25000 for a, b in zip(rows, rows[1:])),
            'witness clock is not the declared 25 ns')
    require(rows[0]['rst_n'] == rows[1]['rst_n'] == 0 and
            all(r['rst_n'] == 1 for r in rows[2:]), 'public reset sequence differs')
    require(all(r['enable'] == 1 for r in rows), 'enable changes')
    require(all(r[name] == 0 for r in rows for name in
                ['stop', 'clear_program', 'resume', 'write_tx', 'write_pc', 'write_count',
                 'host_data', 'pin_inputs']), 'unexpected public control')
    require([(r['program_address'], r['program_data']) for r in rows if r['program_write']]
            == list(enumerate(WORDS)), 'public program upload differs')
    require(sum(r['start'] for r in rows) == 1, 'witness must use exactly one START')
    require(sum(r['watchdog'] == 256 for r in rows) == 1, 'watchdog reloaded')
    first = next(i for i, row in enumerate(rows) if row['watchdog'] == 256)
    countdown = rows[first:]
    require([r['watchdog'] for r in countdown] == list(range(256, -1, -1)),
            'watchdog did not count down on every edge')
    require(countdown[0]['time_ps'] - rows[first-1]['time_ps'] == 25000,
            'missing LIMIT execution edge')
    require(all(r['running'] == 1 and r['directions'] == 4 and r['pins'] == 0 and
                r['paused'] == r['done'] == r['fault'] == 0 for r in countdown[:-1]),
            'output was not active throughout the countdown')
    executed = countdown[:-2]  # W>1 rows describe instructions actually executed next.
    classes = sorted({(r['instruction'] >> 8) & 15 for r in executed
                      if r['instruction'] >> 12 == 4 and 4 <= ((r['instruction'] >> 8) & 15) <= 10})
    require(classes == list(range(4, 11)), 'some byte-operation classes never executed')
    require(all(r['instruction'] == WORDS[r['pc']] for r in countdown),
            'selected instruction differs from uploaded program')
    before, final = countdown[-2:]
    require(before['instruction'] == 0x4600 and before['watchdog'] == 1 and before['received'] != 0,
            'expiry did not coincide with ADD')
    require(final['watchdog'] == final['directions'] == final['running'] == final['paused'] == final['done'] == 0
            and final['fault'] == 1 and final['pins'] == before['pins'] == 0,
            'expiry did not release, stop and fault without a latch transition')
    require(final['accumulator'] == before['accumulator'] and final['pc'] == before['pc'],
            'byte instruction executed on the expiry edge')
    return dict(cycles=len(rows), period_ps=25000, countdown_edges=256,
                countdown_elapsed_ps=final['time_ps'] - countdown[0]['time_ps'],
                observed_byte_classes=classes, expiry_instruction=before['instruction'],
                expiry_watchdog=final['watchdog'], output_active_edges=len(countdown)-1,
                final_fault=final['fault'])


def witness(source, directory, iverilog, vvp):
    directory.mkdir(parents=True, exist_ok=False)
    compile_record, _ = command([iverilog, '-g2012', '-s', 'byte_witness', '-o', 'simulation.vvp',
                                source/'src/flex_core.v',
                                source/'experiments/formal_current40/byte_witness.v'],
                               directory, directory/'compile.log')
    result = dict(status='failed', compile=compile_record)
    if compile_record['returncode'] == 0 and not compile_record['warnings']:
        run_record, log = command([vvp, 'simulation.vvp'], directory, directory/'simulation.log')
        result['run'] = run_record
        if run_record['returncode'] == 0 and not run_record['warnings'] and 'BYTE_WITNESS_PASS ' in log:
            try:
                result['observation'] = audit_witness(directory/'edges.csv')
                result['status'] = 'passed'
            except (ValueError, KeyError, IndexError, StopIteration, OSError) as exc:
                result['audit_error'] = repr(exc)
    for name in ['simulation.vvp', 'edges.csv', 'witness.vcd']:
        if (directory/name).is_file():
            result[name + '_sha256'] = sha(directory/name)
    save(directory/'result.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    for name in ['yosys', 'iverilog', 'vvp']:
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    result = run_checks(args.source, args.output, args.yosys, args.iverilog, args.vvp)
    print(json.dumps(result, indent=2))
    return 0 if result['status'] == 'passed' else 1


def run_checks(source, output, yosys, iverilog, vvp):
    """Execute only the snapshotted inputs; output must be a new directory."""
    source, output = Path(source).resolve(), Path(output).resolve()
    require(not output.exists(), 'preserve earlier byte-check observations')
    require(sha(source/'src/flex_core.v') == CORE_SHA256, 'current core differs')
    names = ['src/flex_core.v', 'experiments/formal_current40/byte_properties.vh',
             'experiments/formal_current40/byte_witness.v', 'experiments/formal_current40/byte_checks.py']
    hashes = {name: sha(source/name) for name in names}
    output.mkdir(parents=True, exist_ok=False)
    result = dict(schema='buscraft-current40-byte-watchdog-v1', status='running',
                  core_sha256=CORE_SHA256, source_files=hashes,
                  limits=['Full-width binary transition property over actual memory and arbitrary inputs.',
                          'No proof of complete byte arithmetic or unconditional eventual termination.',
                          'Witness uses public core controls, not the serial loader or both-engine top.',
                          'Formal transitions have no physical time; the separate RTL witness uses 25 ns.',
                          'No SDF, CDC, analog pad, board or silicon claim.'])
    save(output/'result.json', result)
    try:
        result['proof'] = transition(source, output/'proof', Path(yosys).resolve())
        result['mutation'] = transition(source, output/'mutation', Path(yosys).resolve(), mutation=True)
        result['witness'] = witness(source, output/'witness', Path(iverilog).resolve(), Path(vvp).resolve())
        require(all(sha(source/name) == value for name, value in hashes.items()),
                'byte-check source changed during execution')
        result['status'] = 'passed' if all(result[name]['status'] == 'passed'
                                         for name in ['proof', 'mutation', 'witness']) else 'failed'
    except Exception as exc:
        result.update(status='failed', error=repr(exc))
        raise
    finally:
        save(output/'result.json', result)
    return result


if __name__ == '__main__':
    raise SystemExit(main())
