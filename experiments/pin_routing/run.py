#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Snapshot and run public-port pin-routing acceptance, preserving failures."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
GENERATORS = ('tools/uart_program.py', 'tools/protocol_program.py', 'tools/hardware_profile.py')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def command(args, log, cwd):
    result = subprocess.run([str(x) for x in args], cwd=cwd, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True)
    log.write_text(result.stdout)
    if result.returncode:
        raise RuntimeError('%s exited %d; see %s' % (args[0], result.returncode, log))
    return result.stdout


def rows(path, expected=None):
    with path.open() as stream:
        data = list(csv.DictReader(stream))
    if expected is not None and len(data) != expected:
        raise AssertionError('wrong trace length: ' + str(path))
    if [int(row['cycle']) for row in data] != list(range(len(data))):
        raise AssertionError('noncontiguous trace: ' + str(path))
    return [(int(row['pins'], 16), int(row['oe'], 16), int(row['inputs'], 16)) for row in data]


def decode_uart(data, pin, period=128):
    """Decode resolved public input samples independently of the firmware model."""
    samples = [(sample[2] >> pin) & 1 for sample in data]
    found = []
    cursor = 1
    while cursor + period * 10 <= len(samples):
        if samples[cursor - 1] == 1 and samples[cursor] == 0:
            if samples[cursor + period // 2] != 0:
                raise AssertionError('UART start center is not low')
            value = sum(samples[cursor + period + period // 2 + bit * period] << bit
                        for bit in range(8))
            if samples[cursor + 9 * period + period // 2] != 1:
                raise AssertionError('UART stop center is not high')
            found.append({'start_cycle': cursor, 'value': value})
            cursor += 10 * period
        else:
            cursor += 1
    return found


def audit(output, log):
    passed = re.findall(r'^PASS (.+)$', log, re.M)
    result = re.search(r'^RESULT cases=(\d+) assertions=(\d+)$', log, re.M)
    if not result or int(result.group(1)) != len(passed) or len(set(passed)) != len(passed):
        raise AssertionError('missing, duplicated or inconsistent PASS records')
    input_cases = [p for p in passed if p.startswith('input_e')]
    output_cases = [p for p in passed if p.startswith('output_e')]
    expected_inputs = {f'input_e{e}_l{l}_p{p}_both_levels' for e in range(2) for l in range(4) for p in range(8)}
    expected_outputs = {p.replace('input_', 'output_') for p in expected_inputs}
    if set(input_cases) != expected_inputs or set(output_cases) != expected_outputs:
        raise AssertionError('mapping matrix incomplete')
    alone, busy = rows(output / 'peer_alone.csv', 5000), rows(output / 'peer_config.csv', 5000)
    if [(p & 240, oe & 240) for p, oe, _ in alone] != [(p & 240, oe & 240) for p, oe, _ in busy]:
        raise AssertionError('peer configuration changed running engine public pins/OE')
    decoded = {}
    for pin in (6, 2):
        data = rows(output / ('uart_pin%d.csv' % pin))
        if any(oe & ~(1 << pin) for _, oe, _ in data):
            raise AssertionError('UART enabled an unintended physical pin')
        found = decode_uart(data, pin)
        if [item['value'] for item in found] != [0xA5]:
            raise AssertionError('independent UART decode did not produce one A5 byte')
        decoded[str(pin)] = found
    return dict(cases=passed, directed_cases=len(passed), public_port_assertions=int(result.group(2)),
                input_mappings=64, output_mappings=64, levels_per_mapping=2,
                peer_trace_cycles=5000, independently_decoded_uart=decoded)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--iverilog', default=shutil.which('iverilog'))
    parser.add_argument('--vvp', default=shutil.which('vvp'))
    parser.add_argument('--rtl-dir', type=Path, default=ROOT / 'experiments/pin_routing/rtl')
    args = parser.parse_args()
    if not args.iverilog or not args.vvp:
        parser.error('explicit installed --iverilog and --vvp are required')
    output = args.output.resolve()
    if output.exists():
        parser.error('output exists; select a fresh path to preserve it')
    output.mkdir(parents=True)
    report = dict(schema='configurable-pin-routing-public-ports-v1', status='running',
                  limits=['Directed digital tests, not exhaustive verification.',
                          'No physical design, analog behavior or manufactured-silicon result.',
                          'No existing release or accepted evidence replaced.'])
    rc = 1
    try:
        sources = [ROOT / 'src/flex_core.v', args.rtl_dir.resolve() / 'flex_loader.v',
                   args.rtl_dir.resolve() / 'flex_top.v', ROOT / 'experiments/pin_routing/testbench.v']
        provenance = sources + [Path(__file__).resolve(), ROOT / 'experiments/pin_routing/plan.md']
        provenance += [ROOT / item for item in GENERATORS]
        snapshot = output / 'sources'; snapshot.mkdir()
        hashes, copies = {}, {}
        for index, source in enumerate(provenance):
            hashes[str(source)] = sha(source)
            destination = snapshot / ('%02d-%s' % (index, source.name))
            shutil.copyfile(source, destination)
            if sha(destination) != hashes[str(source)]:
                raise AssertionError('snapshot changed source ' + str(source))
            copies[str(source)] = str(destination)
        report.update(source_hashes=hashes, source_snapshots=copies)
        tool_hashes = {str(Path(tool).resolve()): sha(Path(tool).resolve())
                       for tool in (args.iverilog, args.vvp, sys.executable)}
        for tool in (args.iverilog, args.vvp):
            real_binary = Path(tool).resolve().parent.parent / 'libexec' / Path(tool).name
            if real_binary.is_file():
                tool_hashes[str(real_binary)] = sha(real_binary)
        report['tool_hashes'] = tool_hashes
        for executable in (args.iverilog, args.vvp):
            command([executable, '-V'], output / (Path(executable).name + '-version.log'), output)
        generator_root = output / 'generator_sources'
        for name in GENERATORS:
            destination = generator_root / name; destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(copies[str(ROOT / name)], destination)
        generation_code = ('import json,sys;sys.path.insert(0,sys.argv[1]);'
                           'from tools.uart_program import uart_program;'
                           'from tools.protocol_program import uart_rx_program;'
                           'print(json.dumps(dict(uart_tx=uart_program([165],128,profile="flex-v2"),'
                           'uart_rx=uart_rx_program(128,profile="flex-v2"))))')
        generated = json.loads(command([sys.executable, '-I', '-B', '-c', generation_code, generator_root],
                                       output / 'generated-firmware.json', output))
        if {name: len(words) for name, words in generated.items()} != dict(uart_tx=11, uart_rx=16):
            raise AssertionError('unexpected generated program lengths')
        for name, words in generated.items():
            (output / (name + '.hex')).write_text(''.join('%04x\n' % word for word in words))
        report['programs'] = {name: dict(words=len(words), sha256=sha(output / (name + '.hex')))
                              for name, words in generated.items()}
        compile_command = [args.iverilog, '-g2012', '-s', 'pin_routing_tb', '-o', output / 'test.vvp']
        compile_command += [copies[str(source)] for source in sources]
        report['compile_command'] = [str(arg) for arg in compile_command]
        command(compile_command, output / 'compile.log', output)
        log = command([args.vvp, output / 'test.vvp', '+OUT_DIR=' + str(output)], output / 'simulation.log', output)
        report.update(audit(output, log))
        for source, expected in hashes.items():
            if sha(Path(source)) != expected or sha(Path(copies[source])) != expected:
                raise AssertionError('source changed during run: ' + source)
        for tool, expected in tool_hashes.items():
            if sha(Path(tool)) != expected:
                raise AssertionError('tool changed during run: ' + tool)
        report.update(status='pass', inputs_unchanged=True, compiled_from_snapshots=True)
        rc = 0
    except Exception as error:
        report.update(status='fail', failure=str(error))
    report['evidence_hashes'] = {p.name: sha(p) for p in sorted(output.glob('*.csv'))}
    (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(report['status'].upper(), output / 'report.json')
    if report['status'] != 'pass':
        print(report['failure'], file=sys.stderr)
    return rc


if __name__ == '__main__':
    sys.exit(main())
