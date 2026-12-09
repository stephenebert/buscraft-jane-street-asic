#!/usr/bin/env python3
"""Qualify explicit flex-v2 or flex-v3 timing consumers, preserving legacy timing contracts.

Models emit observations before RTL runs; pin replay imports no interpreter.
The deliberate lost-JPIN-target-bit model must disagree with unchanged RTL.
This checks digital timing only, not host wall-time or silicon/pad behavior.
"""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import protocol_program as p
from tools.check_program_timing import analyze, replay, source_hashes, write_json
from tools.program_timing import ProgramMachine
from tools.uart_program import uart_program
from tools.spi_timing_program import spi_timing_program
from tools.hardware_profile import profile


class LostJpinTargetBit(ProgramMachine):
    """Deliberate historical-width decoder defect; never used by production."""
    def step(self, raw):
        execute = self.running and self.watchdog != 1 and not self.paused and not self.wait and 0 <= self.pc < len(self.code)
        op, arg = self.code[self.pc] if execute else (None, None)
        sampled = self.sync
        super().step(raw)
        if op == 12 and ((sampled >> ((arg >> 6) & 3)) & 1) == ((arg >> 8) & 1):
            self.pc = arg & 63


ROUTED_MAPS = ((6, 1, 4, 3), (2, 5, 0, 7))


def model_case(name, words, cycles, raw=15, engine=0, machine=ProgramMachine,
               hardware_profile='flex-v2', writable_mask=15):
    core = machine(words, initial_inputs=raw, profile=hardware_profile)
    mapping = ROUTED_MAPS[engine] if hardware_profile == 'flex-v3' else tuple(range(engine * 4, engine * 4 + 4))
    def physical(value):
        return sum(((value >> logical) & 1) << pin for logical, pin in enumerate(mapping))
    expected = []
    for _ in range(cycles):
        core.step(raw & ~(core.direction & writable_mask & ~core.output))
        expected.append(dict(output=core.output & writable_mask, direction=core.direction & writable_mask,
                             running=core.running, paused=core.paused, fault=core.fault))
        if hardware_profile == 'flex-v3':
            expected[-1].update(physical_output=physical(core.output & writable_mask),
                                physical_direction=physical(core.direction & writable_mask))
    assert core.paused or not core.running
    return dict(id=name + '-engine%d' % engine, program=words, raw_inputs=raw,
                engine=engine, hardware_profile=hardware_profile, pin_mapping=list(mapping),
                writable_mask=writable_mask, expected=expected, received=core.rx)


def execution_cases(machine=ProgramMachine, hardware_profile="flex-v2"):
    specs = []
    words = [p.out(0), p.direction(4), p.load(4), p.count(3), p.jump(70, 'flex-v2')]
    words += [p.wait(0)] * (70-len(words))
    words += [p.shift(2), p.loop(70, 'flex-v2'), p.pause()]
    specs.append(('jump_loop70', words, 16, 15))
    for pin, level, raw in ((3, 0, 7), (2, 1, 4), (1, 0, 15), (0, 1, 0)):
        words = [p.jump_pin(pin, level, 90, 'flex-v2'), p.out(5), p.direction(15), p.pause()]
        words += [p.wait(0)] * (90-len(words))
        words += [p.in_bit(pin), p.out(10), p.direction(15), p.pause()]
        specs.append(('jpin%d_%d_%d' % (pin, level, raw), words, 110, raw))
    specs += [('word127_pause', [p.jump(127, 'flex-v2')] + [p.wait(0)]*126 + [p.pause()], 5, 15),
              ('word127_fallthrough_fault', [p.jump(127, 'flex-v2')] + [p.wait(0)]*127, 5, 15),
              ('unwritten127_fault', [p.direction(15), p.jump(127, 'flex-v2')], 5, 15),
              ('full128word_uart', uart_program(range(14), 16, 'flex-v2'), 2500, 15)]
    cases = [model_case(name, words, clocks, raw, engine, machine, hardware_profile)
             for engine in (0, 1) for name, words, clocks, raw in specs]
    if hardware_profile == 'flex-v3':
        for engine in (0, 1):
            for mask in (0, 5):
                # The unchanged core intentionally asks to drive every logical
                # pin. The route capability must suppress unauthorized pads.
                cases.append(model_case('capability_mask%d' % mask,
                    [p.out(10), p.direction(15), p.in_bit(1), p.pause()], 8, 15,
                    engine, machine, hardware_profile, mask))
    return cases


def isa_replay(cases, directory, hardware_profile="flex-v2"):
    directory.mkdir(parents=True, exist_ok=True)
    inputs, metrics, xml = [directory / n for n in ('cases.json', 'metrics.json', 'results.xml')]
    write_json(inputs, cases)
    for stale in (metrics, xml): stale.unlink(missing_ok=True)
    env = os.environ.copy()
    for key in ('COCOTB_TESTCASE', 'TESTCASE', 'COCOTB_TEST_FILTER', 'GATES', 'VERILOG_SOURCES', 'SIM_BUILD', 'COCOTB_RESULTS_FILE'):
        env.pop(key, None)
    env.update(FLEX_TIMING_ISA_CASES=str(inputs), FLEX_TIMING_ISA_METRICS=str(metrics))
    env['PATH'] = str(Path(sys.executable).parent) + os.pathsep + env.get('PATH', '')
    env['PYTHONPATH'] = str(ROOT / 'test') + os.pathsep + env.get('PYTHONPATH', '')
    cad = Path(os.environ.get('OSS_CAD_SUITE', ROOT / 'build/tools/oss-cad-suite'))
    command = ['make', '-C', str(directory), '-f', str(ROOT/'test/Makefile'), 'sim',
        'HARDWARE_PROFILE='+hardware_profile, 'PROJECT_ROOT='+str(ROOT), 'PYTHON='+sys.executable, 'COCOTB_TEST_MODULES=test_flex_timing_isa',
        'COCOTB_RESULTS_FILE='+str(xml), 'SIM_BUILD='+str(directory/'sim_build'),
        'VERILOG_SOURCES='+' '.join(str(ROOT/n) for n in (*profile(hardware_profile)['rtl_sources'], 'test/flex_timing_tb.v'))]
    if (cad/'bin/iverilog').exists():
        command += ['CMD='+str(cad/'bin/iverilog'), 'ICARUS_BIN_DIR='+os.environ.get('ICARUS_BIN_DIR', str(cad/'libexec'))]
    with (directory/'simulation.log').open('w') as stream:
        completed = subprocess.run(command, env=env, stdout=stream, stderr=subprocess.STDOUT, timeout=300)
    tests = list(ET.parse(xml).iter('testcase'))
    observed = json.loads(metrics.read_text())
    exact = (len(observed['cases']) == len(cases) and all(
        actual['id'] == expected['id'] and actual['observations'] == expected['expected'] and actual['received'] == expected['received']
        for actual, expected in zip(observed['cases'], cases)))
    okay = (completed.returncode == 0 and len(tests) == 1 and tests[0].get('name') == 'extended_timing_semantics'
            and not any(tests[0].find(t) is not None for t in ('failure','error','skipped'))
            and exact and observed['status'] == 'passed' and not observed['mismatches'])
    return dict(passed=okay, cases=len(cases), observed_cases=len(observed['cases']),
                mismatch_count=len(observed['mismatches']), returncode=completed.returncode,
                artifacts={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in (inputs,metrics,xml,directory/'simulation.log')})


def relocate(words):
    """Independent manual address relocation puts the actual code above word63."""
    result = [0x3040] + [0x2000]*63
    for word in words:
        op, arg = word >> 12, word & 4095
        if op in (3, 7):
            word = op << 12 | (arg + 64)
        elif op == 12:
            word = (word & ~63) | (arg & 63) | 512
        result.append(word)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--hardware-profile', choices=('flex-v2', 'flex-v3'), default='flex-v2')
    args = parser.parse_args()
    selected_profile = args.hardware_profile
    directory = args.output_dir.resolve(); directory.mkdir(parents=True, exist_ok=False)
    extras = ('tools/check_flex_timing_migration.py', 'test/test_flex_timing_isa.py', 'test/test_flex_timing_profile.py')
    def hashes():
        return {**source_hashes(), **{n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in extras}}
    before = hashes()
    report = dict(status='incomplete', hardware_profile=selected_profile, engines=[0,1], source_sha256=before, timing={}, isa={},
        scope='Independent digital timing replay on both selected-profile engines; peer idle; distinct routed wires; no analog or manufactured hardware claims')
    write_json(directory/'report.json', report)
    report['isa'] = isa_replay(execution_cases(hardware_profile=selected_profile), directory/'isa', selected_profile)
    # The corrupted interpreter is measured against the correct unchanged RTL.
    report['lost_jpin_bit_control'] = isa_replay(execution_cases(LostJpinTargetBit, selected_profile), directory/'lost-jpin-bit-control', selected_profile)
    report['lost_jpin_bit_control']['rejected'] = (not report['lost_jpin_bit_control']['passed'] and
        report['lost_jpin_bit_control']['observed_cases'] == report['lost_jpin_bit_control']['cases'] and
        report['lost_jpin_bit_control']['mismatch_count'] > 0)
    if selected_profile == 'flex-v3':
        wrong = copy.deepcopy(execution_cases(hardware_profile=selected_profile))
        for case in wrong:
            # Keep the independent prediction bound to its original physical
            # pads, but deliberately program the descriptor with P0/P2 swapped.
            case['pin_mapping'][0], case['pin_mapping'][2] = case['pin_mapping'][2], case['pin_mapping'][0]
        control = isa_replay(wrong, directory/'wrong-physical-pin-control', selected_profile)
        control['rejected'] = (not control['passed'] and control['observed_cases'] == control['cases']
                               and control['mismatch_count'] > 0)
        report['wrong_physical_pin_control'] = control
    for engine in (0,1):
        for protocol in ('spi_echo','uart_rx'):
            for extended in (False,True):
                words = (spi_timing_program('early_reply', profile=selected_profile).words if protocol == 'spi_echo'
                         else p.uart_rx_program(16, profile=selected_profile))
                if extended: words = relocate(words)
                contract = dict(schema_version=1,name='flex timing migration',hardware_profile=selected_profile,engine=engine,
                    protocol=protocol,program=words,commands=[0,85,166,255],model='ideal_two_stage_common_phase',
                    timing=(dict(high_clocks=[5,12],low_clocks=[4,12],setup_clocks=1,hold_clocks=1) if protocol=='spi_echo'
                            else dict(bit_period_units=[248,256,264],end_guard_clocks=64)))
                if selected_profile == 'flex-v3':
                    contract.update(pin_mapping=list(ROUTED_MAPS[engine]), writable_mask=2 if protocol == 'spi_echo' else 0)
                name = '%s-engine%d-%s' % (protocol,engine,'high-code' if extended else 'original-code')
                summary,bundle = analyze(contract)
                write_json(directory/name/'bundle.json',bundle)
                result = replay(bundle,directory/name/'replay')
                report['timing'][name] = dict(contract_satisfied=summary['contract_satisfied'],
                    analyzed_cases=summary['analyzed_cases'],program_words=len(words),replay=result)
                print(name,result['passed'],flush=True)
                write_json(directory/'report.json',report)
    if selected_profile == 'flex-v3':
        missing_permission = dict(schema_version=1, name='SPI output permission withheld',
            hardware_profile=selected_profile, engine=1, pin_mapping=list(ROUTED_MAPS[1]), writable_mask=0,
            protocol='spi_echo', program=spi_timing_program('early_reply', profile=selected_profile).words,
            commands=[166], model='ideal_two_stage_common_phase',
            timing=dict(high_clocks=[12], low_clocks=[12], setup_clocks=1, hold_clocks=1))
        summary, bundle = analyze(missing_permission)
        write_json(directory/'missing-output-permission'/'bundle.json', bundle)
        result = replay(bundle, directory/'missing-output-permission'/'replay')
        report['missing_output_permission'] = dict(contract_satisfied=summary['contract_satisfied'], replay=result)
    report['sources_unchanged'] = hashes() == before
    passed = (report['sources_unchanged'] and report['isa']['passed'] and report['lost_jpin_bit_control']['rejected']
              and (selected_profile != 'flex-v3' or (report['wrong_physical_pin_control']['rejected']
                   and not report['missing_output_permission']['contract_satisfied']
                   and report['missing_output_permission']['replay']['passed']
                   and report['missing_output_permission']['replay']['counterexamples_reproduced'] == 1))
              and all(r['contract_satisfied'] and r['replay']['passed'] for r in report['timing'].values()))
    report['status'] = 'passed' if passed else 'failed'
    report['rtl_pin_observation_cycles'] = sum(len(c['expected']) for c in execution_cases(hardware_profile=selected_profile))
    write_json(directory/'report.json',report)
    print(json.dumps(dict(status=report['status'],report=str(directory/'report.json'))))
    return 0 if passed else 1
if __name__ == '__main__':
    raise SystemExit(main())
