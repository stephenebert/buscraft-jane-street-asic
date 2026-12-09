# SPDX-License-Identifier: Apache-2.0
"""Run in the pinned reviewer runtime; never connects to a physical device."""
import argparse,hashlib,json,os,shutil,subprocess,sys,xml.etree.ElementTree as ET
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);parser.add_argument('--hardware-profile',choices=('legacy-v1','flex-v2','flex-v3'),default='legacy-v1');parser.add_argument('--engine',type=int,choices=(0,1),default=0);parser.add_argument('--sdk-dir',type=Path,default=ROOT/'build/asic-board-loader-sdk');args=parser.parse_args()
    if args.hardware_profile=='legacy-v1' and args.engine!=0:parser.error('legacy-v1 has only engine 0')
    from tools.hardware_profile import profile
    config=profile(args.hardware_profile,args.engine)
    rtl=tuple(config['rtl_sources'])+('experiments/asic_board_loader/tb.v',)
    output=args.output.resolve();output.mkdir(parents=True,exist_ok=False)
    sdk=args.sdk_dir.resolve()
    micro=sdk/'microcotb-81f249849ba6cdbdfa5a54afd727cd7cd8fe7921/src'
    assert micro.is_dir(), 'Run prepare_sdk.py before the RTL experiment'
    from experiments.asic_board_loader.test_source_contract import check as source_contract
    (output/'source-contract.json').write_text(json.dumps(source_contract(sdk),indent=2)+'\n')
    paths=sorted(list((ROOT/'demo/asic-bringup').glob('*.py'))+list((ROOT/'experiments/asic_board_loader').glob('*.py'))+
      [ROOT/p for p in ('demo/asic-startup/startup.py','tools/hardware_profile.py','experiments/flexibility/host.py','experiments/pin_routing/host.py')+rtl])
    paths += sorted(micro.rglob('*.py')) + [micro.parent/'LICENSE']
    hashes={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    for path in paths:
        destination=output/'source'/path.relative_to(ROOT);destination.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,destination)
    (output/'sources.json').write_text(json.dumps(hashes,indent=2)+'\n')
    make=output/'Makefile';make.write_text('\n'.join(['SIM = icarus','TOPLEVEL_LANG = verilog','TOPLEVEL = tb',
      'COCOTB_TEST_MODULES = experiments.asic_board_loader.bench','COMPILE_ARGS += -g2012 -DDESIGN_TOP='+config['top'],
      'VERILOG_SOURCES = '+' '.join(str(ROOT/p) for p in rtl),
      'include $(shell cocotb-config --makefiles)/Makefile.sim','']))
    command=['make','-C',str(output),'sim','PYTHON='+sys.executable,'SIM_BUILD='+str(output/'sim_build'),
      'COCOTB_RESULTS_FILE='+str(output/'results.xml'),'CMD=/opt/oss-cad-suite/bin/iverilog','ICARUS_BIN_DIR=/opt/reviewer/icarus-bin']
    env=dict(os.environ,PYTHONPATH=str(ROOT)+':'+str(micro),BOARD_OUTPUT=str(output),BOARD_PROFILE=args.hardware_profile,BOARD_ENGINE=str(args.engine),COCOTB_RANDOM_SEED='20261005')
    with (output/'simulation.log').open('w') as log: result=subprocess.run(command,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=120)
    unchanged=all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==v for p,v in hashes.items())
    tests=list(ET.parse(output/'results.xml').iter('testcase')) if (output/'results.xml').exists() else []
    passed=result.returncode==0 and len(tests)==1 and all(tests[0].find(tag) is None for tag in ('failure','error','skipped'))
    receipt=dict(hardware_profile=args.hardware_profile,engine=args.engine,status='passed' if passed and unchanged else 'failed',command=command,exit=result.returncode,sources_unchanged=unchanged)
    (output/'execution.json').write_text(json.dumps(receipt,indent=2)+'\n');print(json.dumps(receipt))
    if receipt['status']!='passed':raise SystemExit(1)
if __name__=='__main__':main()
