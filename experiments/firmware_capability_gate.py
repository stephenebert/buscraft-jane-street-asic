#!/usr/bin/env python3
"""Bounded, shared-program capability checks against the unchanged core RTL.

This applies ordinary SMT-based bounded synthesis; it is not a new algorithm.
Generated instrumentation adds only shared initial-state assumptions.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'build' / 'firmware-capability'
YOSYS = ROOT / 'build/tools/oss-cad-suite/bin/yosys'
TOOLS = YOSYS.parent
STATE = ('program_valid', 'pc', 'shift_register', 'loop_counter', 'wait_counter',
         'watchdog', 'input_meta', 'input_sync', 'pins', 'directions', 'received',
         'running', 'paused', 'done', 'fault')
STATE_BITS = 147


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def instrument(source: str) -> str:
    header = 'module programmable_output (\n'
    assert source.count(header) == 1 and source.count('endmodule') == 1
    result = source.replace(header, header +
        '    input wire [1023:0] formal_image,\n'
        f'    input wire [{STATE_BITS-1}:0] formal_state,\n')
    block = '\n    // Verification-only constraints on the initial state.\n'
    block += '    always @* if ($initstate)\n'
    block += '        assume({' + ', '.join(STATE) + '} == formal_state);\n'
    block += '    genvar word;\n'
    block += '    generate for (word = 0; word < 64; word = word + 1) begin\n'
    block += '        always @* if ($initstate)\n'
    block += '            assume(program_memory[word] == formal_image[16*word +: 16]);\n'
    block += '    end endgenerate\n'
    return result.replace('endmodule', block + 'endmodule')


def harness(kind: str, deadline: int) -> str:
    values = range(4) if kind == 'xor' else range(2)
    lines = ['module capability(input wire clk);',
             '(* anyconst *) reg [1023:0] image;',
             f'(* anyconst *) reg [{STATE_BITS-1}:0] seed;',
             'reg [3:0] step = 0;',
             'always @(posedge clk) step <= step + 1;']
    terms = []
    for value in values:
        lines += [f'wire [3:0] p{value}, d{value};',
            f'wire [3:0] raw{value} = (p{value} & d{value}) | (4\'d{8+value} & ~d{value});',
            f'programmable_output c{value} (',
            '.formal_image(image), .formal_state(seed),',
            '.clk(clk), .rst_n(1\'b1), .enable(1\'b1),',
            '.program_write(1\'b0), .program_address(6\'d0), .program_data(16\'d0),',
            '.clear_program(1\'b0), .start(1\'b0), .stop(1\'b0),',
            '.resume_execution(1\'b0), .write_tx(1\'b0), .write_pc(1\'b0),',
            '.write_count(1\'b0), .host_data(8\'d0),',
            f'.pin_inputs(raw{value}), .pins(p{value}), .directions(d{value}),',
            '.received(), .running(), .paused(), .done(), .fault());']
        required = (value & 1) ^ ((value >> 1) & 1) if kind == 'xor' else value
        terms.append(f'(d{value}[2] && p{value}[2] == 1\'b{required})')
    lines += ['wire all_correct = ' + ' && '.join(terms) + ';',
              f'always @* if (step <= {deadline}) assert(!all_correct);',
              'endmodule']
    return '\n'.join(lines) + '\n'


def run_case(kind: str, deadline: int, expected: str, one_stage: bool = False) -> dict:
    case = BUILD / f'{kind}-step{deadline}' / ('one-stage' if one_stage else 'original')
    case.mkdir(parents=True, exist_ok=True)
    (case / 'witness.vcd').unlink(missing_ok=True)
    top = case / 'harness.v'
    top.write_text(harness(kind, deadline))
    instrumented = case / 'instrumented.v'
    source = (ROOT / 'src/programmable_output.v').read_text()
    if one_stage:
        assert source.count('input_sync <= input_meta;') == 1
        source = source.replace('input_sync <= input_meta;', 'input_sync <= pin_inputs;')
    instrumented.write_text(instrument(source))
    model = case / 'model.smt2'
    commands = (f'read_verilog -formal {instrumented} {top}\n'
                'hierarchy -top capability\nproc\nflatten\nmemory_collect\n'
                'formalff -clk2ff -ff2anyinit\nopt_clean\n'
                'formalff -anyinit2ff\nchformal -lower\n'
                f'write_smt2 -wires {model}\n')
    script = case / 'check.ys'
    script.write_text(commands)
    started = time.monotonic()
    proc = subprocess.run([str(YOSYS), '-Q', '-T', '-s', str(script)],
                          capture_output=True, text=True, timeout=60)
    log = case / 'yosys.log'
    log.write_text(proc.stdout + proc.stderr)
    assert proc.returncode == 0, f'Yosys failed: {log}'
    env = dict(os.environ, PATH=str(TOOLS) + os.pathsep + os.environ.get('PATH', ''))
    depth = str(deadline+1) if expected == 'unsat' else f'{deadline}:{deadline+1}'
    solver_command = [str(TOOLS / 'yosys-smtbmc'), '-s', 'yices', '-t', depth,
                      '--presat', '--timeout', '90', '--noprogress',
                      '--dump-vcd', str(case / 'witness.vcd'), str(model)]
    proc = subprocess.run(solver_command, capture_output=True, text=True,
                          timeout=240, env=env)
    solver_log = case / 'solver.log'
    solver_log.write_text(proc.stdout + proc.stderr)
    assert 'Assumptions are unsatisfiable' not in proc.stdout
    if proc.returncode == 0 and 'Status: PASSED' in proc.stdout:
        actual = 'unsat'
    elif proc.returncode == 1 and 'Status: FAILED' in proc.stdout:
        actual = 'sat'
    else:
        raise AssertionError(f'No conclusive SMT verdict: {solver_log}')
    assert actual == expected, f'{kind} deadline step {deadline}: {actual}, expected {expected}'
    result = {'task': kind, 'last_forbidden_step': deadline,
              'last_forbidden_capture_relative_edge': deadline-1,
              'verdict': actual, 'expected': expected,
              'diagnostic_one_stage_mutation': one_stage,
              'elapsed_seconds': time.monotonic()-started,
              'solver_command': solver_command,
              'artifacts': {str(p.relative_to(ROOT)): sha(p) for p in
                            (top, instrumented, script, log, model, solver_log)}}
    witness = case / 'witness.vcd'
    if witness.exists():
        result['artifacts'][str(witness.relative_to(ROOT))] = sha(witness)
    print(f'PASS {kind} through e{deadline-1}: {actual}, one_stage={one_stage}', flush=True)
    return result


def public_replay() -> dict:
    """Check the independent public-pin bench and its complete CSV output."""
    case = BUILD / 'public-replay'
    case.mkdir(exist_ok=True)
    for name in ('observations.csv', 'simulation.log', 'replay.vvp'):
        (case / name).unlink(missing_ok=True)
    compile_command = [str(TOOLS / 'iverilog'), '-g2012', '-s',
                       'firmware_capability_tb', '-o', str(case / 'replay.vvp'),
                       'src/programmable_output.v', 'src/project.v',
                       'experiments/rtl/firmware_capability_tb.v']
    subprocess.run(compile_command, cwd=ROOT, check=True, capture_output=True, text=True)
    simulation_command = [str(TOOLS / 'vvp'), str(case / 'replay.vvp'),
                          f'+OUT_DIR={case}']
    proc = subprocess.run(simulation_command, cwd=ROOT, capture_output=True,
                          text=True, timeout=60)
    (case / 'simulation.log').write_text(proc.stdout + proc.stderr)
    assert proc.returncode == 0 and (
        'PASS firmware_capability_public_replay cases=36 edge_observations=216 '
        'delayed_e4_misses=6') in proc.stdout
    with (case / 'observations.csv').open() as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 216
    variants = {'xor_e4': 4, 'xor_delayed_e5': 5, 'single_bit_e3': 3}
    expected_keys = {(v, p, phase, e) for v in variants for p in range(4)
                     for phase in (10, 25, 40) for e in range(6)}
    seen = set()
    for row in rows:
        variant = row['variant']
        numbers = {k: int(v) for k, v in row.items() if k != 'variant'}
        pattern, phase, edge = (numbers[k] for k in
                               ('pattern_p1p0', 'phase_before_e0_ns', 'edge'))
        key = (variant, pattern, phase, edge)
        assert key in expected_keys and key not in seen
        seen.add(key)
        expected = pattern & 1
        if variant != 'single_bit_e3':
            expected ^= (pattern >> 1) & 1
        assert numbers['expected'] == expected
        assert numbers['response_value'] == (expected if edge >= variants[variant] else 0)
        assert numbers['response_enable'] == 1 and numbers['all_protocol_enables'] == 4
        assert numbers['host_acknowledgments'] == 130 and numbers['program_commits'] == 64
        assert numbers['status'] == 1
        assert numbers['e0_ns'] == numbers['start_ack_edge_ns'] + 350
        assert numbers['time_ns'] == numbers['e0_ns'] + 50 * edge + 1
    assert seen == expected_keys
    programs = {}
    for variant in variants:
        text = (case / f'{variant}.hex').read_text()
        words = [int(line.strip(), 16) for line in text.splitlines()
                 if line.strip() and not line.startswith('//')]
        assert len(words) == 64
        programs[variant] = words
    print('PASS public replay: 36 cases, 216 edge observations, 6 delayed misses', flush=True)
    return {'status': 'complete', 'cases': 36, 'edge_observations': 216,
            'clock_period_ns': 50, 'arrival_ns_before_e0': [10, 25, 40],
            'delayed_xor_e4_misses': 6, 'words_loaded_per_case': 64,
            'host_acknowledgments_per_case': 130, 'host_actions_after_start': 0,
            'first_all_correct_edges': variants, 'programs': programs,
            'compile_command': compile_command, 'simulation_command': simulation_command,
            'artifacts': {str(p.relative_to(ROOT)): sha(p) for p in sorted(case.iterdir())}}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--case', choices=['bit-early', 'bit-feasible', 'xor-early', 'xor-feasible', 'bit-one-stage'])
    args = parser.parse_args()
    BUILD.mkdir(parents=True, exist_ok=True)
    src = ROOT / 'src/programmable_output.v'
    (BUILD / 'instrumented.v').write_text(instrument(src.read_text()))
    cases = {'bit-early': ('bit', 3, 'unsat'), 'bit-feasible': ('bit', 4, 'sat'),
             'xor-early': ('xor', 4, 'unsat'), 'xor-feasible': ('xor', 5, 'sat'),
             'bit-one-stage': ('bit', 3, 'sat', True)}
    selected = [args.case] if args.case else list(cases)
    report = {'schema': 1, 'status': 'running', 'scope':
              'Bounded ideal-digital capability checks; SMT feasibility may use unreachable common state.',
              'method': 'Ordinary bounded SMT over coupled RTL copies with shared initial ROM/state; one explicitly marked diagnostic mutation.',
              'source_sha256': sha(src), 'instrumented_sha256': sha(BUILD / 'instrumented.v'),
              'runner_sha256': sha(Path(__file__)),
              'yosys_version': subprocess.check_output([str(YOSYS), '-V'], text=True).strip(),
              'yices_version': subprocess.check_output([str(TOOLS / 'yices-smt2'), '--version'], text=True).strip(),
              'source_artifacts': {str(p.relative_to(ROOT)): sha(p) for p in
                                   (src, ROOT / 'src/project.v', Path(__file__),
                                    ROOT / 'experiments/rtl/firmware_capability_tb.v')},
              'state_bits': STATE_BITS, 'program_bits': 1024, 'checks': []}
    output = (BUILD / f'report-{args.case}.json' if args.case else
              ROOT / 'results/firmware_capability_gate.json')
    report['requested_cases'] = selected
    try:
        for name in selected:
            report['checks'].append(run_case(*cases[name]))
        if not args.case:
            report['public_replay'] = public_replay()
        report['status'] = 'complete'
    except Exception as error:
        report['status'] = 'failed'
        report['error'] = str(error)
        raise
    finally:
        output.write_text(json.dumps(report, indent=2)+'\n')


if __name__ == '__main__':
    main()
