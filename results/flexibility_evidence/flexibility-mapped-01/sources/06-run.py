#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run experiment-only public-port tests, keeping all failed output directories.

Requires an already-installed native Icarus. No container or dependency fetch.
Mapped replay accepts --netlist and repeatable --cell-model; no timing annotation.
"""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.flexibility.firmware import MESSAGE, PERIOD, programs


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(cmd, log, cwd):
    result = subprocess.run([str(x) for x in cmd], cwd=str(cwd),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            universal_newlines=True)
    log.write_text(result.stdout)
    if result.returncode:
        raise RuntimeError('{} failed ({}): {}'.format(cmd[0], result.returncode, log))
    return result.stdout


def trace(path):
    with path.open() as f:
        rows = list(csv.DictReader(f))
    if len(rows) != 16000:
        raise AssertionError('expected 16000 captured cycles, got {}'.format(len(rows)))
    if [int(row['cycle']) for row in rows] != list(range(16000)):
        raise AssertionError('trace cycle indices are not continuous')
    return [(int(row['pins'], 16), int(row['oe'], 16)) for row in rows]


def decode_uart(rows):
    # Independently decode externally observable P4 with a pulled-up idle bus.
    pin = [((p >> 4) & 1) if (oe & 16) else 1 for p, oe in rows]
    decoded = []
    starts = []
    cursor = 1
    while cursor + 10 * PERIOD < len(pin):
        if pin[cursor - 1] == 1 and pin[cursor] == 0:
            start = cursor
            starts.append(start)
            if pin[start + PERIOD // 2] != 0:
                raise AssertionError('invalid UART start center')
            value = sum(pin[start + PERIOD + PERIOD // 2 + bit * PERIOD] << bit
                        for bit in range(8))
            if pin[start + 9 * PERIOD + PERIOD // 2] != 1:
                raise AssertionError('invalid UART stop center')
            decoded.append(value)
            cursor = start + 10 * PERIOD
        else:
            cursor += 1
    return bytes(decoded), starts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--iverilog', default=shutil.which('iverilog'))
    parser.add_argument('--vvp', default=shutil.which('vvp'))
    replacement = parser.add_mutually_exclusive_group()
    replacement.add_argument('--netlist', type=Path)
    replacement.add_argument('--candidate-rtl', type=Path, help='combined experiment RTL override for controlled mutations')
    parser.add_argument('--cell-model', type=Path, action='append', default=[])
    args = parser.parse_args()
    if not args.iverilog or not args.vvp:
        parser.error('supply installed --iverilog and --vvp executables')
    output = args.output.resolve()
    if output.exists():
        parser.error('output already exists; preserved, select a fresh path')
    output.mkdir(parents=True)
    report = {'schema': 'flexibility-public-port-v1', 'status': 'running',
              'kind': 'mapped-digital' if args.netlist else 'rtl-digital',
              'limits': ['Directed digital tests, not exhaustive verification.',
                         'No SDF, pad electrical model, timing closure or physical test.',
                         'A >64-word diagnostic is a capacity demonstration, not a new protocol.',
                         'One directed peer-activity schedule, not every possible phase alignment.',
                         'No production source or accepted evidence replaced.']}
    try:
        generated = programs()
        for name, words in generated.items():
            (output / (name + '.hex')).write_text(''.join('{:04x}\n'.format(w) for w in words))
        report['program_words'] = {name: len(words) for name, words in generated.items()}
        sources = [ROOT / 'src/project.v', ROOT / 'src/programmable_output.v',
                   ROOT / 'experiments/flexibility/testbench.v']
        if args.netlist or args.candidate_rtl:
            sources += [(args.netlist or args.candidate_rtl).resolve()] + [p.resolve() for p in args.cell_model]
        else:
            sources += sorted((ROOT / 'experiments/flexibility/rtl').glob('*.v'))
        provenance = sources + [Path(__file__).resolve(), ROOT / 'experiments/flexibility/firmware.py',
                                ROOT / 'experiments/flexibility/plan.md',
                                ROOT / 'tools/uart_program.py', ROOT / 'tools/protocol_program.py',
                                ROOT / 'experiments/transaction_lifetime/program.py',
                                ROOT / 'experiments/robust_trigger/program.py']
        report['source_hashes'] = {str(p): sha(p) for p in provenance}
        report['program_hashes'] = {p.name: sha(p) for p in sorted(output.glob('*.hex'))}
        snapshot = output / 'sources'
        snapshot.mkdir()
        for i, source in enumerate(provenance):
            shutil.copyfile(str(source), str(snapshot / ('{:02d}-'.format(i) + source.name)))
        report['tool_hashes'] = {}
        for tool in (args.iverilog, args.vvp):
            executable = Path(tool).resolve()
            report['tool_hashes'][str(executable)] = sha(executable)
            # OSS CAD Suite uses shell launchers; hash its actual native binary too.
            binary = executable.parent.parent / 'libexec' / executable.name
            if binary.is_file():
                report['tool_hashes'][str(binary)] = sha(binary)
        run([args.iverilog, '-V'], output / 'iverilog-version.log', ROOT)
        run([args.vvp, '-V'], output / 'vvp-version.log', ROOT)
        command = [args.iverilog, '-g2012', '-s', 'flexibility_tb', '-o', output / 'test.vvp'] + sources
        report['compile_command'] = [str(x) for x in command]
        run(command, output / 'compile.log', ROOT)
        log = run([args.vvp, output / 'test.vvp', '+OUT_DIR=' + str(output)], output / 'simulation.log', ROOT)
        passed = re.findall(r'^PASS (.+)$', log, re.M)
        result = re.search(r'^RESULT cases=(\d+) assertions=(\d+)$', log, re.M)
        if not result or int(result.group(1)) != len(passed):
            raise AssertionError('missing or inconsistent test result')
        alone = trace(output / 'uart_alone.csv')
        peer = trace(output / 'uart_peer_activity.csv')
        if [(p >> 4, e >> 4) for p, e in alone] != [(p >> 4, e >> 4) for p, e in peer]:
            raise AssertionError('peer activity altered cycle-exact engine-1 protocol pins/OE')
        decoded, starts = decode_uart(peer)
        if decoded != MESSAGE:
            raise AssertionError('decoded UART {!r} differs from {!r}'.format(decoded, MESSAGE))
        report.update(status='pass', directed_cases=len(passed), cases=passed,
                      public_port_assertions=int(result.group(2)),
                      peer_comparison_cycles=len(peer), decoded_uart=decoded.decode('ascii'),
                      uart_start_cycles=starts, uart_period_core_clocks=PERIOD,
                      unchanged_firmware_compatibility=['uart_tx', 'spi_master', 'i2c_read', 'repaired_trigger64'])
        print('PASS {} directed cases; {} public-port assertions; {} cycle-equivalent peer samples; UART {!r}'.format(
            len(passed), result.group(2), len(peer), decoded))
    except Exception as exc:
        report.update(status='fail', failure=str(exc))
        print('FAIL: ' + str(exc), file=sys.stderr)
        return_code = 1
    else:
        return_code = 0
    (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    return return_code


if __name__ == '__main__':
    sys.exit(main())
