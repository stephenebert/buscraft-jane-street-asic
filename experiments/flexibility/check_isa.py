#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Execute candidate assembler output through the real host adapter/public RTL.

Uses copied sources, native Icarus, and the existing public-pin bridge. Retains
one intentionally faulty JPIN helper as a test-sensitivity control. No board,
SDK, physical timing, or automatic production-generator migration is claimed.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ['experiments/flexibility/isa.py', 'experiments/flexibility/check_isa.py',
           'experiments/flexibility/host.py', 'experiments/flexibility/host_tb.v',
           'experiments/flexibility/check_host.py', 'experiments/flexibility/plan.md',
           'tools/hardware_profile.py', 'tools/protocol_program.py']


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2) + '\n')


def worker(args):
    sys.path.insert(0, str(ROOT))
    from experiments.flexibility.check_host import Simulation, module
    from experiments.flexibility.host import Link
    from tools import protocol_program as legacy
    isa = module(args.isa)
    output = args.worker.resolve()
    sim = Simulation(args.vvp, args.executable, output)
    result = {'status': 'running', 'cases': [], 'isa_sha256': sha(args.isa)}
    active = 'initialization'

    def reject(function):
        try:
            function()
        except ValueError:
            return
        raise AssertionError('invalid assembler argument accepted')

    def pad(program, address):
        if len(program.words) > address:
            raise AssertionError('test program already exceeds target address')
        program.emit(*([isa.wait(0)] * (address - len(program.words))))

    def run_program(name, program, external=255, clocks=18, *, allow_terminal_pause=False):
        compiled = program.finish(allow_terminal_pause=allow_terminal_pause)
        (output / (name + '.hex')).write_text(''.join('%04x\n' % w for w in compiled.words))
        save(output / (name + '-labels.json'), compiled.labels)
        sim.reset(); sim.inputs(external)
        engine = Link(sim.write_ui, sim.read_uo, sim.advance).engine(0)
        engine.replace(compiled.words); engine.start(); sim.advance(clocks)
        return engine, compiled

    def paused(engine, pins, directions):
        state = engine.status()
        if not state['paused'] or state['fault'] or state['loader_error']:
            raise AssertionError('expected clean PAUSE, observed ' + repr(state))
        sample = sim.call(0)
        if (sample['pins'] & 15, sample['oe'] & 15) != (pins, directions):
            result['failure_observation'] = dict(pins=sample['pins'] & 15, oe=sample['oe'] & 15,
                                                 expected_pins=pins, expected_oe=directions)
            raise AssertionError('unexpected public pins/OE: ' + repr(sample))
        return state

    try:
        active = 'invalid_assembly_before_io'
        sim.reset(); before = sim.sequence
        reject(lambda: isa.Assembler().finish())
        p = isa.Assembler(); p.emit(*([0] * 129)); reject(p.finish)
        p = isa.Assembler(); p.branch('jmp', 'missing'); reject(p.finish)
        p = isa.Assembler(); p.branch('jmp', 'beyond'); p.emit(*([0] * 127)); p.label('beyond'); reject(p.finish)
        checks = [lambda: isa.jump(128), lambda: isa.loop(128), lambda: isa.jump_pin(1, 0, 128),
                  lambda: isa.jump(True), lambda: isa.loop(-1), lambda: isa.jump_pin(4, 0, 70),
                  lambda: isa.jump_pin(1, 2, 70), lambda: isa.jump_pin(1, 0, True)]
        for check in checks:
            reject(check)
        if sim.sequence != before:
            raise AssertionError('assembler rejection issued pin I/O')
        result['cases'].append(dict(name=active, rejected=4 + len(checks)))

        active = 'legacy_branch_encodings_preserved'
        comparisons = 0
        for address in range(64):
            if isa.jump(address) != legacy.jump(address) or isa.loop(address) != legacy.loop(address):
                raise AssertionError('legacy JMP/LOOP encoding changed')
            comparisons += 2
            for pin in range(4):
                for level in range(2):
                    if isa.jump_pin(pin, level, address) != legacy.jump_pin(pin, level, address):
                        raise AssertionError('legacy JPIN encoding changed')
                    comparisons += 1
        result['cases'].append(dict(name=active, encoding_comparisons=comparisons,
                                   limit='Encoding check only; actual high-target executions follow.'))

        active = 'jmp_and_loop_label70_execute'
        p = isa.Assembler()
        p.emit(isa.out(0), isa.direction(4), isa.load(4), isa.count(3))
        p.branch('jmp', 'three_bits')
        pad(p, 70); p.label('three_bits')
        p.emit(isa.shift(2)); p.branch('loop', 'three_bits'); p.emit(isa.pause(), isa.halt())
        engine, compiled = run_program('jump_loop70', p)
        paused(engine, 4, 4)
        if compiled.words[4] != 0x3046 or compiled.words[71] != 0x7046:
            raise AssertionError('unexpected independently specified target70 words')
        result['cases'].append(dict(name=active, target=70, shifted_value=4, shifts=3,
                                   pins=sim.sample['pins'] & 15, oe=sim.sample['oe'] & 15))

        active = 'jmp_label127_and_boundary_resume'
        p = isa.Assembler(); p.emit(isa.out(10), isa.direction(15)); p.branch('jmp', 'last')
        pad(p, 127); p.label('last'); p.emit(isa.pause())
        # This fixture intentionally resumes beyond the final PAUSE to check
        # the hardware fault. The exception permits only that terminal edge.
        engine, compiled = run_program('jump127', p, allow_terminal_pause=True)
        paused(engine, 10, 15)
        if len(compiled.words) != 128 or compiled.words[2] != 0x307F:
            raise AssertionError('final target encoding/capacity mismatch')
        engine.resume(); sim.advance(4)
        if not engine.status()['fault'] or sim.call(0)['oe'] & 15:
            raise AssertionError('resume beyond final word did not fault/release')
        result['cases'].append(dict(name=active, target=127, words=128,
                                   resume_past127_faulted=True))

        # Other input pins have the opposite level in each taken case. This
        # distinguishes target-bit placement from both the pin and level fields.
        for pin, level, input_level, target in ((3, 0, 0, 70), (2, 1, 1, 90),
                                               (1, 0, 1, 110), (0, 1, 0, 100)):
            active = 'jpin_p%d_level%d_actual%d_target%d' % (pin, level, input_level, target)
            p = isa.Assembler(); p.emit(isa.out(0), isa.direction(0))
            p.branch('jpin', 'selected', pin, level)
            p.emit(isa.in_bit(pin), isa.out(5), isa.direction(15), isa.pause())
            pad(p, target); p.label('selected')
            p.emit(isa.in_bit(pin), isa.out(10), isa.direction(15), isa.pause())
            external = 255 & ~(1 << pin) if input_level == 0 else 240 | (1 << pin)
            # Each observation stops at PAUSE; the next case resets the chip.
            engine, compiled = run_program(active, p, external, allow_terminal_pause=True)
            expected = 10 if input_level == level else 5
            paused(engine, expected, 15)
            if engine.snapshot() != input_level:
                raise AssertionError('public RX readback differs from selected input pin')
            expected_encoding = 0xC200 | (pin << 6) | (level << 8) | (target - 64)
            if compiled.words[2] != expected_encoding:
                raise AssertionError('JPIN fields differ from independently specified word')
            result['cases'].append(dict(name=active, target=target, pin=pin,
                requested_level=level, observed_input=input_level, taken=input_level == level,
                output=expected, received=input_level, instruction=compiled.words[2]))
        result['status'] = 'pass'
    except Exception as error:
        result.update(status='fail', active_case=active, failure=str(error), exception_type=type(error).__name__)
    finally:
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
    parser.add_argument('--isa', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        return worker(args)
    if args.output is None or not args.iverilog or not args.vvp:
        parser.error('--output and installed --iverilog / --vvp required')
    output = args.output.resolve()
    if output.exists():
        parser.error('output exists; choose a fresh directory')
    output.mkdir(parents=True)
    report = {'schema': 'flexibility-assembler-v1', 'status': 'running', 'runs': [],
              'development_note': 'Run isa-01 correctly caught the mutated JPIN through a public pins/OE mismatch, but its aggregator incorrectly expected a PAUSE-status mismatch. Run isa-02 recognized the pin assertion. This final checker additionally requires the exact wrong pins=0/OE=0 versus expected pins=10/OE=15 in that JPIN case. Positive assertions and generated programs were not changed.',
              'limits': ['Directed RTL execution only; no physical or SDF test.',
                         'Selected RTL and historical evidence remain unchanged; current assembler guards are checked.',
                         'Padding places branch labels for boundary testing; it is not an application-capacity demonstration.',
                         'One JPIN mutation is a sensitivity control, not exhaustive coverage.']}
    try:
        rtl_sources = ([ROOT / 'src' / name for name in ('flex_core.v', 'flex_loader.v', 'flex_top.v')] if args.hardware_profile == 'flex-v3' else sorted((ROOT / 'experiments/flexibility/rtl').glob('*.v')))
        report['hardware_profile'] = args.hardware_profile
        sources = [ROOT / p for p in SOURCES] + rtl_sources
        originals = {str(p): sha(p) for p in sources}
        report['source_hashes'] = originals
        snapshots = {}
        for source in sources:
            dest = output / 'source' / source.relative_to(ROOT)
            dest.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(str(source), str(dest))
            if sha(dest) != originals[str(source)] or sha(source) != originals[str(source)]:
                raise AssertionError('source changed during copy')
            snapshots[str(source)] = str(dest)
        report['source_snapshots'] = snapshots
        tools = {}
        for name in (sys.executable, args.iverilog, args.vvp):
            path = Path(name).resolve(); tools[str(path)] = sha(path)
            actual = path.parent.parent / 'libexec' / path.name
            if actual.is_file(): tools[str(actual)] = sha(actual)
        report['tool_hashes'] = tools
        compiled = [snapshots[str(ROOT / 'experiments/flexibility/host_tb.v')]]
        compiled += [snapshots[str(p)] for p in rtl_sources]
        command = [args.iverilog, '-g2012', '-s', 'flex_host_tb', '-o', str(output / 'isa.vvp')] + compiled
        report['compile_command'] = command
        process = subprocess.run(command, capture_output=True, text=True)
        (output / 'compile.log').write_text(process.stdout + process.stderr)
        if process.returncode: raise RuntimeError('native Icarus compilation failed')
        report['executable_sha256'] = sha(output / 'isa.vvp')
        for name, executable in (('iverilog', args.iverilog), ('vvp', args.vvp)):
            version = subprocess.run([executable, '-V'], capture_output=True, text=True)
            (output / (name + '-version.log')).write_text(version.stdout + version.stderr)
        original_isa = Path(snapshots[str(ROOT / 'experiments/flexibility/isa.py')]).read_text()
        retained = {}
        for name, mutated in (('unchanged', False), ('lost_jpin_target_bit6', True)):
            case = output / name; case.mkdir()
            text = original_isa
            if mutated:
                anchor = '((address >> 6) << 9)'
                if text.count(anchor) != 1: raise AssertionError('mutation anchor not unique')
                text = text.replace(anchor, '0')
            candidate = case / 'isa.py'; candidate.write_text(text); retained[str(candidate)] = sha(candidate)
            command = [sys.executable, '-I', '-B', snapshots[str(ROOT / 'experiments/flexibility/check_isa.py')],
                       '--worker', str(case), '--vvp', args.vvp, '--executable', str(output / 'isa.vvp'),
                       '--isa', str(candidate)]
            process = subprocess.run(command, capture_output=True, text=True, timeout=120)
            (case / 'worker.log').write_text(process.stdout + process.stderr)
            result = json.loads((case / 'result.json').read_text())
            record = dict(name=name, command=command, returncode=process.returncode,
                          isa_sha256=sha(candidate), result_sha256=sha(case / 'result.json'))
            report['runs'].append(record)
            if mutated:
                expected = 'jpin_p3_level0_actual0_target70'
                if process.returncode != 1 or result['status'] != 'fail' or result.get('active_case') != expected:
                    raise AssertionError('faulty JPIN helper was not rejected at its public-pin test')
                exact_observation = dict(pins=0, oe=0, expected_pins=10, expected_oe=15)
                if (not result.get('failure', '').startswith('unexpected public pins/OE') or
                        result.get('failure_observation') != exact_observation):
                    raise AssertionError('mutation must fail the exact predicted public pins/OE observation')
                record.update(rejected=True, expected_failed_case=expected,
                              observed_failure=result['failure'],
                              observation=result['failure_observation'])
            else:
                if process.returncode or result['status'] != 'pass':
                    raise AssertionError('unchanged assembler failed: ' + result.get('failure', 'unknown'))
                report['positive_cases'] = result['cases']
            for path in case.glob('*.hex'):
                retained[str(path)] = sha(path)
        for path, expected in originals.items():
            if sha(path) != expected or sha(snapshots[path]) != expected:
                raise AssertionError('source changed during tests: ' + path)
        for path, expected in dict(tools, **retained).items():
            if sha(path) != expected: raise AssertionError('tool, assembler or generated image changed: ' + path)
        if sha(output / 'isa.vvp') != report['executable_sha256']:
            raise AssertionError('compiled simulator changed')
        report.update(status='pass', inputs_unchanged=True, executed_from_snapshots=True, generated_hashes=retained)
        code = 0
    except Exception as error:
        report.update(status='fail', failure=str(error)); code = 1
    save(output / 'report.json', report)
    print('{} {}'.format(report['status'].upper(), output / 'report.json'))
    return code


if __name__ == '__main__':
    sys.exit(main())
