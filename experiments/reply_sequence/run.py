#!/usr/bin/env python3
"""Bounded firmware-only sequence proof; retained raw evidence and source snapshots."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.max31855.run import MAPS, UART_PINS
from experiments.max31855.audit import compare_uart
from experiments.reply_sequence.audit import audit
from experiments.reply_sequence.program import assembled_program, HEALTHY_FAULT_RECOVERY
from tools.reproduction_inputs import executable, revision_rtl
from tools.uart_program import uart_program
from tools.protocol_program import jump_pin


def write(path, obj): path.write_text(json.dumps(obj, indent=2, sort_keys=True)+'\n')
def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()


class Schedule:
    def __init__(self, engine, timing):
        self.timing = timing
        self.half = timing["spi_half_clocks"]
        self.core = timing["clock_period_ns"]
        self.mapping = MAPS[engine]
        self.t = 0
        self.ext = 255 & ~(1 << self.mapping[1]) & ~(1 << self.mapping[2])
        self.events = [(0, self.ext)]
        self.transactions = 0
        self.watchdogs = 0
    def set(self, clocks=0, **pins):
        self.t += clocks * self.core
        for name, value in pins.items():
            pin = self.mapping[dict(sclk=1,cs=2)[name]]
            self.ext = self.ext & ~(1 << pin) | value << pin
        if self.events[-1][0] == self.t: self.events[-1] = (self.t,self.ext)
        else: self.events.append((self.t,self.ext))
    def startup(self):
        self.set(self.half, cs=1)
        self.set(self.half)
    def frame(self, bits=32, final_fall=True, stall=0, stall_after=0):
        self.transactions += 1
        self.set(cs=0,sclk=0)
        for i in range(bits):
            self.set(self.half + (stall if i == stall_after else 0),sclk=1)
            if i+1 < bits or final_fall: self.set(self.half,sclk=0)
        self.set(self.half,cs=1)
        self.set(self.half,sclk=0)
    def watchdog(self, bits):
        self.transactions += 1
        self.watchdogs += 1
        self.set(cs=0,sclk=0)
        start = self.t
        for i in range(bits):
            self.set(self.half,sclk=1)
            if i+1 < bits: self.set(self.half,sclk=0)
        self.set(self.timing["watchdog_wait_clocks"]-(self.t-start)//self.core,cs=1)
        self.set(self.half,sclk=0)
        self.frame()  # Deselection alone does not restart a faulted engine.
    def save(self, folder):
        prev, lines = 0, []
        for t,v in self.events:
            lines.append(f'{t-prev} {v:02x}\n'); prev=t
        (folder/'stimulus.dat').write_text(''.join(lines))
        write(folder/'schedule.json',dict(duration_ns=self.t,events=self.events,
              transactions=self.transactions,watchdogs=self.watchdogs,timing=self.timing))


def schedule(engine, suite, timing):
    s = Schedule(engine, timing); s.startup()
    if suite == 'transport':
        for _ in range(6): s.frame()
        for n in range(32):
            for fall in (False,True):
                s.frame(n,final_fall=fall)
                s.frame(final_fall=fall)
        for n in (33,40):
            s.frame(n)
            s.frame()
        for n in (1,8,16,24,31):
            s.frame(n,stall=timing["temporary_stall_clocks"],stall_after=n-1)
            s.frame()
        s.set(timing["watchdog_wait_clocks"])
        for _ in range(4): s.frame(final_fall=False)
    elif suite.startswith('watchdog'):
        s.frame(); s.watchdog(int(suite.split('-')[1]))
    else:
        for _ in range(8): s.frame(final_fall=False)
    return s


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--iverilog',default='iverilog')
    p.add_argument('--vvp',default='vvp')
    p.add_argument('--quick',action='store_true')
    p.add_argument('--clock',choices=('20mhz','40mhz'),default='20mhz')
    p.add_argument('--rtl-revision',default='9c9ca33e41893ab51810c647d0118c54be37b3cf',
                   help='Immutable RTL revision, or worktree to snapshot concurrent integration')
    args=p.parse_args(); out=args.output.resolve()
    args.iverilog, args.vvp = executable(args.iverilog), executable(args.vvp)
    rtl_inputs={name:revision_rtl(ROOT,args.rtl_revision,name) for name in ('flex_core.v','flex_loader.v','flex_top.v')}
    timing=json.loads((ROOT/"experiments/reply_sequence/timing_profiles.json").read_text())[args.clock]
    if out.exists(): p.error('output exists; retain evidence and choose a new directory')
    out.mkdir(parents=True)
    report=dict(status='running',simulations=[],comparisons=[],controls=[],quick=args.quick,rtl_revision=args.rtl_revision,timing=timing)
    sources=['src/flex_core.v','src/flex_loader.v','src/flex_top.v',
             'tools/protocol_program.py','tools/hardware_profile.py','tools/uart_program.py','tools/reply_sequence.py','tools/reproduction_inputs.py',
             'experiments/reply_sequence/testbench.v','experiments/max31855/audit.py',
             'experiments/max31855/run.py','experiments/reply_sequence/plan.md',
             'experiments/reply_sequence/program.py','experiments/reply_sequence/audit.py',
             'experiments/reply_sequence/run.py','experiments/reply_sequence/test_program.py',
             'experiments/reply_sequence/test_production_entry.py',
             'experiments/reply_sequence/plan40.md','experiments/reply_sequence/timing_profiles.json']
    def invoke(cmd,log):
        proc=subprocess.run(list(map(str,cmd)),stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=180)
        log.write_text(proc.stdout)
        if proc.returncode: raise RuntimeError(f'command failed: {cmd}; see {log}')
    try:
        for name in sources:
            dest=out/'source'/name;dest.parent.mkdir(parents=True,exist_ok=True)
            if name in sources[:3] and args.rtl_revision != 'worktree':
                dest.write_bytes(rtl_inputs[Path(name).name])
            else: shutil.copyfile(ROOT/name,dest)
        report['source_hashes']={n:sha(out/'source'/n) for n in sources}
        # Snapshot first: production files may be owned by concurrent experiments.
        command=[args.iverilog,'-g2012','-s','max31855_tb',
                 '-Pmax31855_tb.CLOCK_PERIOD_NS='+str(timing['clock_period_ns']),'-o',out/'test.vvp']
        command += [out/'source'/n for n in sources[:3]+['experiments/reply_sequence/testbench.v']]
        report['compile_command']=list(map(str,command));invoke(command,out/'compile.log')
        u=uart_program(b'BC',timing['uart_period_clocks'],'flex-v3');u[-1]=0x3001
        (out/'uart.hex').write_text(''.join(f'{w:04x}\n' for w in u))
        programs={}
        for policy in ('cycle','hold_last'):
            programs[policy]=assembled_program(policy=policy,watchdog=timing["watchdog_units"])
        programs['arbitrary']=assembled_program([0x12345678,0xabcdef01,0x98765432],'cycle',watchdog=timing['watchdog_units'])
        # Actual wrong firmware, not merely perturbed audit expectations.
        from copy import deepcopy
        programs['no_advance']=deepcopy(programs['cycle'])
        programs['no_advance'].words[programs['cycle'].labels['commit']+5]=0x4400
        programs['advance_abort']=deepcopy(programs['cycle'])
        # Deliberately advance on partial CS aborts; the pin observer must reject it.
        for name,pc in programs['cycle'].labels.items():
            if name.startswith('check_cs_'):
                programs['advance_abort'].words[pc]=jump_pin(2,1,programs['cycle'].labels['commit'],'flex-v3')
        programs['wrong_data']=deepcopy(programs['cycle'])
        programs['wrong_data'].words[programs['cycle'].labels['byte0_load']] ^= 1
        programs['advance_extra']=deepcopy(programs['cycle'])
        programs['advance_extra'].words[programs['cycle'].labels['extra_clock']+1] = 0x3000 | programs['cycle'].labels['commit']
        programs['no_watchdog']=deepcopy(programs['cycle'])
        programs['no_watchdog'].words[programs['cycle'].labels['selected_limit']] = 0xe000
        for name,program in programs.items():
            (out/(name+'.hex')).write_text(''.join(f'{w:04x}\n' for w in program.words))
        report['program_words']={name:len(p.words) for name,p in programs.items()}
        report['image_binding']={name:dict(sha256=sha(out/(name+'.hex')),
               watchdog_pc=p.labels['selected_limit'],watchdog_instruction=p.words[p.labels['selected_limit']])
               for name,p in programs.items()}
        report['uart_binding']=dict(sha256=sha(out/'uart.hex'),words=len(u),
               bit_period_clocks=timing['uart_period_clocks'],bit_period_ns=timing['uart_period_clocks']*timing['clock_period_ns'])
        def run(name,engine,phase,image,suite,alone=False):
            folder=out/name;folder.mkdir()
            sched=schedule(engine,suite,timing);sched.save(folder)
            restarting = suite.startswith('watchdog') and not alone and image == 'cycle'
            if restarting:
                (folder/'restart').mkdir();sched.save(folder/'restart')
            cmd=[args.vvp,out/'test.vvp',f'+OUT={folder}',f'+PROGRAM={out/(image+".hex")}',
                 f'+STIMULUS={folder/"stimulus.dat"}',f'+ENGINE={engine}',
                 f'+SENSOR_WORDS={len(programs[image].words)}',f'+UART_WORDS={len(u)}',
                 f'+ALONE={int(alone)}',f'+PHASE={phase}',f'+RESTART={int(restarting)}']
            invoke(cmd,folder/'simulation.log')
            meta=json.loads((folder/'observed.json').read_text())
            frames=([0x12345678,0xabcdef01,0x98765432] if image=='arbitrary' else list(HEALTHY_FAULT_RECOVERY))
            meta.update(timing=timing,mapping=MAPS[engine],uart_pin=UART_PINS[engine],frames=frames,
                        policy='hold_last' if image=='hold_last' else 'cycle')
            write(folder/'meta.json',meta)
            result=None if alone else audit(folder)
            if result: write(folder/'audit.json',result)
            if restarting:
                restart_meta=json.loads((folder/'restart'/'observed.json').read_text())
                restart_meta.update(timing=timing,mapping=MAPS[engine],uart_pin=UART_PINS[engine],frames=frames,policy='cycle')
                write(folder/'restart'/'meta.json',restart_meta)
                restart_result=audit(folder/'restart');write(folder/'restart'/'audit.json',restart_result)
                report.setdefault('restart_audits',[]).append(dict(name=name,passed=restart_result['passed'],
                      first_word=restart_result['metrics']['transactions'][0].get('observed_word')))
                if not restart_result['passed']: raise AssertionError('restart audit failed: '+name)
            record=dict(name=name,command=list(map(str,cmd)),audit=result,trace_sha256=sha(folder/'trace.csv'))
            report['simulations'].append(record);write(out/'result.json',report)
            return folder,result
        engines=(0,) if args.quick else (0,1)
        phases=(1,) if args.quick else timing['phase_offsets_ns']
        for engine in engines:
            for phase in phases:
                specs=[('cycle','transport'),('hold_last','exhaustion'),('arbitrary','exhaustion')]
                specs += [('cycle','watchdog-'+str(n)) for n in ((8,) if args.quick else (0,8,31,32))]
                for image,suite in specs:
                    name=f'e{engine}-p{phase}-{image}-{suite}'
                    print(name,flush=True)
                    folder,result=run(name,engine,phase,image,suite)
                    ref,_=run(name+'-isolated',engine,phase,image,suite,True)
                    compare=compare_uart([ref,folder])
                    # Existing independent decoder operates in nanoseconds (6400ns).
                    compare['metrics']['period_core_clocks']=timing['uart_period_clocks']
                    compare['metrics']['period_ns']=6400
                    write(folder/'uart.json',compare)
                    report['comparisons'].append(dict(name=name,passed=compare['passed'],frames=compare['metrics']['runs'][1]['decoded']['frame_count']))
                    write(out/'result.json',report)
                    if not result['passed'] or not compare['passed']: raise AssertionError('audit failed: '+name)
        for image in ('no_advance','advance_abort','wrong_data','advance_extra','no_watchdog'):
            suite='watchdog-8' if image=='no_watchdog' else 'transport'
            code='watchdog_inventory' if image=='no_watchdog' else 'reply_bit'
            folder,result=run('control-'+image,0,1,image,suite)
            rejected=not result['passed'] and code in result['failure_counts']
            report['controls'].append(dict(image=image,rejected=rejected,errors=result['failure_counts']))
            if not rejected: raise AssertionError('mutation control accepted: '+image)
        report['status']='passed'
    except Exception as error:
        report['status']='failed';report['error']=str(error);raise
    finally: write(out/'result.json',report)
    print(json.dumps(dict(status=report['status'],simulations=len(report['simulations']),program_words=report['program_words'])))

if __name__=='__main__': main()
