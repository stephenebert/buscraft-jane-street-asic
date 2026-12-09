#!/usr/bin/env python3
"""Exact-rational instruction-model probe for the frozen FT232R UART task.

Only instruction semantics are shared. Waveforms, cases, rounding audits and
verdicts are implemented here independently of the public-pin RTL fixture.
"""
import argparse
from collections import Counter
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.program_timing import ProgramMachine


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def round_ps(value):
    """Nearest integer picosecond, with an exact half rounded upward."""
    return (2 * value.numerator + value.denominator) // (2 * value.denominator)


def fraction_pair(value):
    return [value.numerator, value.denominator]


def capture(value, period):
    return -(-value.numerator // (value.denominator * period))


def case_matrix(contract, smoke=False):
    phases, offsets = contract['phase_sixteenths'], contract['launch_offsets_clocks']
    valid = contract['control_bytes'] if smoke else contract['valid_bytes']
    for image in contract['primary_images']:
        for command in valid:
            for rate in contract['rates']:
                for phase in phases:
                    for offset in offsets:
                        yield image, 'valid', command, rate, phase, offset
    for image in contract['bad_stop_images']:
        for command in contract['control_bytes']:
            for rate in contract['rates']:
                for phase in phases:
                    for offset in offsets:
                        yield image, 'bad_stop', command, rate, phase, offset
    for image in contract['short_start_images']:
        for phase in phases:
            for offset in offsets:
                yield image, 'short_start', 0, 'nominal', phase, offset
    positive = contract['mutation_positive']
    for command in contract['control_bytes']:
        for offset in offsets:
            yield positive['image'], 'valid', command, positive['rate'], positive['phase_sixteenths'], offset


def build_events(contract, kind, command, rate, phase, offset):
    period = contract['core_period_ps']
    start = Fraction((16 * offset + phase) * period, 16)
    if kind == 'short_start':
        exact = [(start, 14), (start + contract['short_start_low_clocks'] * period, 15)]
    else:
        bit = Fraction(*contract['rates'][rate]['bit_period_ps'])
        symbols = [0] + [(command >> i) & 1 for i in range(8)]
        symbols += [int(kind == 'valid'), 1]
        exact = [(start + i * bit, 14 | value) for i, value in enumerate(symbols)]
    events, transitions, audits = [], [], []
    previous = 15
    for index, (tick, raw) in enumerate(exact):
        rounded = round_ps(tick)
        exact_capture = capture(tick, period)
        rounded_capture = capture(Fraction(rounded), period)
        coincident = tick.denominator == 1 and tick.numerator % period == 0
        if exact_capture != rounded_capture or coincident != (rounded % period == 0):
            raise ValueError(f'Rounding changes event/core ordering: event {index}, {tick}, {rounded}')
        events.append([rounded, raw])
        audits.append(dict(exact_ps=fraction_pair(tick), capture_cycle=exact_capture,
                           rounded_capture_cycle=rounded_capture, coincident=coincident))
        if raw != previous:
            transitions.append([rounded, raw])
        previous = raw
    exact_end = exact[-1][0] + contract['end_guard_clocks'] * period
    end = round_ps(exact[-1][0]) + contract['end_guard_clocks'] * period
    if exact_end // period != end // period:
        raise ValueError('Rounding changes the last observed core edge')
    return exact, dict(events=events, transitions=transitions, event_audits=audits,
                      exact_end_ps=fraction_pair(exact_end), end_ps=end,
                      last_core_cycle=end // period, rounding_ok=True)


def simulate(words, exact_events, end_ps, period):
    core = ProgramMachine(words, initial_inputs=15)
    raw, index, ownership = 15, 0, True
    for tick in range(0, end_ps + 1, period):
        while index < len(exact_events) and exact_events[index][0] <= tick:
            raw = exact_events[index][1]
            index += 1
        resolved = raw & ~(core.direction & ~core.output)
        ownership &= core.direction == 0
        core.step(resolved)
        ownership &= core.direction == 0
    # Without host actions, stopped-and-not-faulted means a retired legal HALT.
    return dict(readback=core.rx if core.paused or not core.running else None,
                paused=bool(core.paused), fault=bool(core.fault),
                done=not core.running and not core.fault, running=bool(core.running),
                released=core.direction == 0, ownership=bool(ownership))


def violations(result, kind, command):
    failed = []
    if kind == 'valid':
        if result['readback'] != command:
            failed.append('data')
        if not (result['paused'] and result['running'] and not result['fault'] and not result['done']):
            failed.append('completion')
    elif not (result['fault'] and not result['paused'] and not result['running'] and not result['done']):
        failed.append('framing')
    if not result['released'] or not result['ownership']:
        failed.append('ownership')
    return failed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--contract', type=Path, default=ROOT/'experiments/uart_ft232r_contract.json')
    parser.add_argument('--programs', type=Path, default=ROOT/'experiments/uart_ft232r_programs.json')
    parser.add_argument('--smoke', action='store_true', help='Use the frozen eight control bytes for primary valid cases')
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    paths = [Path(__file__).resolve(), args.contract.resolve(), args.programs.resolve(),
             ROOT/'tools/program_timing.py', ROOT/'tools/spi_timing_contract.py',
             ROOT/'docs/uart-ft232r-plan.md', ROOT/'src/project.v', ROOT/'src/programmable_output.v']
    sources = {str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p): p for p in paths}
    report = dict(schema='uart-ft232r-model-v1', status='running', stage='instruction_model',
                  smoke=args.smoke, groups={}, cases=0, observations_file='observations.jsonl',
                  scope='Exact-rational constant-baud digital model; no RTL, jitter or silicon claim.')
    began = time.monotonic()
    observations = output/'observations.jsonl'
    try:
        report['source_hashes'] = {name: digest(path) for name, path in sources.items()}
        contract = json.loads(args.contract.read_text())
        images = json.loads(args.programs.read_text())
        if contract['schema'] != 'uart-ft232r-v1' or contract['protocol_pin'] != 0:
            raise ValueError('Unsupported frozen contract')
        period = contract['core_period_ps']
        identities = set()
        with observations.open('w') as stream:
            for identity in case_matrix(contract, args.smoke):
                if identity in identities:
                    raise ValueError('Duplicate case identity: '+repr(identity))
                identities.add(identity)
                image, kind, command, rate, phase, offset = identity
                exact_events, evidence = build_events(contract, kind, command, rate, phase, offset)
                result = simulate(images[image], exact_events, evidence['end_ps'], period)
                failed = violations(result, kind, command)
                row = dict(image=image, kind=kind, command=command, rate=rate, phase=phase,
                           offset=offset, result=result, violations=failed, **evidence)
                stream.write(json.dumps(row, separators=(',', ':'))+'\n')
                group = report['groups'].setdefault(image, {}).setdefault(kind, dict(
                    cases=0, passed=0, failures_by_requirement=Counter(), first_failure=None))
                group['cases'] += 1
                group['passed'] += not failed
                group['failures_by_requirement'].update(failed)
                if failed and group['first_failure'] is None:
                    group['first_failure'] = {key: row[key] for key in ('command', 'rate', 'phase', 'offset', 'result', 'violations')}
                report['cases'] += 1
        expected = contract['expected_rtl_cases']
        if args.smoke:
            expected -= (len(contract['valid_bytes'])-len(contract['control_bytes'])) * len(contract['rates']) * len(contract['phase_sixteenths']) * len(contract['launch_offsets_clocks']) * len(contract['primary_images'])
        if report['cases'] != expected:
            raise ValueError(f'Incomplete matrix: {report["cases"]} != {expected}')
        report['repair_passes_all'] = all(group['passed'] == group['cases'] for group in report['groups']['aligned7_repair'].values())
        mutant = report['groups']['mutated_stop_check']
        report['mutant_accepts_bad_stop'] = mutant['bad_stop']['failures_by_requirement'].get('framing', 0) == mutant['bad_stop']['cases']
        report['mutant_valid_controls_pass'] = mutant['valid']['passed'] == mutant['valid']['cases']
        report['all_event_rounding_audits_pass'] = True
        report['status'] = 'complete'
    except Exception as error:
        report.update(status='error', error=str(error), error_type=type(error).__name__)
    finally:
        report['source_hashes_after_run'] = {name: digest(path) if path.exists() else None for name, path in sources.items()}
        report['inputs_unchanged'] = report.get('source_hashes') == report['source_hashes_after_run']
        if not report['inputs_unchanged']:
            report.update(status='error', error='A source input changed or could not be read')
        report['elapsed_seconds'] = time.monotonic()-began
        if observations.exists():
            report['observations_sha256'] = digest(observations)
        (output/'report.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps({key: report.get(key) for key in ('status', 'cases', 'repair_passes_all', 'mutant_accepts_bad_stop', 'mutant_valid_controls_pass', 'error')}), flush=True)
    return 0 if report['status'] == 'complete' else 1


if __name__ == '__main__':
    sys.exit(main())
