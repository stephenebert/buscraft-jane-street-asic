#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run a bounded board-delay sensitivity experiment inside the local runtime."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.transaction_lifetime.program import firmware
from experiments.robust_trigger.run import OURS_HOST, load_lines
from experiments.repair_routed.audit import physical_binding, PHYSICAL

HERE = Path(__file__).resolve().parent
FIELDS = ('t_ps drive sda_asic scl_asic sda_mcp scl_mcp event gpio_recognized '
          'ui_in uio_in uo_out uio_out uio_oe rst_n ena host').split()


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


class Bus:
    """Digital low/release intentions; RC recognition belongs to the Verilog."""
    def __init__(self, plan, phase):
        self.plan = plan
        self.t = 20_000_000 + phase
        self.sda = self.scl = 1
        self.events = [[0, 3]]

    def set(self, sda=None, scl=None):
        if sda is not None: self.sda = sda
        if scl is not None: self.scl = scl
        value = self.sda | self.scl << 1
        if value != self.events[-1][1]: self.events.append([self.t, value])

    def wait(self, delay):
        self.t += delay

    def start(self):
        if not self.scl:
            self.wait(self.plan['controller_data_delay_ps']); self.set(sda=1)
            self.wait(self.plan['bit_half_ps'] - self.plan['controller_data_delay_ps'])
            self.set(scl=1); self.wait(self.plan['framing_guard_ps'])
        self.set(sda=0); self.wait(self.plan['framing_guard_ps']); self.set(scl=0)

    def bit(self, value, target=False):
        delay = self.plan['target_data_delay_ps' if target else 'controller_data_delay_ps']
        self.wait(delay); self.set(sda=value)
        self.wait(self.plan['bit_half_ps'] - delay); self.set(scl=1)
        self.wait(self.plan['bit_half_ps']); self.set(scl=0)

    def byte(self, value, ack=0, target=False):
        for bit in range(7, -1, -1): self.bit(value >> bit & 1, target)
        self.bit(ack, not target)

    def stop(self):
        delay = self.plan['controller_data_delay_ps']
        self.wait(delay); self.set(sda=0)
        self.wait(self.plan['bit_half_ps'] - delay); self.set(scl=1)
        self.wait(self.plan['framing_guard_ps']); self.set(sda=1)
        self.wait(self.plan['framing_guard_ps'])

    def read(self, address=32, pointer=14, size=2):
        self.start(); self.byte(address << 1); self.byte(pointer)
        self.start(); self.byte(address << 1 | 1)
        for index in range(size): self.byte(0, int(index == size-1), True)
        self.stop()


def stimulus(plan, history, phase):
    bus = Bus(plan, phase)
    if history == 'target': bus.read()
    elif history == 'wrong_address': bus.read(address=34)
    elif history == 'wrong_pointer': bus.read(pointer=15)
    elif history == 'pointer_nack':
        bus.start(); bus.byte(64); bus.byte(14, 1); bus.stop()
    elif history == 'short_read': bus.read(size=1)
    elif history == 'short_then_target': bus.read(size=1); bus.read()
    elif history == 'other_then_target': bus.read(address=34); bus.read()
    else: raise ValueError(history)
    bus.wait(30_000_000)
    return dict(id=history+'-p'+str(phase), history=history, phase_ps=phase,
                events=bus.events, duration_ps=bus.t)


def delays(profile):
    result = {}
    for pin in ('sda','scl'):
        rc_ps = profile['resistance_ohm'] * profile[pin+'_pf']
        result[pin] = dict(
            asic_rise_ps=math.ceil(-math.log(1-profile['asic_threshold'])*rc_ps)+profile['asic_input_ps'],
            asic_fall_ps=profile['fall_ps']+profile['asic_input_ps'],
            mcp_rise_ps=math.ceil(-math.log(.2)*rc_ps),
            mcp_fall_ps=profile['fall_ps'])
    return result


def bench(plan, profile, cases, words, directory):
    d = delays(profile)
    gpio = profile['output_ps'] + plan['mcp_gpio_delay_ps']
    pre = '''// SPDX-License-Identifier: Apache-2.0
`timescale 1ps/1ps
module bench;
reg clk=0,rst_n=0,ena=1;reg[7:0]ui_in=0;wire[7:0]uio_in;
wire[7:0]uo_out,uio_out,uio_oe;reg[2:0]host_bits=0;
reg[3:0]stimulus_drive=11;
wire sda_asic,scl_asic,sda_mcp,scl_mcp;
wire event_pin=uio_oe[6] & uio_out[6];wire gpio_recognized;
assign #(GPIO_DELAY,GPIO_DELAY) gpio_recognized=event_pin;
assign #(SDA_AR,SDA_AF) sda_asic=stimulus_drive[0];
assign #(SCL_AR,SCL_AF) scl_asic=stimulus_drive[1];
assign #(SDA_MR,SDA_MF) sda_mcp=stimulus_drive[0];
assign #(SCL_MR,SCL_MF) scl_mcp=stimulus_drive[1];
assign uio_in={1'b1,event_pin,scl_asic,sda_asic,1'b0,host_bits};
tt_um_stephen_ebert_protocol dut(.*);
always #25000 clk=~clk;
reg record=0;integer fd,cycles,i;time epoch;reg[95:0]last_row;
wire[95:0]row={stimulus_drive,sda_asic,scl_asic,sda_mcp,scl_mcp,event_pin,gpio_recognized,
 ui_in,uio_in,uo_out,uio_out,uio_oe,rst_n,ena,host_bits};
task sample;begin
 if(record && row!==last_row)begin
 $fdisplay(fd,"%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d",
 $time-epoch,stimulus_drive,sda_asic,scl_asic,sda_mcp,scl_mcp,event_pin,gpio_recognized,
 ui_in,uio_in,uo_out,uio_out,uio_oe,rst_n,ena,host_bits);last_row=row;end
end endtask
always @(row)begin #1;sample;end
initial begin #2000000000000;$fatal(1,"global timeout");end
'''
    for key, value in {'GPIO_DELAY':gpio,'SDA_AR':d['sda']['asic_rise_ps'],
        'SDA_AF':d['sda']['asic_fall_ps'],'SCL_AR':d['scl']['asic_rise_ps'],
        'SCL_AF':d['scl']['asic_fall_ps'],'SDA_MR':d['sda']['mcp_rise_ps'],
        'SDA_MF':d['sda']['mcp_fall_ps'],'SCL_MR':d['scl']['mcp_rise_ps'],
        'SCL_MF':d['scl']['mcp_fall_ps']}.items(): pre=pre.replace(key,str(value))
    lines=[pre,OURS_HOST,'initial begin']
    for case in cases:
        loader=load_lines('ours','user',dict(engines=[dict(words=words)]))
        lines += [x.replace('/work/programs/', str(directory/'programs')+'/') for x in loader]
        lines += [f'fd=$fopen("{directory}/raw/{case["id"]}.csv","w");if(fd==0)$fatal(1,"open failed");',
                  "epoch=$time;last_row=~96'b0;record=1;sample;"]
        previous=0
        for t, value in case['events'][1:]:
            lines.append(f'#{t-previous} stimulus_drive={value|8};');previous=t
        lines += [f'#{case["duration_ps"]-previous};#2;last_row=~96\'b0;sample;record=0;$fclose(fd);',
                  f'$display("CASE_COMPLETE {case["id"]}");']
    return '\n'.join(lines+['$display("MATRIX_COMPLETE");$finish;end','endmodule'])+'\n'


def run(output):
    output=Path(output).resolve();output.mkdir(parents=True,exist_ok=False)
    plan=json.loads((HERE/'plan.json').read_text())
    assert sha(HERE/'plan.json') == json.loads((HERE/'plan-freeze.json').read_text())['plan_sha256']
    binding=physical_binding(ROOT/'experiments/repair_routed/physical_inputs',ROOT)
    names=[str(p.relative_to(ROOT)) for p in HERE.glob('*') if p.is_file()]
    names += ['src/project.v','src/programmable_output.v','experiments/transaction_lifetime/program.py',
              'experiments/robust_trigger/program.py','tools/protocol_program.py',
              'experiments/robust_trigger/run.py','experiments/robust_trigger/audit.py',
              'experiments/repair_routed/audit.py','LICENSE']
    names += [x['path'] for x in binding['inputs']]
    manifest={}
    for name in sorted(set(names)):
        dest=output/'source'/name;dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(ROOT/name,dest);manifest[name]=sha(dest)
    save(output/'source-manifest.json',manifest);save(output/'physical-binding.json',binding)
    physical=output/'physical';physical.mkdir()
    for name in set(PHYSICAL)|{'LICENSE-IHP','manifest.json'}:
        shutil.copy2(ROOT/'experiments/repair_routed/physical_inputs'/name,physical/name)
    words=list(firmware(plan['recipe']).words);assert len(words)==64
    save(output/'program.json',dict(words=words))
    cases=[stimulus(plan,h,p) for h in plan['histories'] for p in plan['phases_ps']]
    save(output/'stimuli.json',cases)
    def execute_pair(profile, implementation):
        receipts=[]
        directory=output/(profile['id']+'-'+implementation)
        (directory/'raw').mkdir(parents=True);(directory/'programs').mkdir()
        (directory/'programs/user-0.hex').write_text(''.join(f'{w:04x}\n' for w in words))
        (directory/'bench.v').write_text(bench(plan,profile,cases,words,directory))
        if implementation=='rtl':
            files=[output/'source/src/project.v',output/'source/src/programmable_output.v'];flags=[]
        else:
            files=[physical/n for n in ('sg13cmos5l_stdcell.v','sg13cmos5l_udp.v','sg13cmos5l_io.v','netlist.v')]
            flags=['-DFUNCTIONAL','-DSIM']
        commands=[['/opt/oss-cad-suite/bin/iverilog','-g2012',*flags,'-s','bench','-o',str(directory/'sim.vvp'),str(directory/'bench.v'),*map(str,files)],
                  ['/opt/oss-cad-suite/bin/vvp',str(directory/'sim.vvp')]]
        save(directory/'commands.json',commands)
        for command,leaf in zip(commands,('compile.log','simulation.log')):
            start=time.monotonic()
            with (directory/leaf).open('x') as log:
                result=subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,timeout=600)
            receipts.append(dict(profile=profile['id'],implementation=implementation,command=command,
                                 returncode=result.returncode,seconds=time.monotonic()-start,log_sha256=sha(directory/leaf)))
            save(directory/'executions.json',receipts)
            if result.returncode: raise RuntimeError(str(directory/leaf))
        assert 'MATRIX_COMPLETE' in (directory/'simulation.log').read_text()
        print(profile['id'],implementation,'executed',len(cases),'histories',flush=True)
        return receipts
    receipts=[]
    with ThreadPoolExecutor(max_workers=3) as pool:
        pending=[pool.submit(execute_pair,profile,implementation) for profile in plan['profiles'] for implementation in plan['implementations']]
        for item in as_completed(pending):
            receipts.extend(item.result());save(output/'executions.json',receipts)
    assert all(sha(ROOT/p)==h for p,h in manifest.items()), 'source changed during run'
    save(output/'execution-summary.json',dict(status='executed',cases=len(cases)*len(plan['profiles'])*2,sources_unchanged=True))


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    run(parser.parse_args().output)
