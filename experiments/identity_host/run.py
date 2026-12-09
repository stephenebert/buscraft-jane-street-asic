#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise the actual opt-in host against public candidate and old RTL ports."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import select
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
BASE = '9c9ca33e41893ab51810c647d0118c54be37b3cf'
sys.path.insert(0, str(ROOT / 'demo/asic-bringup'))
sys.path.insert(0, str(ROOT))
from tools.reproduction_inputs import baseline_rtl, executable
from diagnostic_host import Link
from flex_host import HostError, CommandRejected
from tools.diagnostic_upload import upload_verified_program
from tools.protocol_program import Assembler, acc_load, halt


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class RTL:
    def __init__(self, vvp, binary, output):
        self.process = subprocess.Popen([str(vvp), str(binary), '+TRACE=' + str(output / 'pins.csv')],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        text=True, bufsize=1)
        self.log = (output / 'transport.jsonl').open('w')
        self.lines = []
        if self.line() != 'READY':raise RuntimeError('simulator did not become ready')

    def line(self):
        if not select.select([self.process.stdout], [], [], 30)[0]:
            raise TimeoutError('simulator response timeout')
        line = self.process.stdout.readline().strip(); self.lines.append(line)
        return line

    def call(self, op, value=0):
        self.process.stdin.write('%d %d\n' % (op, value)); self.process.stdin.flush()
        line = self.line()
        self.log.write(json.dumps([op, value, line]) + '\n')
        if op == 4:
            if line != 'BYE':raise RuntimeError(line)
            return
        fields = line.split()
        if len(fields) != 4 or fields[0] != 'RESP':raise RuntimeError(line)
        return tuple(map(int, fields[1:]))

    def close(self):
        with self.process:  # Close the owned pipes and reap the simulator on every exit.
            try:
                if self.process.poll() is None:
                    self.call(4)
                if self.process.wait(timeout=5):
                    raise RuntimeError('simulator exit %d' % self.process.returncode)
            finally:
                if self.process.poll() is None:
                    self.process.kill()
                self.log.close()


def execute(vvp, binary, output, old=False):
    if sys.flags.optimize:
        raise RuntimeError('Python optimization is forbidden: host evidence requires assertions')
    output.mkdir()
    rtl = RTL(vvp,binary,output)
    link = Link(lambda v:rtl.call(0,v), lambda:rtl.call(2)[0], lambda n:rtl.call(1,n))
    cases=[]
    try:
        if old:
            try:link.engine(0).replace_verified([0])
            except CommandRejected:pass
            else:raise AssertionError('old circuit falsely identified')
            assert link.commands == 1, 'refusal must precede program modification'
            assert rtl.call(2)[2] == 0
            return {'status':'expected_refusal','commands':link.commands}
        for selected in (0,1):
            engine=link.engine(selected)
            identity=engine.identify()
            assert engine.read_instruction(0)=={'word':0,'valid':False}
            for words in ([0], [((i*197)^0xA55A)&65535 for i in range(53)],
                          [((i*449)^0x5AA5)&65535 for i in range(128)]):
                receipt=engine.replace_verified(words)
                assert receipt['slots_verified']==128 and receipt['words_verified']==len(words)
                assert not engine.status()['running']
                cases.append({'engine':selected,'kind':'verified-upload','words':len(words)})
            # Start only after a typed byte-operation program is read back.
            a=Assembler('flex-v3',instruction_set='byte-ops-v1');a.emit(acc_load(0xA5),halt())
            receipt=upload_verified_program(engine,a.finish(),hardware_instruction_set='byte-ops-v1')
            engine.start();rtl.call(1,8)
            assert engine.status()['done'] and not engine.status()['fault']
            engine.stop()
            cases.append({'engine':selected,'kind':'verified-byte-program-execution','receipt':receipt})
            for label,words in [('running',[0x3000]),('paused',[0xD000,0])]:
                engine.replace_verified(words);engine.start();rtl.call(1,8)
                state=engine.status();assert state['running'] and state['paused']==(label=='paused')
                before=link.commands
                try:engine.read_instruction(0)
                except CommandRejected:pass
                else:raise AssertionError('active instruction read accepted')
                assert link.commands==before
                engine.stop();cases.append({'engine':selected,'kind':label+'-refused'})
            engine._command(3,2)
            assert engine.read_instruction(0)=={'word':0,'valid':False}
            assert engine.read_instruction(127)=={'word':0,'valid':False}
            cases.append({'engine':selected,'kind':'clear-validity'})
        # Independent peer execution survives complete verified upload on selected engine.
        peer=link.engine(1);peer.replace_verified([0xB001,0x1001,0x3002]);peer.start();rtl.call(1,10)
        link.engine(0).replace_verified([0]*128)
        pins=rtl.call(2);assert pins[2]==0x10 and pins[1]&0x10
        assert peer.status()['running']
        cases.append({'kind':'peer-output-survives-full-verification'})
        return {'status':'passed','cases':cases,'commands':link.commands,'frames':link.frames,
                'scope':'Portable host through actual RTL public pins, no board facade or physical latency.'}
    finally:
        failed = sys.exc_info()[0] is not None
        try:
            rtl.close()
        except Exception as error:
            (output / 'cleanup-error.txt').write_text(repr(error) + '\n')
            if not failed:
                raise


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',required=True,type=Path)
    p.add_argument('--tools',type=Path,help='Optional directory containing iverilog and vvp')
    p.add_argument('--iverilog',default='iverilog');p.add_argument('--vvp',default='vvp')
    args=p.parse_args()
    if sys.flags.optimize:
        p.error('Python optimization is forbidden: host evidence requires assertions')
    compiler=executable(args.tools/'iverilog' if args.tools else args.iverilog)
    simulator=executable(args.tools/'vvp' if args.tools else args.vvp)
    baseline_inputs={name:baseline_rtl(ROOT,name) for name in ('flex_core.v','flex_loader.v','flex_top.v')}
    out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
    sources=out/'source';sources.mkdir()
    names=['src/flex_core.v','src/flex_loader.v','src/flex_top.v',
           'demo/asic-bringup/hardware_identity.py', 'demo/asic-bringup/diagnostic_host.py','demo/asic-bringup/routing_host.py',
           'demo/asic-bringup/flex_host.py','tools/diagnostic_upload.py','tools/program_upload.py',
           'tools/protocol_program.py','tools/hardware_profile.py','tools/reproduction_inputs.py',
           'experiments/identity_host/bridge.v','experiments/identity_host/run.py',
           'experiments/identity_host/test_host.py','experiments/identity_host/PLAN.md']
    hashes={n:sha(ROOT/n) for n in names}
    for n in names:
        dest=sources/n;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/n,dest)
    report={'schema':'buscraft-diagnostic-host-v1','status':'running','baseline':BASE,
            'sources':hashes,'tools':{str(path):sha(path) for path in (compiler,simulator)},
            'commands':[],'limits':['Functional 25 ns RTL only, without SDF, board SDK or silicon measurements.',
                                   'Simulated time advances on requested clocks; not upload-latency measurement.']}
    try:
        unit_log = ''
        unit_status = []
        for folder, pattern in (('experiments/identity_host', 'test_host.py'), ('test', 'test_program_upload.py')):
            command = [sys.executable, '-B', '-m', 'unittest', 'discover', '-s', folder, '-p', pattern, '-v']
            unit = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
            unit_log += unit.stdout + unit.stderr
            unit_status.append(unit.returncode)
            report['commands'].append({'command': command, 'exit_code': unit.returncode})
        (out / 'unit-tests.log').write_text(unit_log)
        counts = re.findall(r'Ran (\d+) tests', unit_log)
        if any(unit_status) or len(counts) != 2 or sum(map(int, counts)) != 21:
            raise RuntimeError('host unit tests failed or coverage changed')
        report['unit_tests'] = 21
        for name in ('candidate','baseline'):
            src=sources/'src'
            if name=='baseline':
                src=sources/'baseline';src.mkdir()
                for f in ('flex_core.v','flex_loader.v','flex_top.v'):
                    (src/f).write_bytes(baseline_inputs[f])
                report['baseline_sources'] = {f.name: sha(f) for f in src.iterdir()}
            binary=out/(name+'.vvp')
            command=[str(compiler),'-g2012','-s','identity_host_bridge','-o',str(binary),
                     *(str(src/f) for f in ('flex_core.v','flex_loader.v','flex_top.v')),
                     str(sources/'experiments/identity_host/bridge.v')]
            compiled=subprocess.run(command,capture_output=True,text=True)
            (out/(name+'-compile.log')).write_text(compiled.stdout+compiled.stderr)
            report['commands'].append({'command':command,'exit_code':compiled.returncode})
            if compiled.returncode:raise RuntimeError('compile failed')
            report[name]=execute(simulator,binary,out/name,old=name=='baseline')
        assert all(sha(ROOT/n)==h for n,h in hashes.items()),'source changed during run'
        report['status']='passed'
    except BaseException as e:
        report['status']='failed';report['error']=repr(e);raise
    finally:
        (out/'result.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'status':report['status'],'candidate_cases':len(report['candidate']['cases']),
                      'old_circuit':report['baseline']['status']}))


if __name__=='__main__':main()
