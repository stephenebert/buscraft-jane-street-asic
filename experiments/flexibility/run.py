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
GENERATORS = ['experiments/flexibility/firmware.py', 'tools/uart_program.py',
              'tools/hardware_profile.py', 'tools/protocol_program.py', 'experiments/transaction_lifetime/program.py',
              'experiments/robust_trigger/program.py']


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


def decode_uart(rows, period):
    # Independently decode externally observable P4 with a pulled-up idle bus.
    pin = [((p >> 4) & 1) if (oe & 16) else 1 for p, oe in rows]
    decoded = []
    starts = []
    cursor = 1
    while cursor + 10 * period < len(pin):
        if pin[cursor - 1] == 1 and pin[cursor] == 0:
            start = cursor
            starts.append(start)
            if pin[start + period // 2] != 0:
                raise AssertionError('invalid UART start center')
            value = sum(pin[start + period + period // 2 + bit * period] << bit
                        for bit in range(8))
            if pin[start + 9 * period + period // 2] != 1:
                raise AssertionError('invalid UART stop center')
            decoded.append(value)
            cursor = start + 10 * period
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
        sources = [ROOT / 'src/project.v', ROOT / 'src/programmable_output.v',
                   ROOT / 'experiments/flexibility/testbench.v']
        if args.netlist or args.candidate_rtl:
            sources += [(args.netlist or args.candidate_rtl).resolve()] + [p.resolve() for p in args.cell_model]
        else:
            sources += sorted((ROOT / 'experiments/flexibility/rtl').glob('*.v'))
        provenance = sources + [Path(__file__).resolve(), ROOT / 'experiments/flexibility/plan.md']
        provenance += [ROOT / name for name in GENERATORS]
        report['source_hashes'] = {str(p): sha(p) for p in provenance}
        snapshot = output / 'sources'
        snapshot.mkdir()
        source_snapshots = {}
        for i, source in enumerate(provenance):
            destination = snapshot / ('{:02d}-'.format(i) + source.name)
            shutil.copyfile(str(source), str(destination))
            expected = report['source_hashes'][str(source)]
            if sha(destination) != expected or sha(source) != expected:
                raise AssertionError('source changed while snapshotting: ' + str(source))
            source_snapshots[str(source)] = str(destination)
        report['source_snapshots'] = source_snapshots
        report['tool_hashes'] = {}
        for tool in (args.iverilog, args.vvp, sys.executable):
            executable = Path(tool).resolve()
            report['tool_hashes'][str(executable)] = sha(executable)
            # OSS CAD Suite uses shell launchers; hash its actual native binary too.
            binary = executable.parent.parent / 'libexec' / executable.name
            if binary.is_file():
                report['tool_hashes'][str(binary)] = sha(binary)
        # Import only the copied generator tree in a fresh, isolated interpreter.
        # Loading the live modules before snapshotting could bind stale imported
        # code to newer file hashes when another task edits a generator.
        generator_root = output / 'generator_sources'
        generator_hashes = {}
        for name in GENERATORS:
            destination = generator_root / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source_snapshots[str(ROOT / name)], str(destination))
            generator_hashes[str(destination)] = report['source_hashes'][str(ROOT / name)]
        generation_code = (
            'import json,sys; sys.path.insert(0,sys.argv[1]); '
            'from experiments.flexibility.firmware import MESSAGE,PERIOD,programs; '
            'print(json.dumps(dict(message_hex=MESSAGE.hex(),period=PERIOD,programs=programs())))')
        generation_command = [sys.executable, '-I', '-B', '-c', generation_code, generator_root]
        report['generation_command'] = [str(x) for x in generation_command]
        report['generator_source_hashes'] = generator_hashes
        generation = json.loads(run(generation_command, output / 'firmware-generation.json', output))
        generated = generation['programs']
        message, period = bytes.fromhex(generation['message_hex']), generation['period']
        for name, words in generated.items():
            (output / (name + '.hex')).write_text(''.join('{:04x}\n'.format(w) for w in words))
        report['program_words'] = {name: len(words) for name, words in generated.items()}
        report['program_hashes'] = {p.name: sha(p) for p in sorted(output.glob('*.hex'))}
        run([args.iverilog, '-V'], output / 'iverilog-version.log', ROOT)
        run([args.vvp, '-V'], output / 'vvp-version.log', ROOT)
        command = [args.iverilog, '-g2012', '-s', 'flexibility_tb', '-o', output / 'test.vvp']
        command += [source_snapshots[str(source)] for source in sources]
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
        decoded, starts = decode_uart(peer, period)
        if decoded != message:
            raise AssertionError('decoded UART {!r} differs from {!r}'.format(decoded, message))
        for source, expected in report['source_hashes'].items():
            if sha(Path(source)) != expected or sha(Path(source_snapshots[source])) != expected:
                raise AssertionError('source changed during run: ' + source)
        for source, expected in {**report['tool_hashes'], **generator_hashes}.items():
            if sha(Path(source)) != expected:
                raise AssertionError('tool or copied generator changed during run: ' + source)
        for name, expected in report['program_hashes'].items():
            if sha(output / name) != expected:
                raise AssertionError('generated firmware changed during run: ' + name)
        report.update(status='pass', directed_cases=len(passed), cases=passed,
                      inputs_unchanged=True, compiled_from_snapshots=True,
                      public_port_assertions=int(result.group(2)),
                      peer_comparison_cycles=len(peer), decoded_uart=decoded.decode('ascii'),
                      uart_start_cycles=starts, uart_period_core_clocks=period,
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
