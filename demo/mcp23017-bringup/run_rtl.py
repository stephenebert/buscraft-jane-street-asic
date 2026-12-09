#!/usr/bin/env python3
"""Compile shared portable MCU C and exercise the actual public FPGA wrapper.

Source snapshots and generated Linux excerpts are local/offline. No board,
RP2040 instruction timing, analog PLL/pads, or physical timing qualification.
"""
import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1]
LOCAL=('run_rtl.py','host.c','host.h','effect_session.c','effect_session.h','generate_program.py','rtl_bridge.c','test_host_rtl.py','controller_linux.c','controller_linux.h','controller_generate.py','controller_bringup_main.c')
OTHER=('experiments/mcp23017_effect_firmware.py','experiments/mcp23017_debugfs_source.py','experiments/mcp23x17_source.py','tools/protocol_program.py','tools/uart_program.py','src/project.v','src/programmable_output.v','test/test_eeprom_breakpoint.py','test/test_programmable_output.py','fpga/ulx3s-mcp/ulx3s_mcp_io.v','fpga/ulx3s-mcp/tb_mcp_wrapper.v')
INPUTS=[HERE/p for p in LOCAL]+[ROOT/p for p in OTHER]
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p,v):p.write_text(json.dumps(v,indent=2)+'\n')
def main():
 if not __debug__ or os.environ.get('PYTHONOPTIMIZE'):
  raise ValueError('Python optimization is forbidden: test assertions must remain enabled')
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);p.add_argument('--preparation',action='store_true')
 p.add_argument('--source-dir',type=Path,default=ROOT/'build/auto-regression-sources');p.add_argument('--license',type=Path,default=ROOT/'build/application-search-20261002/Linux-GPL-2.0.txt')
 p.add_argument('--icarus-bin',type=Path,default=ROOT/'build/tools/oss-cad-suite/libexec')
 a=p.parse_args();out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
 before={str(path.relative_to(ROOT)):sha(path) for path in INPUTS}
 head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
 if not a.preparation:
  for name,digest in before.items():
   raw=subprocess.check_output(['git','show',head+':'+name],cwd=ROOT)
   assert hashlib.sha256(raw).hexdigest()==digest,'Uncommitted input: '+name
 for name in before:
  dest=out/'source'/name;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes((ROOT/name).read_bytes())
 report=dict(schema='mcp23017-portable-board-host-rtl-v1',status='incomplete',source_commit=head,source_sha256=before,exploratory=a.preparation,
  scope=__doc__,cocotb=importlib.metadata.version('cocotb'),python=sys.version,
  timing=dict(core_hz=20000000,controller_half_cycles=100,controller_sda_hold_cycles=7,controller_io_budget_us=13000,controller_case_budget_us=14000,controller_abort="physical_NACK_or_deadline_not_host_reset",inter_transfer_gap_cycles=2000,capture_hz=20000000,capture_samples_per_word=16,recorder_hz=10000000,
   host_gpio_write_cost_cycles=1,host_read_cost_cycles=0,host_word_cost_cycles=0,slow_gpio_write_cost_cycles=20,slow_word_cost_cycles=4,
   model_hold_cycles=8192,launch_guard_cycles=2400,host_stage_deadline_us=10000,watchdog_cycles=262144,physical_timing_verified=False))
 save(out/'report.json',report);commands=[]
 def run(label,cmd,env=None):
  commands.append(cmd);save(out/'commands.json',commands)
  with (out/(label+'.log')).open('w') as f:r=subprocess.run(cmd,cwd=ROOT,env=env,stdout=f,stderr=subprocess.STDOUT,timeout=600)
  if r.returncode:
   report.update(status='failed',failure_stage=label,returncode=r.returncode);save(out/'report.json',report)
   raise RuntimeError(label+' failed: '+str(out/(label+'.log')))
 run('generate',[sys.executable,str(HERE/'generate_program.py'),str(out/'mcp23017_program.h')])
 run('controller_generate',[sys.executable,str(HERE/'controller_generate.py'),'--source-dir',str(a.source_dir),'--license',str(a.license),'--output',str(out/'controller-source')])
 cc=shutil.which('cc');assert cc
 report['tools']={}
 for name,path in (('cc',Path(cc)),('iverilog',ROOT/'build/tools/oss-cad-suite/bin/iverilog'),('vvp',a.icarus_bin/'vvp')):
  result=subprocess.run([str(path),'--version' if name=='cc' else '-V'],capture_output=True,text=True,timeout=15,check=True)
  report['tools'][name]=dict(path=str(path),sha256=sha(path),version=result.stdout+result.stderr)
 save(out/'report.json',report)
 run('native_compile',[cc,'-std=c11','-O2','-Wall','-Wextra','-Werror','-fPIC','-shared','-I'+str(HERE),'-I'+str(out),'-I'+str(out/'controller-source')]+[str(HERE/n) for n in ('effect_session.c','host.c','controller_linux.c','rtl_bridge.c')]+['-o',str(out/'libmcp_host.so')])
 make=out/'Makefile';make.write_text('\n'.join(['SIM=icarus','TOPLEVEL_LANG=verilog','TOPLEVEL=tb_mcp_wrapper','COCOTB_TEST_MODULES=test_host_rtl',
  'VERILOG_SOURCES='+' '.join(str(ROOT/n) for n in ('src/programmable_output.v','src/project.v','fpga/ulx3s-mcp/ulx3s_mcp_io.v','fpga/ulx3s-mcp/tb_mcp_wrapper.v')),
  'COMPILE_ARGS += -g2012','include $(shell cocotb-config --makefiles)/Makefile.sim','']))
 env=os.environ.copy()
 for k in ('COCOTB_TESTCASE','TESTCASE','COCOTB_TEST_FILTER','GATES','PYTHONHOME','VERILOG_SOURCES','SIM_BUILD','COCOTB_RESULTS_FILE','COCOTB_TEST_MODULES','MODULE','TOPLEVEL','SIM'):env.pop(k,None)
 env['PATH']=str(Path(sys.executable).parent)+os.pathsep+env.get('PATH','');env['PYTHONPATH']=os.pathsep.join(map(str,(HERE,ROOT,ROOT/'test')))
 env['MCP_HOST_LIBRARY']=str(out/'libmcp_host.so');env['MCP_HOST_OUTPUT']=str(out);env['COCOTB_RANDOM_SEED']='20261002';env['PYTHONUNBUFFERED']='1'
 suite=ROOT/'build/tools/oss-cad-suite';xml=out/'results.xml';start=time.monotonic()
 run('simulation',['make','-C',str(out),'-f',str(make),'sim','PYTHON='+sys.executable,'COCOTB_RESULTS_FILE='+str(xml),'SIM_BUILD='+str(out/'sim_build'),'CMD='+str(suite/'bin/iverilog'),'ICARUS_BIN_DIR='+str(a.icarus_bin)],env)
 tests=list(ET.parse(xml).iter('testcase'));assert len(tests)==1 and not any(tests[0].find(t) is not None for t in ('failure','error','skipped'))
 metrics=json.loads((out/'metrics.json').read_text());assert metrics['status']=='passed' and len(metrics['cases'])==18 and all(c['passed'] for c in metrics['cases'])
 expected={'old_clear_paired','old_clear_single','old_preserve_paired','old_preserve_single','fixed_clear_paired','fixed_clear_single','fixed_preserve_paired','fixed_preserve_single','stale_paired','stale_single','capture_loss','ack_timeout','stopped_host','slower_hal','no_event','no_dump','old_no_event','fixed_no_dump'}
 assert {c['id'] for c in metrics['cases']}==expected
 assert len(metrics['comparisons'])==4 and all(c['controller_wire_and_irq_equal'] for c in metrics['comparisons'])
 assert before=={str(path.relative_to(ROOT)):sha(path) for path in INPUTS},'Inputs changed while running'
 report.update(status='passed',elapsed_seconds=time.monotonic()-start,metrics=metrics,artifact_sha256={str(f.relative_to(out)):sha(f) for f in out.rglob('*') if f.is_file() and f.name!='report.json'})
 save(out/'report.json',report);print('PASS MCP23017 portable C / board wrapper:',out/'report.json',flush=True)
if __name__=='__main__':main()
