#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check candidate pin-routing host helpers against public RTL pins.

Uses the unchanged native Icarus stdio bridge. Inputs are snapshotted and the
worker imports only copied files. No board, wall-time, electrical, physical
implementation or exhaustive-coverage claim is made. Existing outputs survive.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
SOURCES = [
    'experiments/pin_routing/plan.md',
    'experiments/pin_routing/host.py',
    'experiments/pin_routing/host_check.py',
    'experiments/pin_routing/rtl/flex_loader.v',
    'experiments/pin_routing/rtl/flex_top.v',
    'src/flex_core.v',
    'experiments/flexibility/host.py',
    'experiments/flexibility/check_host.py',
    'experiments/flexibility/host_tb.v',
]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2) + '\n')


def worker(args):
    sys.path.insert(0, str(ROOT))
    from experiments.flexibility.check_host import Simulation
    from experiments.pin_routing.host import Link, Engine, CommandRejected
    output = args.worker.resolve()
    sim = Simulation(args.vvp, args.executable, output)
    result = {'status': 'running', 'cases': []}
    active = 'initialization'

    def equal(actual, expected, why):
        if actual != expected:
            raise AssertionError('{}: {!r} != {!r}'.format(why, actual, expected))

    def passed(**details):
        result['cases'].append(dict(name=active, **details))

    def fresh():
        sim.reset()
        return Link(sim.write_ui, sim.read_uo, sim.advance)

    def refused(action, exception=CommandRejected):
        try:
            action()
        except exception:
            return
        raise AssertionError('expected ' + exception.__name__)

    try:
        active = 'invalid_configuration_arguments_cause_no_io'
        link = fresh(); zero = link.engine(0)
        invalid = [
            (None, 0), ([], 0), ([0, 1, 2], 0), ([0, 1, 2, 3, 4], 0),
            ([False, 1, 2, 3], 0), ([0, 1, 2, 8], 0),
            ([0, 1, 2, -1], 0), ([0, 1, 2, 3.0], 0), ('0123', 0),
            ([0, 1, 2, 3], True), ([0, 1, 2, 3], -1),
            ([0, 1, 2, 3], 16), ([0, 1, 2, 3], 1.0),
            ([0, 0, 2, 3], 3), ([0, 1, 0, 3], 5),
        ]
        before = sim.sequence
        for mapping, mask in invalid:
            refused(lambda: zero.configure_pins(mapping, mask), ValueError)
        equal(sim.sequence, before, 'invalid request performed I/O')
        if not isinstance(zero, Engine):
            raise AssertionError('Link returned base engine without routing helpers')
        passed(invalid_requests=len(invalid), io_operations=0)

        active = 'default_route_readback_and_complete_commit'
        zero, one = link.engine(0), link.engine(1)
        equal(zero.read_routes()['nibbles'], (8, 9, 10, 11), 'engine0 default')
        equal(one.read_routes()['nibbles'], (12, 13, 14, 15), 'engine1 default')
        # Relinquish the peer bank before reserving P7/P5 on engine0.
        equal(one.configure_pins([4, 5, 6, 7], 0)['writable_mask'], 0, 'peer release')
        configured = zero.configure_pins([7, 2, 5, 0], 5)
        equal(configured, {'mapping': (7, 2, 5, 0), 'writable_mask': 5,
                           'nibbles': (15, 2, 13, 0)}, 'complete routed descriptor')
        equal(one.read_routes()['mapping'], (4, 5, 6, 7), 'peer readback')
        # Read-only aliases may name a peer-owned wire; only owners conflict.
        equal(one.configure_pins([7, 7, 5, 0], 0)['mapping'],
              (7, 7, 5, 0), 'shared input mapping')
        passed(engine0=configured, engine1=one.read_routes())

        active = 'running_and_paused_configuration_refused_without_stopping'
        for name, image in [('running', [0x3000]), ('paused', [0xD000, 0])]:
            link = fresh(); zero = link.engine(0)
            zero.replace(image); zero.start(); sim.advance(4)
            before_commands, before_frames = link.commands, link.frames
            refused(lambda: zero.configure_pins([3, 2, 1, 0], 15))
            equal(link.commands, before_commands, name + ' issued a control command')
            equal(link.frames, before_frames + 1, name + ' must read only status')
            state = zero.status()
            equal(state['running'], True, name + ' was stopped')
            equal(state['paused'], name == 'paused', name + ' pause changed')
            equal(state['loader_error'], False, name + ' acquired error')
            equal(zero.read_routes()['mapping'], (0, 1, 2, 3), name + ' route changed')
        passed(states=['running', 'paused'], configuration_commands=0)

        active = 'atomic_cross_engine_conflict_and_explicit_stop_recovery'
        link = fresh(); zero, one = link.engine(0), link.engine(1)
        before_zero, before_one = zero.read_routes(), one.read_routes()
        refused(lambda: zero.configure_pins([4, 1, 2, 3], 15))
        equal(zero.read_routes(), before_zero, 'rejection changed selected active routes')
        equal(one.read_routes(), before_one, 'rejection changed peer routes')
        if not link.valid or not zero.status()['loader_error']:
            raise AssertionError('conflict did not preserve shared link and set selected error')
        commands = link.commands
        refused(lambda: zero.configure_pins([3, 2, 1, 0], 15))
        equal(link.commands, commands, 'error recovery was implicit')
        zero.stop()
        equal(zero.status()['loader_error'], False, 'STOP failed to clear error')
        equal(zero.read_routes(), before_zero, 'STOP changed active routes')
        recovered = zero.configure_pins([3, 2, 1, 0], 15)
        equal(recovered['mapping'], (3, 2, 1, 0), 'post-STOP configuration failed')
        equal(one.read_routes(), before_one, 'recovery changed peer routes')
        passed(recovery='explicit selected STOP', link_valid=link.valid)

        active = 'input_only_aliases_cannot_drive_and_replace_preserves_routes'
        link = fresh(); zero = link.engine(0)
        configured = zero.configure_pins([7, 7, 7, 7], 0)
        zero.replace([0xB00F, 0x1000, 0x3002]); zero.start(); sim.advance(5)
        equal(sim.call(0)['oe'], 0, 'input-only alias emitted physical output enable')
        equal(zero.status()['fault'], False, 'ownership masking unexpectedly faulted')
        equal(zero.read_routes(), configured, 'replace/START changed routing')
        zero.stop()
        equal(zero.read_routes(), configured, 'STOP changed routing')
        passed(physical_output_enables=0, firmware_direction=15)

        active = 'readback_mismatch_is_reported'
        link = fresh(); zero = link.engine(0)
        real_read_routes = zero.read_routes
        zero.read_routes = lambda: {'nibbles': (0, 0, 0, 0)}
        from experiments.pin_routing.host import HostError
        refused(lambda: zero.configure_pins([3, 2, 1, 0], 15), HostError)
        equal(real_read_routes()['mapping'], (3, 2, 1, 0), 'configuration did not commit')
        zero.read_routes = real_read_routes
        passed(injected_fault='host readback discrepancy', rejected=True)

        active = 'shared_link_configuration_does_not_stall_or_reset_peer'
        for mode in (1, 2):
            link = fresh(); zero, one = link.engine(0), link.engine(1)
            one.replace([0xB001, 0x1000, 0x1001, 0x3001]); one.start()
            sim.call(5, mode); began = sim.cycle
            if mode == 2:
                zero.configure_pins([3, 2, 1, 0], 15)
                refused(lambda: zero.configure_pins([4, 2, 1, 0], 15))
                zero.stop()
                zero.replace([0xD000, 0]); zero.start(); sim.advance(3)
                refused(lambda: zero.configure_pins([3, 2, 1, 0], 15))
                zero.stop()
                zero.configure_pins([4, 4, 4, 4], 0)
            remaining = 2048 - (sim.cycle - began)
            if remaining < 0:
                raise AssertionError('configuration exceeded declared peer comparison window')
            sim.advance(remaining); sim.call(5, 0)
            equal(one.status()['running'], True, 'peer stopped')
            equal(one.status()['fault'], False, 'peer faulted')
        sim.close(); sim = None
        captures = []
        for filename in ('uart_alone.csv', 'uart_peer_activity.csv'):
            with (output / filename).open() as stream:
                rows = list(csv.DictReader(stream))
            equal([int(row['cycle']) for row in rows], list(range(2048)), 'continuous capture')
            captures.append([(int(row['pins'], 16) >> 4, int(row['oe'], 16) >> 4)
                             for row in rows])
        equal(captures[0], captures[1], 'configuration changed peer cycle/pin/OE')
        if len(set(captures[0])) < 2:
            raise AssertionError('peer comparison did not observe live output changes')
        passed(compared_cycles=2048, implicit_global_resets=0,
               accepted_and_rejected_routes=True, peer_running=True)
        result['status'] = 'pass'
    except Exception as error:
        result.update(status='fail', active_case=active, failure=str(error),
                      exception_type=type(error).__name__)
    finally:
        if sim is not None:
            sim.close()
        save(output / 'result.json', result)
    print(json.dumps(result, indent=2))
    return 0 if result['status'] == 'pass' else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--iverilog', default=shutil.which('iverilog'))
    parser.add_argument('--vvp', default=shutil.which('vvp'))
    parser.add_argument('--worker', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--executable', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        return worker(args)
    if args.output is None or not args.iverilog or not args.vvp:
        parser.error('--output and installed --iverilog / --vvp are required')
    output = args.output.resolve()
    if output.exists():
        parser.error('output exists; choose a fresh path')
    output.mkdir(parents=True)
    report = {'schema': 'pin-routing-host-check-v1', 'status': 'running',
              'scope': 'Python routing helpers control public pins of candidate RTL.',
              'limits': ['Directed digital simulation; no board, electrical or timing claim.',
                         'Peer isolation observes one 2048-cycle schedule.',
                         'No production RTL or accepted release evidence replaced.']}
    try:
        originals = {name: sha(ROOT / name) for name in SOURCES}
        report['source_hashes'] = originals
        snapshot = output / 'source'
        for name, expected in originals.items():
            destination = snapshot / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, destination)
            if sha(destination) != expected or sha(ROOT / name) != expected:
                raise AssertionError('source changed during copy: ' + name)
        report['tool_hashes'] = {}
        for binary in (args.iverilog, args.vvp, sys.executable):
            binary = Path(binary).resolve()
            report['tool_hashes'][str(binary)] = sha(binary)
            native = binary.parent.parent / 'libexec' / binary.name
            if native.is_file():
                report['tool_hashes'][str(native)] = sha(native)
        for name, binary in [('iverilog', args.iverilog), ('vvp', args.vvp)]:
            version = subprocess.run([binary, '-V'], capture_output=True, text=True)
            (output / (name + '-version.log')).write_text(version.stdout + version.stderr)
        rtl = ['experiments/flexibility/host_tb.v', 'src/flex_core.v',
               'experiments/pin_routing/rtl/flex_loader.v',
               'experiments/pin_routing/rtl/flex_top.v']
        command = [args.iverilog, '-g2012', '-s', 'flex_host_tb', '-o', str(output / 'host.vvp')]
        command += [str(snapshot / name) for name in rtl]
        report['compile_command'] = command
        compiled = subprocess.run(command, capture_output=True, text=True)
        (output / 'compile.log').write_text(compiled.stdout + compiled.stderr)
        if compiled.returncode:
            raise RuntimeError('Icarus compile failed')
        executable_hash = sha(output / 'host.vvp')
        case = output / 'public-pins'; case.mkdir()
        command = [sys.executable, '-I', '-B', str(snapshot / 'experiments/pin_routing/host_check.py'),
                   '--worker', str(case), '--executable', str(output / 'host.vvp'), '--vvp', args.vvp]
        report['worker_command'] = command
        run = subprocess.run(command, capture_output=True, text=True, timeout=120)
        (case / 'worker.log').write_text(run.stdout + run.stderr)
        result = json.loads((case / 'result.json').read_text())
        report['worker_returncode'] = run.returncode
        report['result_sha256'] = sha(case / 'result.json')
        report['cases'] = result['cases']
        if run.returncode or result['status'] != 'pass':
            raise AssertionError('public-pin worker failed: ' + result.get('failure', 'unknown'))
        for name, expected in originals.items():
            if sha(ROOT / name) != expected or sha(snapshot / name) != expected:
                raise AssertionError('source changed during run: ' + name)
        for name, expected in report['tool_hashes'].items():
            if sha(name) != expected:
                raise AssertionError('tool changed during run: ' + name)
        if sha(output / 'host.vvp') != executable_hash:
            raise AssertionError('compiled simulator changed during run')
        report.update(status='pass', executable_sha256=executable_hash,
                      executed_from_snapshots=True, inputs_unchanged=True)
        code = 0
    except Exception as error:
        report.update(status='fail', failure=str(error)); code = 1
    save(output / 'report.json', report)
    print('{} {}'.format(report['status'].upper(), output / 'report.json'))
    return code


if __name__ == '__main__':
    sys.exit(main())
