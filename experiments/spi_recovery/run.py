#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run bounded SPI recovery on unchanged flex-v3 RTL, retaining every attempt."""
import argparse
import hashlib
import importlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
BASELINE = '39baefd6d366a2acd9d109141b951e8599530738'
CLOCK_NS = 50
MAPS = {0: [2, 5, 0, 7], 1: [6, 1, 4, 3]}
UART_PINS = {0: 1, 1: 7}
SOURCES = ['src/flex_core.v', 'src/flex_loader.v', 'src/flex_top.v',
           'tools/protocol_program.py', 'tools/hardware_profile.py', 'tools/uart_program.py',
           'experiments/spi_recovery/program.py', 'experiments/spi_recovery/testbench.v',
           'experiments/spi_recovery/run.py', 'experiments/spi_recovery/audit.py',
           'experiments/spi_recovery/plan.md']


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def invoke(cmd, cwd, log):
    result = subprocess.run([str(v) for v in cmd], cwd=cwd, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True)
    log.write_text(result.stdout)
    if result.returncode:
        raise RuntimeError(f'command exited {result.returncode}; see {log}')
    return result.stdout


class Stimulus:
    def __init__(self, engine, half):
        self.mapping = MAPS[engine]
        self.half = half
        self.time = 0
        self.ext = 255 & ~(1 << self.mapping[2]) & ~(1 << self.mapping[3])
        self.events = [(0, self.ext)]
        self.cases = []

    def set(self, clocks=0, **pins):
        self.time += clocks * CLOCK_NS
        for name, value in pins.items():
            p = self.mapping[{'mosi': 0, 'sclk': 2, 'cs': 3}[name]]
            self.ext = (self.ext & ~(1 << p)) | (value << p)
        if self.events[-1][0] == self.time:
            self.events[-1] = (self.time, self.ext)
        else:
            self.events.append((self.time, self.ext))

    def startup(self):
        start = self.time
        self.set(64, cs=1)
        rise = self.time
        self.set(32)
        self.cases.append(dict(name='startup_selected_waits_for_deselect',
                               kind='startup_selected', start_ns=start, cs_rise_ns=rise,
                               end_ns=self.time, sample_ns=[], check_echo=False))

    def transfer(self, command, name, abort_index=None, abort_side=None, offset=1):
        # No host operation occurs between any of these frames.
        self.set(0, cs=0, sclk=0, mosi=(command >> 7) & 1)
        start, samples = self.time, []
        for index in range(16):
            first_wait = 32 if index == 0 else self.half
            if index == abort_index and abort_side == 'before':
                self.set(first_wait - 1, cs=1)
                break
            self.set(first_wait, sclk=1)
            samples.append(self.time)
            if index == abort_index and abort_side == 'after':
                self.set(offset, cs=1)
                break
            self.set(self.half, sclk=0)
            if index < 7:
                self.set(0, mosi=(command >> (6-index)) & 1)
        else:
            self.set(32, cs=1)
        rise = self.time
        # SCLK is deliberately parked at its current level after CS rises.
        self.set(32)
        self.cases.append(dict(name=name, kind='valid' if abort_index is None else 'abort',
                               start_ns=start, cs_rise_ns=rise, end_ns=self.time,
                               command=command, sample_ns=samples,
                               check_echo=abort_index is None,
                               abort_index=abort_index, abort_side=abort_side,
                               abort_offset_clocks=offset if abort_side == 'after' else None))

    def idle_and_watchdog(self):
        start = self.time
        self.set(66000)
        self.cases.append(dict(name='deselected_idle_beyond_watchdog', kind='idle',
                               start_ns=start, end_ns=self.time, sample_ns=[], check_echo=False))
        self.transfer(0x96, 'valid_after_long_idle')
        self.set(0, cs=0, sclk=0)
        start = self.time
        self.set(66000)
        self.cases.append(dict(name='selected_stall_expires_watchdog', kind='watchdog',
                               start_ns=start, end_ns=self.time, sample_ns=[], check_echo=False))

    def short_selection(self, width):
        self.set(0, cs=0, sclk=0)
        start = self.time
        self.set(width, cs=1)
        rise = self.time
        self.set(32)
        self.cases.append(dict(name=f'no_clock_selection_{width}', kind='abort',
                               start_ns=start, cs_rise_ns=rise, end_ns=self.time,
                               command=0, sample_ns=[], check_echo=False))

    def write(self, folder):
        last = 0
        lines = []
        for t, ext in self.events:
            lines.append(f'{t-last} {ext:02x}\n')
            last = t
        (folder/'stimulus.dat').write_text(''.join(lines))
        data = dict(clock_period_ns=CLOCK_NS, half_period_clocks=self.half,
                    duration_ns=self.time, cases=self.cases,
                    external_events=[dict(time_ns=t, ext=v) for t,v in self.events])
        (folder/'schedule.json').write_text(json.dumps(data, indent=2)+'\n')
        return data


def schedule(engine, half, suite):
    s = Stimulus(engine, half)
    s.startup()
    if suite == 'baseline-positive':
        s.transfer(0xa5, 'single_supported_baseline_frame')
    elif suite == 'abort-control':
        s.transfer(0xa5, 'abort_no_first_clock', 0, 'before')
        s.transfer(0x3c, 'valid_after_abort')
    else:
        values = range(256) if suite == 'full' else [0, 255, 0xa5, 0x5a, 0x81, 0x7e]
        for value in values:
            s.transfer(value, f'complete_{value:02x}')
        for width in range(1, 13):
            s.short_selection(width)
            s.transfer(width * 17, f'recovery_short_selection_{width}')
        for index in range(16):
            for side in ('before', 'after'):
                value = 0xa5 if index % 2 == 0 else 0x5a
                s.transfer(value, f'abort_{index:02}_{side}', index, side)
                s.transfer(value ^ 0xff, f'recovery_{index:02}_{side}')
        # Probe unpolled byte-boundary/cleanup work at each individual clock.
        for index in (7, 15):
            for offset in range(2, 11):
                if offset >= half:
                    continue
                s.transfer(0xff if offset % 2 else 0, f'boundary_{index}_{offset}',
                           index, 'after', offset)
                s.transfer(0x96 if offset % 2 else 0x69, f'boundary_recovery_{index}_{offset}')
        if suite == 'full':
            s.idle_and_watchdog()
    return s


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--iverilog', default=shutil.which('iverilog'))
    parser.add_argument('--vvp', default=shutil.which('vvp'))
    parser.add_argument('--quick', action='store_true', help='development subset, never full qualification')
    args = parser.parse_args()
    if not args.iverilog or not args.vvp:
        parser.error('supply --iverilog and --vvp paths')
    output = args.output.resolve()
    if output.exists():
        parser.error('output exists; use a fresh directory to preserve previous evidence')
    output.mkdir(parents=True)
    report = dict(schema='spi-recovery-experiment-v1', status='running', baseline_commit=BASELINE,
                  qualification=not args.quick, simulations=[], scope='RTL digital firmware experiment; no RTL change or physical requalification.')
    exit_code = 1
    try:
        original_hashes = {name: sha(ROOT/name) for name in SOURCES}
        snapshot = output/'source'
        for name in SOURCES:
            dst = snapshot/name; dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT/name, dst)
        report['source_hashes'] = original_hashes
        for name in SOURCES[:6]:
            pinned = subprocess.check_output(['git', 'show', f'{BASELINE}:{name}'], cwd=ROOT)
            if hashlib.sha256(pinned).hexdigest() != original_hashes[name]:
                raise AssertionError('baseline source changed: '+name)
        report['baseline_files_byte_identical'] = SOURCES[:6]
        report['working_commit'] = subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
        report['tool_hashes'] = {}
        for executable in (Path(args.iverilog), Path(args.vvp), Path(sys.executable)):
            report['tool_hashes'][str(executable.resolve())] = sha(executable.resolve())
            real = executable.parent.parent/'libexec'/executable.name
            if real.exists(): report['tool_hashes'][str(real)] = sha(real)
        invoke([args.iverilog,'-V'], output, output/'iverilog-version.log')
        invoke([args.vvp,'-V'], output, output/'vvp-version.log')
        code = ('import sys,json;sys.path.insert(0,sys.argv[1]);'
                'from experiments.spi_recovery.program import spi_recovery_program;'
                'from tools.protocol_program import spi_target_program;'
                'from tools.uart_program import uart_program;'
                'u=uart_program(b"IRQ READY\\r\\n",128,"flex-v3");u[-1]=0x3001;'
                'print(json.dumps(dict(candidate=spi_recovery_program(),'
                'baseline=spi_target_program(profile="flex-v3"),uart=u)))')
        programs = json.loads(invoke([sys.executable,'-I','-B','-c',code,snapshot], output, output/'programs.json'))
        # Deliberately remove only active CS-high conditional branches. This
        # must make the recovery audit fail without changing hardware.
        programs['no_cs_checks'] = [0x2000 if (w>>12 == 12 and (w>>6)&3 == 3 and (w>>8)&1)
                                    else w for w in programs['candidate']]
        for name, words in programs.items():
            if len(words)>128: raise AssertionError('program does not fit: '+name)
            (output/(name+'.hex')).write_text(''.join(f'{w:04x}\n' for w in words))
        report['programs'] = {name: dict(words=len(words), sha256=sha(output/(name+'.hex')))
                              for name,words in programs.items()}
        compiler = [args.iverilog,'-g2012','-s','spi_recovery_tb','-o',output/'test.vvp']
        compiler += [snapshot/name for name in SOURCES[:3]+['experiments/spi_recovery/testbench.v']]
        invoke(compiler, output, output/'compile.log')
        report['compile_command'] = list(map(str,compiler))
        sys.path.insert(0,str(snapshot))
        audit = importlib.import_module('experiments.spi_recovery.audit')

        def run(name, image, engine, half, phase, suite, alone=False):
            folder=output/name;folder.mkdir()
            sched=schedule(engine,half,suite).write(folder)
            cmd=[args.vvp,output/'test.vvp',f'+OUT={folder}',f'+PROGRAM={output/(image+".hex")}',
                 f'+STIMULUS={folder/"stimulus.dat"}',f'+ENGINE={engine}',
                 f'+SPI_WORDS={len(programs[image])}',f'+UART_WORDS={len(programs["uart"])}',
                 f'+ALONE={int(alone)}',f'+PHASE={phase}']
            invoke(cmd,output,folder/'simulation.log')
            meta=json.loads((folder/'observed.json').read_text())
            meta.update(spi_engine=engine,spi_mapping=MAPS[engine],uart_pin=UART_PINS[engine],
                        half_period_clocks=half,phase_ns=phase,alone=alone,image=image,suite=suite,
                        duration_ns=sched['duration_ns'])
            (folder/'meta.json').write_text(json.dumps(meta,indent=2)+'\n')
            result=None if alone else audit.audit_run(folder)
            if result is not None: (folder/'audit.json').write_text(json.dumps(result,indent=2)+'\n')
            record=dict(name=name,image=image,engine=engine,half_period_clocks=half,phase_ns=phase,
                        suite=suite,alone=alone,command=list(map(str,cmd)),audit=result)
            report['simulations'].append(record)
            (output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
            return folder,result

        role_values=(0,) if args.quick else (0,1)
        phase_values=(1,) if args.quick else (1,13,27,49)
        for engine in role_values:
            for phase in phase_values:
                base=f'accepted-e{engine}-p{phase}'
                suite='timing' if args.quick else 'full'
                folder,result=run(base,'candidate',engine,32,phase,suite)
                isolated,_=run(base+'-isolated','candidate',engine,32,phase,suite,True)
                comparison=audit.compare_uart([isolated,folder])
                (folder/'uart-comparison.json').write_text(json.dumps(comparison,indent=2)+'\n')
                report['simulations'][-2]['uart_comparison']=comparison
                if not result['passed'] or not comparison['passed']:
                    raise AssertionError('accepted contract failed: '+base)
        positive,positive_result=run('baseline-supported','baseline',0,32,1,'baseline-positive')
        # Baseline is intentionally one-shot/paused; only its admitted reply
        # and pin timing are a positive control, not autonomous rearming.
        report['baseline_positive']=positive_result
        if (not positive_result['echoes'] or
            any(e['observed']!=e['expected'] or not e['driven'] for e in positive_result['echoes']) or
            positive_result['final_spi_status']!=2 or
            positive_result['failure_counts']!={'case_execution_status':1,'final_spi_status':1}):
            raise AssertionError('baseline did not pass its supported single-frame behavior')
        for image in ('baseline','no_cs_checks'):
            folder,result=run(image+'-abort-control',image,0,32,1,'abort-control')
            if result['passed'] or not result['failure_counts'].get('deselection_release_bound'):
                raise AssertionError('negative control did not fail release check: '+image)
        if not args.quick:
            for half in (4,6,8,10,12,16,20,24,32):
                for phase in (1,13,27,49):
                    run(f'timing-h{half}-p{phase}','candidate',0,half,phase,'timing')
        for name,expected in original_hashes.items():
            if sha(ROOT/name)!=expected or sha(snapshot/name)!=expected:
                raise AssertionError('source changed during run: '+name)
        report.update(status='passed',inputs_unchanged=True)
        exit_code=0
    except Exception as error:
        report.update(status='failed',failure=str(error))
    (output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(report['status'].upper(),output/'report.json',flush=True)
    if exit_code: print(report['failure'],file=sys.stderr)
    return exit_code


if __name__=='__main__':
    sys.exit(main())
