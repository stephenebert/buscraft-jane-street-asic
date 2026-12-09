#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Candidate host adapter -> native Icarus -> public pins, with retained controls.

No board/SDK or Linux integration claim. Simulator time advances on explicit
bridge operations, not Python wall time. Existing output directories are refused.
"""
import argparse
import csv
import hashlib
import importlib.util
import json
from pathlib import Path
import select
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ['experiments/flexibility/host.py', 'experiments/flexibility/host_tb.v',
           'experiments/flexibility/check_host.py', 'experiments/flexibility/firmware.py',
           'experiments/flexibility/plan.md', 'experiments/flexibility/run.py',
           'tools/hardware_profile.py', 'tools/protocol_program.py', 'tools/uart_program.py',
           'experiments/transaction_lifetime/program.py', 'experiments/robust_trigger/program.py']


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2) + '\n')


class Simulation:
    def __init__(self, vvp, executable, output):
        self.output = output
        self.log = (output / 'bridge-stderr.log').open('w')
        self.process = subprocess.Popen([vvp, str(executable), '+OUT_DIR=' + str(output)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log,
            text=True, bufsize=1)
        self.sequence = 0
        self.cycle = 0
        self.external = 255
        self.sample = {}

    def call(self, operation, argument=0):
        self.sequence += 1
        self.process.stdin.write('{} {} {}\n'.format(self.sequence, operation, argument))
        self.process.stdin.flush()
        if not select.select([self.process.stdout], [], [], 20)[0]:
            raise RuntimeError('simulator bridge reply timeout')
        line = self.process.stdout.readline()
        if operation == 9:
            if line.strip() != 'CLOSED':
                raise RuntimeError('unexpected simulator close: ' + line)
            return
        fields = line.split()
        if len(fields) != 8 or fields[0] != 'OK' or int(fields[1]) != self.sequence:
            raise RuntimeError('invalid simulator reply: ' + line)
        self.cycle = int(fields[2])
        self.sample = dict(zip(('ui', 'uo', 'pins', 'oe', 'external'),
                              [int(value, 16) for value in fields[3:]]))
        return self.sample

    def read_uo(self):
        return self.call(0)['uo']

    def write_ui(self, value):
        self.call(1, value)

    def advance(self, cycles):
        self.call(2, cycles)

    def inputs(self, value):
        self.external = value
        self.call(4, value)

    def reset(self):
        self.call(5, 0)
        self.call(3, 0)
        self.write_ui(0)
        self.inputs(255)
        self.advance(5)
        self.call(3, 1)
        self.advance(5)

    def close(self):
        try:
            if self.process.poll() is None:
                self.call(9)
                self.process.wait(timeout=5)
        finally:
            if self.process.poll() is None:
                self.process.kill()
                self.process.wait(timeout=5)
            self.process.stdin.close()
            self.process.stdout.close()
            self.log.close()


def module(path):
    spec = importlib.util.spec_from_file_location('candidate_adapter', path)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


def worker(args):
    # This worker's ROOT is the copied source tree. No live imports are used.
    sys.path.insert(0, str(ROOT))
    from experiments.flexibility.firmware import programs, MESSAGE, PERIOD
    from experiments.flexibility.run import trace, decode_uart
    adapter = module(args.adapter)
    output = args.worker.resolve()
    sim = Simulation(args.vvp, args.executable, output)
    result = {'status': 'running', 'cases': [], 'adapter_sha256': sha(args.adapter)}
    active = 'initialization'

    def passed(name, **details):
        result['cases'].append(dict(name=name, **details))

    def fresh():
        sim.reset()
        return adapter.Link(sim.write_ui, sim.read_uo, sim.advance)

    def equal(value, expected, explanation):
        if value != expected:
            raise AssertionError('{}: {!r} != {!r}'.format(explanation, value, expected))

    def bus_bit(value):
        sim.inputs((sim.external & ~3) | value)
        sim.advance(10)
        sim.inputs((sim.external & ~3) | value | 2)
        sim.advance(10)
        sim.inputs((sim.external & ~3) | value)
        fall = sim.cycle
        sim.advance(10)
        return fall

    def byte(value, ack):
        falls = []
        for bit in range(7, -1, -1):
            falls.append(bus_bit((value >> bit) & 1))
        bus_bit(ack)
        return falls

    def start():
        sim.inputs(sim.external | 3); sim.advance(12)
        sim.inputs(sim.external & ~1); sim.advance(12)
        sim.inputs(sim.external & ~2); sim.advance(12)

    try:
        images = programs()
        equal(len(images['trigger']), 64, 'unchanged trigger size')
        equal(len(images['long_uart']), 101, 'long UART size')
        active = 'invalid_arguments_before_io'
        link = fresh()
        before = sim.sequence
        invalid_images = ([], [0] * 129, [True], [-1], [65536], [1, 'bad'])
        for words in invalid_images:
            try:
                link.engine(0).replace(words)
            except ValueError:
                pass
            else:
                raise AssertionError('invalid image accepted: ' + repr(words))
        for engine in (-1, 2, True, '0'):
            try:
                link.engine(engine)
            except ValueError:
                pass
            else:
                raise AssertionError('invalid engine accepted')
        for method, value in ((link.engine(0).set_tx, 256), (link.engine(0).set_tx, True),
                              (link.engine(0).set_pc, 128), (link.engine(0).set_pc, -1),
                              (link.engine(0).set_count, 0), (link.engine(0).set_count, 256)):
            try:
                method(value)
            except ValueError:
                pass
            else:
                raise AssertionError('invalid paused-register value accepted')
        equal(sim.sequence, before, 'invalid arguments caused public-pin I/O')
        passed(active, invalid_images=6, invalid_engines=4, invalid_register_values=6)

        active = 'two_engine_views_share_req_and_isolate_loads'
        zero, one = link.engine(0), link.engine(1)
        zero.replace([0xB00F, 0x1005, 0x3002])
        one.replace([0xB00F, 0x100A, 0x3002])
        zero.start(); one.start(); sim.advance(6)
        equal(sim.call(0)['pins'], 0xA5, 'engine outputs')
        equal(sim.sample['oe'], 255, 'engine output ownership')
        one.stop()
        equal(sim.call(0)['oe'], 15, 'STOP must release only selected engine')
        zero.stop()
        passed(active, shared_request=link.request)

        active = 'selected_snapshot_low_and_high_nibbles'
        link = fresh(); zero = link.engine(0)
        # PAUSE before each external bit, then INBIT and PAUSE again.
        zero.replace([0xD000] + [word for _ in range(8) for word in (0x9000, 0xD000)] + [0])
        zero.start(); sim.advance(4)
        for bit in range(7, -1, -1):
            sim.inputs((sim.external & ~1) | ((0xA5 >> bit) & 1)); sim.advance(4)
            zero.resume(); sim.advance(4)
            if not zero.status()['paused']:
                raise AssertionError('per-bit PAUSE not reached')
        equal(zero.snapshot(), 0xA5, 'actual sampled RX')
        zero.resume(); sim.advance(4)
        if not zero.status()['done']:
            raise AssertionError('HALT not reached after final RESUME')
        passed(active, received=0xA5)

        active = 'paused_tx_pc_count_controls_reach_word70'
        link = fresh(); zero = link.engine(0)
        image = [0xB001, 0xD000, 1] + [0] * 67 + [0x5000, 0x2000, 0x7046, 0xD000, 0]
        zero.replace(image); zero.start(); sim.advance(4)
        if not zero.status()['paused']:
            raise AssertionError('control fixture did not pause')
        zero.set_tx(4); zero.set_pc(70); zero.set_count(3); zero.resume(); sim.advance(20)
        if not zero.status()['paused']:
            raise AssertionError('TX/PC/COUNT fixture did not complete three shifts')
        equal(sim.call(0)['pins'] & 1, 1, 'third bit of TX=4 after COUNT=3')
        equal(sim.sample['oe'] & 1, 1, 'control fixture output ownership')
        zero.resume(); sim.advance(4)
        if not zero.status()['done']:
            raise AssertionError('control fixture HALT failed')
        passed(active, tx=4, pc=70, count=3)

        active = 'full128_words_then_short_replace_invalidates_tail'
        link = fresh(); zero = link.engine(0)
        image = [0x307F] + [0] * 126 + [0xD000]
        equal(zero.replace(image)['words_loaded'], 128, 'full capacity load')
        zero.start(); sim.advance(5)
        if not zero.status()['paused']:
            raise AssertionError('word127 PAUSE not reached')
        zero.replace([0x2000]); zero.start(); sim.advance(6)
        if not zero.status()['fault']:
            raise AssertionError('short replacement left old word1 valid')
        zero.stop()
        if zero.status()['fault']:
            raise AssertionError('selected STOP did not clear fault')
        passed(active)

        active = 'stuck_ack_invalidates_link_without_implicit_reset'
        link = fresh()
        stuck = link.request
        def stuck_read():
            return (sim.read_uo() & ~1) | stuck
        broken = adapter.Link(sim.write_ui, stuck_read, sim.advance, ack_clocks=4)
        try:
            broken.engine(0).stop()
        except adapter.AckTimeout:
            pass
        else:
            raise AssertionError('stuck ACK was accepted')
        equal(broken.valid, False, 'timeout link validity')
        before = sim.sequence
        try:
            broken.engine(1).stop()
        except adapter.HostError:
            pass
        else:
            raise AssertionError('invalid link was reused')
        equal(sim.sequence, before, 'failed link issued additional I/O')
        # Explicit reset and a new shared link recover; the adapter did not reset.
        link = fresh(); link.engine(1).replace([0]); link.engine(1).start(); sim.advance(3)
        if not link.engine(1).status()['done']:
            raise AssertionError('explicit reset recovery failed')
        passed(active, ack_bound_core_clocks=4, implicit_global_resets=0)

        active = 'command_rejection_keeps_link_for_selected_stop'
        link = fresh(); zero = link.engine(0)
        zero.replace([0xD000, 0]); zero.start(); sim.advance(4)
        try:
            zero.start()
        except adapter.CommandRejected:
            pass
        else:
            raise AssertionError('second START while paused accepted')
        if not link.valid or not zero.status()['loader_error']:
            raise AssertionError('selected command error mishandled')
        zero.stop()
        if zero.status()['loader_error']:
            raise AssertionError('STOP did not clear selected loader error')
        passed(active)

        active = 'real_adapter_loads_trigger64_and_uart101_without_peer_stalls'
        windows = None
        for mode in (1, 2):
            link = fresh(); zero, one = link.engine(0), link.engine(1)
            zero.replace(images['trigger']); one.replace(images['long_uart'])
            if mode == 2:
                zero.start()
            one.start()
            sim.call(5, mode)
            began = sim.cycle
            if mode == 2:
                sim.advance(40)
                start(); byte(0x40, 0); byte(0x0E, 0)
                start(); byte(0x41, 0); byte(0xA5, 0)
                falls = byte(0x3C, 1)
                windows = [falls[2] - began, falls[3] - began - 10]
                if sim.call(0)['pins'] & 4 == 0 or sim.sample['oe'] & 4 == 0:
                    raise AssertionError('actual trigger did not emit P2 event')
                # STOP and replacement concern only engine0; engine1 must keep
                # serializing exactly the same diagnostic through all operations.
                zero.replace([0xB008, 0x1008, 0xD000, 0]); zero.start(); sim.advance(4)
                if not zero.status()['paused']:
                    raise AssertionError('peer PAUSE failed')
                zero.resume(); sim.advance(4)
                if not zero.status()['done']:
                    raise AssertionError('peer RESUME/HALT failed')
                zero.replace([0x2000] * 100)
                zero.replace([1]); zero.start(); sim.advance(4)
                if not zero.status()['fault']:
                    raise AssertionError('peer deliberate execution fault not observed')
                zero.stop()
                zero.replace([0xE001, 0x8000]); sim.inputs(sim.external | 1)
                zero.start(); sim.advance(270)
                if not zero.status()['fault']:
                    raise AssertionError('peer watchdog expiry not observed')
                zero.stop()
            remaining = 16000 - (sim.cycle - began)
            if remaining < 0:
                raise AssertionError('peer activity exceeded declared trace window')
            sim.advance(remaining)
            sim.call(5, 0)
            if not one.status()['done']:
                raise AssertionError('UART did not finish')
        sim.close(); sim = None
        alone, peer = trace(output / 'uart_alone.csv'), trace(output / 'uart_peer_activity.csv')
        equal([(p >> 4, e >> 4) for p, e in alone], [(p >> 4, e >> 4) for p, e in peer],
              'UART peer activity changed any cycle/pin/OE')
        decoded, starts = decode_uart(peer, PERIOD)
        equal(decoded, MESSAGE, 'independently decoded UART')
        event = [bool(p & 4 and e & 4) for p, e in peer]
        rises = [i for i in range(1, len(event)) if event[i] and not event[i - 1]]
        equal(len(rises), 1, 'one event in the full peer trace')
        if not windows[0] <= rises[0] < windows[1]:
            raise AssertionError('trigger event outside third-bit-fall/next-rise window')
        passed(active, trigger_words=64, uart_words=101, uart=decoded.decode(),
               compared_cycles=16000, trigger_rise_cycle=rises[0],
               expected_trigger_window=windows, uart_start_cycles=starts)
        result['status'] = 'pass'
    except Exception as error:
        result.update(status='fail', active_case=active, failure=str(error),
                      exception_type=type(error).__name__)
    finally:
        if sim is not None:
            try:
                sim.close()
            except Exception as error:
                result['cleanup_error'] = str(error)
        save(output / 'result.json', result)
    print(json.dumps(result, indent=2))
    return 0 if result['status'] == 'pass' else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--hardware-profile', choices=('flex-v2', 'flex-v3'), default='flex-v2')
    parser.add_argument('--iverilog', default=shutil.which('iverilog'))
    parser.add_argument('--vvp', default=shutil.which('vvp'))
    parser.add_argument('--worker', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--executable', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--adapter', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        return worker(args)
    if args.output is None or not args.iverilog or not args.vvp:
        parser.error('--output and installed --iverilog / --vvp are required')
    output = args.output.resolve()
    if output.exists():
        parser.error('output already exists; select a fresh directory')
    output.mkdir(parents=True)
    report = {'schema': 'flexibility-host-adapter-v1', 'status': 'running',
              'scope': 'Actual candidate Python host adapter controlling public-pin RTL.',
              'limits': ['No real board, SDK, Linux host or manufactured chip executed.',
                         'No SDF/electrical model or elapsed wall-time guarantee.',
                         'One directed peer schedule and two targeted host mutations, not exhaustive verification.',
                         'Host interface is single-owner; caller serializes complete operations.'],
              'runs': []}
    try:
        rtl_sources = ([ROOT / 'src' / name for name in ('flex_core.v', 'flex_loader.v', 'flex_top.v')] if args.hardware_profile == 'flex-v3' else sorted((ROOT / 'experiments/flexibility/rtl').glob('*.v')))
        report['hardware_profile'] = args.hardware_profile
        paths = [ROOT / p for p in SOURCES] + rtl_sources
        originals = {str(p): sha(p) for p in paths}
        report['source_hashes'] = originals
        snapshots = {}
        for path in paths:
            dest = output / 'source' / path.relative_to(ROOT)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(str(path), str(dest))
            if sha(dest) != originals[str(path)] or sha(path) != originals[str(path)]:
                raise AssertionError('source changed during copy')
            snapshots[str(path)] = str(dest)
        report['source_snapshots'] = snapshots
        tools = {}
        for name in (args.iverilog, args.vvp, sys.executable):
            path = Path(name).resolve(); tools[str(path)] = sha(path)
            actual = path.parent.parent / 'libexec' / path.name
            if actual.is_file(): tools[str(actual)] = sha(actual)
        report['tool_hashes'] = tools
        compiled = [snapshots[str(ROOT / 'experiments/flexibility/host_tb.v')]]
        compiled += [snapshots[str(p)] for p in rtl_sources]
        command = [args.iverilog, '-g2012', '-s', 'flex_host_tb', '-o', str(output / 'host.vvp')] + compiled
        report['compile_command'] = command
        process = subprocess.run(command, capture_output=True, text=True)
        (output / 'compile.log').write_text(process.stdout + process.stderr)
        if process.returncode:
            raise RuntimeError('native Icarus compile failed')
        report['executable_sha256'] = sha(output / 'host.vvp')
        for name, binary in (('iverilog', args.iverilog), ('vvp', args.vvp)):
            version = subprocess.run([binary, '-V'], capture_output=True, text=True)
            (output / (name + '-version.log')).write_text(version.stdout + version.stderr)
        original_adapter = Path(snapshots[str(ROOT / 'experiments/flexibility/host.py')])
        mutations = [
            ('unchanged', None, None, None),
            ('lost_engine_selection', '(engine << 3)', '(0 << 3)', 'two_engine_views_share_req_and_isolate_loads'),
            ('swapped_snapshot_nibbles', 'return low | (high << 4)', 'return high | (low << 4)', 'selected_snapshot_low_and_high_nibbles')]
        retained_hashes = {}
        for name, old, new, expected_failure in mutations:
            case = output / name; case.mkdir()
            adapter_path = case / 'host.py'
            text = original_adapter.read_text()
            if old is not None:
                if text.count(old) != 1:
                    raise AssertionError('mutation anchor is not unique')
                text = text.replace(old, new)
            adapter_path.write_text(text)
            retained_hashes[str(adapter_path)] = sha(adapter_path)
            command = [sys.executable, '-I', '-B', snapshots[str(ROOT / 'experiments/flexibility/check_host.py')],
                       '--worker', str(case), '--vvp', args.vvp, '--executable', str(output / 'host.vvp'),
                       '--adapter', str(adapter_path)]
            run = subprocess.run(command, capture_output=True, text=True, timeout=120)
            (case / 'worker.log').write_text(run.stdout + run.stderr)
            result = json.loads((case / 'result.json').read_text())
            record = dict(name=name, command=command, returncode=run.returncode,
                          adapter_sha256=sha(adapter_path), result_sha256=sha(case / 'result.json'))
            report['runs'].append(record)
            if expected_failure:
                record['expected_failed_case'] = expected_failure
                if run.returncode != 1 or result.get('status') != 'fail' or result.get('active_case') != expected_failure:
                    raise AssertionError('host mutation not rejected at intended observation: ' + name)
                record['rejected'] = True
            else:
                if run.returncode or result['status'] != 'pass':
                    raise AssertionError('unchanged adapter failed: ' + result.get('failure', 'unknown'))
                report['positive_cases'] = result['cases']
        for path, expected in originals.items():
            if sha(path) != expected or sha(snapshots[path]) != expected:
                raise AssertionError('source changed during tests: ' + path)
        for path, expected in dict(tools, **retained_hashes).items():
            if sha(path) != expected:
                raise AssertionError('tool or adapter changed: ' + path)
        if sha(output / 'host.vvp') != report['executable_sha256']:
            raise AssertionError('compiled simulator changed')
        report.update(status='pass', inputs_unchanged=True, executed_from_snapshots=True)
        code = 0
    except Exception as error:
        report.update(status='fail', failure=str(error)); code = 1
    save(output / 'report.json', report)
    print('{} {}'.format(report['status'].upper(), output / 'report.json'))
    return code


if __name__ == '__main__':
    sys.exit(main())
