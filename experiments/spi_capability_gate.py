#!/usr/bin/env python3
"""Fixed SPI originality gate, comparing ordinary timing analysis with RTL.

This is an application of established bounded SMT reasoning. The waveform
generator is shared data; the instruction model and public-pin RTL bench are
separate implementations. No production source is modified.
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.program_timing import ProgramMachine
from experiments.firmware_capability_gate import instrument, sha, STATE_BITS, TOOLS, YOSYS

BUILD = ROOT / 'build/spi-capability'
T = 16
PROGRAM = [0x1000, 0xB000, 0xE100, 0x8007, 0x8003, 0xB002,
           0x6007, 0x8002, 0x8006, 0x9000, 0x7007, 0x8002,
           0x8006, 0x9000, 0xA0A5, 0xF005, 0x8002, 0x8006,
           0x8002, 0xF001, 0x6007, 0x8006, 0x8002, 0x7015,
           0xB000, 0x8007, 0xD000, 0x0000]
CONSERVATIVE = PROGRAM[:14] + [0x8002, 0xA0A5, 0xF005] + PROGRAM[17:]
VARIANTS = {'early_compare': PROGRAM, 'conservative': CONSERVATIVE}


def waveform(command, gap, phase, offset):
    """Return sorted (time, external nibble, reply index) with integer units."""
    events = {}
    start = offset * T + phase
    first = start + 12*T
    events[start] = (2 | (command >> 7), -1)
    for bit in range(7):
        value = (command >> (7-bit)) & 1
        rise = first + bit * 24*T
        events[rise] = (6 | value, -1)
        # Keep bit 6 until L-T: A4/A5 must not disclose their last bit early.
        next_value = (command >> (6-bit)) & 1 if bit < 6 else value
        events[rise + 12*T] = (2 | next_value, -1)
    last = first + 7*24*T
    value, dummy = command & 1, 1-(command & 1)
    events[last-T] = (2 | value, -1)
    events[last] = (6 | value, -1)
    events[last+2*T] = (2 | dummy, -1)
    for bit in range(8):
        rise = last + gap*T + bit*24*T
        events[rise] = (6 | dummy, bit)
        events[rise + 12*T] = (2 | dummy, -1)
    release = rise + 20*T
    events[release] = (10, -1)
    return [(tick, raw, sample) for tick, (raw, sample) in sorted(events.items())], release + 32*T


def run_model(words, events, end):
    core = ProgramMachine(words, initial_inputs=10)
    changes = {tick: (raw, sample) for tick, raw, sample in events}
    raw, last_change, previous = 10, 0, (1, False)
    trace, samples = [], []
    ownership = True
    for tick in sorted(set(range(0, end+1, T)) | changes.keys()):
        sample = -1
        if tick in changes:
            raw, sample = changes[tick]
        if tick % T == 0:
            resolved = raw & (core.output | ~core.direction)
            core.step(resolved)
        enabled = bool(core.direction & 2)
        value = (core.output >> 1) & 1 if enabled else 1
        current = value, enabled
        if current != previous:
            trace.append(dict(time_units=tick, value=value, enabled=int(enabled)))
            last_change = tick
        previous = current
        ownership &= not bool(core.direction & ~2) and not (enabled and bool(raw & 8))
        if sample >= 0:
            assert sample == len(samples)
            samples.append(dict(time=tick, value=value, enabled=int(enabled), setup=tick-last_change))
    assert len(samples) == 8
    holds, censored = [], []
    for sample in samples:
        following = next((row['time_units'] for row in trace if row['time_units'] > sample['time']), None)
        holds.append((end if following is None else following) - sample['time'])
        censored.append(int(following is None))
    response = 0
    for sample in samples:
        response = response*2 + sample['value']
    return dict(response=response, rx=core.rx if core.paused or not core.running else -1,
                fault=int(core.fault), paused=int(core.paused),
                released=int(core.direction == 0), ownership=int(ownership),
                setup=[s['setup'] for s in samples], hold=holds,
                sample=[s['time'] for s in samples], enabled=[s['enabled'] for s in samples],
                hold_lower_bound=censored, transitions=trace)


def requirements(result, command):
    return dict(response=result['response'] == (128 if command == 165 else 0),
                capture=result['rx'] == command,
                completion=bool(result['paused']) and not result['fault'],
                ownership=bool(result['ownership']) and bool(result['released']),
                driven=all(result['enabled']), setup=min(result['setup']) >= T,
                hold=min(result['hold']) >= T)


def model_cases():
    cases, groups = [], {}
    with (BUILD / 'cases.dat').open('w') as stream:
        for variant_id, (name, words) in enumerate(VARIANTS.items()):
            for gap in (3, 7, 12):
                counts, passes, minimum_setup, minimum_hold = Counter(), 0, 10**9, 10**9
                examples = []
                for command in range(256):
                    for phase in (0, 1, 8, 15):
                        for offset in (32, 47):
                            events, end = waveform(command, gap, phase, offset)
                            result = run_model(words, events, end)
                            verdict = requirements(result, command)
                            case = dict(id=len(cases), variant=variant_id, name=name, gap=gap,
                                        command=command, phase=phase, cs_offset=offset,
                                        expected=128 if command == 165 else 0, result=result)
                            cases.append(case)
                            stream.write(f'{case["id"]} {variant_id} {command} {case["expected"]} {len(words)} {len(events)} {end}\n')
                            stream.writelines(f'{word:04x}\n' for word in words)
                            stream.writelines(f'{tick} {raw} {sample}\n' for tick, raw, sample in events)
                            failed = [k for k, passed in verdict.items() if not passed]
                            counts.update(failed)
                            passes += not failed
                            minimum_setup = min(minimum_setup, min(result['setup']))
                            minimum_hold = min(minimum_hold, min(result['hold']))
                            if failed and (len(examples) < 2 or command == 165):
                                examples.append({k: v for k, v in case.items() if k != 'result'} |
                                                dict(failed=failed, observations=result))
                groups[f'{name}/G{gap}'] = dict(cases=2048, passed=passes,
                    failed_by_requirement=dict(counts), minimum_setup_units=minimum_setup,
                    minimum_hold_units=minimum_hold, counterexamples=examples)
                print(f'MODEL {name} G{gap}: {passes}/2048 pass; {dict(counts)}', flush=True)
    assert len(cases) == 12288
    return cases, groups


def formal_harness(deadline):
    lines = ['module capability(input wire clk);',
             '(* anyconst *) reg [1023:0] image;',
             f'(* anyconst *) reg [{STATE_BITS-1}:0] seed;',
             '(* anyseq *) reg [1:0] common_sclk_cs;',
             'reg [3:0] step = 0;', 'always @(posedge clk) step <= step + 1;']
    for value in (0, 1):
        lines += [f'wire [3:0] p{value}, d{value};',
            f"wire [3:0] external{value} = {{common_sclk_cs[1], common_sclk_cs[0], 1'b1, 1'b{value}}};",
            f'wire [3:0] raw{value} = external{value} & (p{value} | ~d{value});',
            f'programmable_output c{value} (', '.formal_image(image), .formal_state(seed),',
            ".clk(clk), .rst_n(1'b1), .enable(1'b1),",
            ".program_write(1'b0), .program_address(6'd0), .program_data(16'd0),",
            ".clear_program(1'b0), .start(1'b0), .stop(1'b0),",
            ".resume_execution(1'b0), .write_tx(1'b0), .write_pc(1'b0),",
            ".write_count(1'b0), .host_data(8'd0),",
            f'.pin_inputs(raw{value}), .pins(p{value}), .directions(d{value}),',
            '.received(), .running(), .paused(), .done(), .fault());']
    lines += ["wire all_correct = d0[1] && !p0[1] && d1[1] && p1[1];",
              f'always @* if (step <= {deadline}) assert(!all_correct);', 'endmodule']
    return '\n'.join(lines)+'\n'


def formal_case(deadline, expected):
    folder = BUILD / f'formal-e{deadline-1}'
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'witness.vcd').unlink(missing_ok=True)
    (folder / 'instrumented.v').write_text(instrument((ROOT / 'src/programmable_output.v').read_text()))
    (folder / 'harness.v').write_text(formal_harness(deadline))
    model = folder / 'model.smt2'
    script = folder / 'check.ys'
    script.write_text(f'read_verilog -formal {folder / "instrumented.v"} {folder / "harness.v"}\n'
                      'hierarchy -top capability\nproc\nflatten\nmemory_collect\n'
                      'formalff -clk2ff -ff2anyinit\nopt_clean\n'
                      'formalff -anyinit2ff\nchformal -lower\n'
                      f'write_smt2 -wires {model}\n')
    start = time.monotonic()
    proc = subprocess.run([str(YOSYS), '-Q', '-T', '-s', str(script)],
                          capture_output=True, text=True, timeout=60)
    (folder / 'yosys.log').write_text(proc.stdout+proc.stderr)
    assert proc.returncode == 0, folder
    depth = str(deadline+1) if expected == 'unsat' else f'{deadline}:{deadline+1}'
    command = [str(TOOLS / 'yosys-smtbmc'), '-s', 'yices', '-t', depth,
               '--presat', '--timeout', '90', '--noprogress', '--dump-vcd',
               str(folder / 'witness.vcd'), str(model)]
    proc = subprocess.run(command, capture_output=True, text=True, timeout=240,
                          env=dict(os.environ, PATH=str(TOOLS)+os.pathsep+os.environ.get('PATH', '')))
    (folder / 'solver.log').write_text(proc.stdout+proc.stderr)
    assert 'Assumptions are unsatisfiable' not in proc.stdout
    actual = ('unsat' if proc.returncode == 0 and 'Status: PASSED' in proc.stdout else
              'sat' if proc.returncode == 1 and 'Status: FAILED' in proc.stdout else 'inconclusive')
    assert actual == expected, f'{folder}: {actual}, expected {expected}'
    print(f'FORMAL through e{deadline-1}: {actual}', flush=True)
    return dict(last_capture_relative_edge=deadline-1, verdict=actual,
                elapsed_seconds=time.monotonic()-start, command=command,
                artifacts={str(p.relative_to(ROOT)): sha(p) for p in sorted(folder.iterdir())})


def replay(cases):
    folder = BUILD / 'public-replay'
    folder.mkdir(exist_ok=True)
    for name in ('rtl-metrics.csv', 'rtl-transitions.csv'):
        (BUILD / name).unlink(missing_ok=True)
    compile_command = [str(TOOLS / 'iverilog'), '-g2012', '-s', 'spi_capability_tb',
                       '-o', str(folder / 'replay.vvp'), 'src/programmable_output.v',
                       'src/project.v', 'experiments/rtl/spi_capability_tb.v']
    subprocess.run(compile_command, cwd=ROOT, check=True, capture_output=True, text=True)
    command = [str(TOOLS / 'vvp'), str(folder / 'replay.vvp'),
               f'+CASES={BUILD / "cases.dat"}', f'+OUT_DIR={BUILD}']
    proc = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=600)
    (folder / 'simulation.log').write_text(proc.stdout+proc.stderr)
    assert proc.returncode == 0, proc.stdout+proc.stderr
    with (BUILD / 'rtl-metrics.csv').open() as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == len(cases), (len(rows), len(cases))
    for case, strings in zip(cases, rows):
        row = {k: int(v) for k, v in strings.items()}
        result = case['result']
        for name in ('id', 'variant', 'command', 'expected'):
            assert row[name] == case[name], (case['id'], name, row[name], case[name])
        for name in ('response', 'rx', 'fault', 'paused', 'released', 'ownership'):
            assert row[name] == result[name], (case['id'], name, row[name], result[name])
        for name in ('setup', 'hold', 'sample', 'enabled', 'hold_lower_bound'):
            for bit in range(8):
                assert row[f'{name}{bit}'] == result[name][bit], (case['id'], name, bit, row[f'{name}{bit}'], result[name][bit])
        assert row['min_setup_units'] == min(result['setup'])
        assert row['min_hold_units'] == min(result['hold'])
        assert row['loader_error'] == 0 and row['load_host_acks'] == 58
        assert row['transition_count'] == len(result['transitions'])
    with (BUILD / 'rtl-transitions.csv').open() as stream:
        transitions = list(csv.DictReader(stream))
    expected = [(case['id'], tr) for case in cases for tr in case['result']['transitions']]
    assert len(transitions) == len(expected), (len(transitions), len(expected))
    for strings, (case_id, tr) in zip(transitions, expected):
        row = {k: int(v) for k, v in strings.items()}
        assert row['id'] == case_id
        for key, value in tr.items():
            assert row[key] == value, (case_id, key, row[key], value)
    print(f'REPLAY agrees: {len(cases)} cases, {len(cases)*8} samples, {len(expected)} transitions', flush=True)
    return dict(cases=len(cases), response_bit_samples=len(cases)*8,
                transitions=len(expected), complete_model_agreement=True,
                compile_command=compile_command, command=command,
                artifacts={str(p.relative_to(ROOT)): sha(p) for p in
                    [BUILD/'cases.dat', BUILD/'rtl-metrics.csv', BUILD/'rtl-transitions.csv',
                     folder/'simulation.log', folder/'replay.vvp']})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--stage', choices=('model', 'formal', 'all'), default='all')
    args = parser.parse_args()
    BUILD.mkdir(parents=True, exist_ok=True)
    report = dict(schema=1, status='running', requested_stage=args.stage,
                  scope='Fixed ideal-digital SPI contract; no physical timing or global optimum claim.',
                  core_period_ns=50, unit_ps=3125, gaps_clocks=[3,7,12],
                  phases_units=[0,1,8,15], cs_offsets_clocks=[32,47],
                  programs=VARIANTS, state_bits=STATE_BITS, program_bits=1024,
                  source_artifacts={str(p.relative_to(ROOT)): sha(p) for p in
                    [Path(__file__), ROOT/'experiments/rtl/spi_capability_tb.v',
                     ROOT/'src/programmable_output.v', ROOT/'src/project.v',
                     ROOT/'tools/program_timing.py', ROOT/'tools/spi_timing_contract.py',
                     ROOT/'experiments/firmware_capability_gate.py',
                     ROOT/'docs/spi-capability-experiment-plan.md']})
    output = ROOT/'results/spi_capability_gate.json' if args.stage == 'all' else BUILD/f'report-{args.stage}.json'
    try:
        if args.stage != 'formal':
            cases, report['groups'] = model_cases()
        if args.stage != 'model':
            report['yosys_version'] = subprocess.check_output([str(YOSYS), '-V'], text=True).strip()
            report['yices_version'] = subprocess.check_output([str(TOOLS/'yices-smt2'), '--version'], text=True).strip()
            report['formal'] = [formal_case(3, 'unsat'), formal_case(4, 'sat')]
        if args.stage == 'all':
            report['replay'] = replay(cases)
            groups = report['groups']
            prediction = (groups['early_compare/G7']['passed'] == 2048 and
                          groups['conservative/G7']['passed'] == 2042 and
                          groups['conservative/G7']['failed_by_requirement'] == {'setup': 6} and
                          all(groups[f'{name}/G12']['passed'] == 2048 for name in VARIANTS))
            report['predeclared_schedule_prediction_confirmed'] = prediction
            report['originality_decision'] = ('Retire as originality lead; retain supporting verification.'
                                              if prediction else 'Review discrepancy before making a contribution claim.')
        report['status'] = 'complete' if args.stage == 'all' else 'partial'
    except Exception as error:
        report['status'], report['error'] = 'failed', str(error)
        raise
    finally:
        output.write_text(json.dumps(report, indent=2)+'\n')


if __name__ == '__main__':
    main()
