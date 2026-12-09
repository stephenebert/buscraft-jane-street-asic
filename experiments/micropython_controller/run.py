# SPDX-License-Identifier: Apache-2.0
"""Run real MicroPython or CPython controller code against a public-pin RTL facade."""
import argparse, hashlib, json, os, shutil, signal, subprocess, sys
from pathlib import Path
import xml.etree.ElementTree as ET
ROOT=Path(__file__).resolve().parents[2]
from experiments.continuous_board.clock_contract import DEFAULT,NAMES,expected
from experiments.micropython_controller.rtl import FINAL_RTL, TESTBENCH

def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def simulate(command, env, log, timeout_seconds):
    """Keep make, Icarus and the socket client within one wall-time limit."""
    with subprocess.Popen(command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                          start_new_session=True) as process:
        try:
            return process.wait(timeout=timeout_seconds), False
        except (subprocess.TimeoutExpired, KeyboardInterrupt) as error:
            try:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
                # A make process can exit before a descendant finishes.
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            if isinstance(error, KeyboardInterrupt):
                raise
            print('Simulation exceeded the wall-time limit of %s seconds' % timeout_seconds,
                  file=log, flush=True)
            return 124, True

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--runtime',required=True)
    parser.add_argument('--heap',default='256K')
    parser.add_argument('--clock-profile',choices=NAMES,default=DEFAULT)
    parser.add_argument('--timeout-seconds', type=int, default=1800,
                        help='simulation wall-time limit in seconds (default: 1800)')
    args=parser.parse_args()
    if args.timeout_seconds <= 0:
        parser.error('--timeout-seconds must be positive')
    clock=expected(args.clock_profile)
    rtl = [*FINAL_RTL, TESTBENCH]
    for path, expected_hash in FINAL_RTL.items():
        if digest(ROOT/path) != expected_hash:
            raise SystemExit('controller fixture requires the final 8x4 RTL: '+path)
    out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
    from experiments.transaction_lifetime.program import firmware
    from experiments.max31855.program import assembled_program
    from tools.uart_program import uart_program
    recipe=dict(id='physical',address=32,pointer=14,data_byte=1,fall_in_byte=3,output_pin=2,output_level=1)
    uart=list(uart_program(b'BC',clock['peer_uart_period_clocks'],'flex-v3'));uart[-1]=0x3001
    sensors=[]
    for name,raw in [('room',0x01941400),('open',0x01951401)]:
        words=list(assembled_program(raw).words)
        sensors.append(dict(name=name,raw_word=raw,words=words,program_sha256=hashlib.sha256(bytes(x for w in words for x in (w>>8,w&255))).hexdigest()))
    payload=dict(clock_profile=args.clock_profile,peer_uart_period_clocks=clock['peer_uart_period_clocks'],mcp_words=list(firmware(recipe).words),uart_words=uart,sensors=sensors)
    (out/'payload.json').write_text(json.dumps(payload,indent=2)+'\n')
    paths=[ROOT/'demo/asic-startup/startup.py']+list((ROOT/'demo/asic-bringup').glob('*.py'))
    paths+=list((ROOT/'experiments/micropython_controller').glob('*.py'))+[ROOT/'experiments/micropython_controller/plan.json',ROOT/'experiments/micropython_controller/clock-plan.json']
    paths+=[ROOT/p for p in ('experiments/asic_board_loader/flex_audit.py','experiments/transaction_lifetime/program.py','experiments/robust_trigger/program.py','experiments/max31855/program.py','tools/uart_program.py','tools/protocol_program.py','tools/hardware_profile.py')]
    paths += [ROOT/'experiments/continuous_board/clock_contract.py'] + [ROOT/p for p in rtl]
    hashes={str(p.relative_to(ROOT)):digest(p) for p in paths}
    for path in paths:
        dest=out/'source'/path.relative_to(ROOT);dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,dest)
    (out/'sources.json').write_text(json.dumps(hashes,indent=2)+'\n')
    runtime=Path(args.runtime).resolve()
    client=[str(runtime)]
    if 'micropython' in runtime.name:client+=['-X','heapsize='+args.heap]
    client+=[str(ROOT/'experiments/micropython_controller/client.py')]
    (out/'Makefile').write_text('\n'.join(['SIM = icarus','TOPLEVEL_LANG = verilog','TOPLEVEL = tb','COCOTB_TEST_MODULES = experiments.micropython_controller.bench','COMPILE_ARGS += -g2012 -DDESIGN_TOP=tt_um_stephen_ebert_flex -DBOARD_HALF_PERIOD_NS='+str(clock['core_period_ps']/2000), 'VERILOG_SOURCES = '+' '.join(str(ROOT/p) for p in rtl),'include $(shell cocotb-config --makefiles)/Makefile.sim','']))
    command=['make','-C',str(out),'sim','PYTHON='+sys.executable,'SIM_BUILD='+str(out/'sim_build'),'COCOTB_RESULTS_FILE='+str(out/'results.xml')]
    # The reviewed image wraps vvp to use the invoking Python environment.
    # A normal installation can use its PATH or specify its own Icarus tools.
    compiler=os.environ.get('IVERILOG')
    simulator_dir=os.environ.get('ICARUS_BIN_DIR')
    if not compiler and Path('/opt/oss-cad-suite/bin/iverilog').is_file():
        compiler='/opt/oss-cad-suite/bin/iverilog'
    if not simulator_dir and Path('/opt/reviewer/icarus-bin/vvp').is_file():
        simulator_dir='/opt/reviewer/icarus-bin'
    if compiler:command.append('CMD='+compiler)
    if simulator_dir:command.append('ICARUS_BIN_DIR='+simulator_dir)
    env=dict(os.environ,PYTHONPATH=str(ROOT),BOARD_OUTPUT=str(out),BOARD_PROFILE='flex-v3',BOARD_ENGINE='0',BOARD_CLOCK_PROFILE=args.clock_profile,CLIENT_COMMAND=json.dumps(client),PAYLOAD=str(out/'payload.json'),COCOTB_RANDOM_SEED='20261017')
    with (out/'simulation.log').open('w') as log:
        exit_code, timed_out = simulate(command, env, log, args.timeout_seconds)
    unchanged=all(digest(ROOT/p)==h for p,h in hashes.items())
    tests=list(ET.parse(out/'results.xml').iter('testcase')) if not timed_out and (out/'results.xml').exists() else []
    passed=exit_code==0 and len(tests)==1 and all(tests[0].find(k) is None for k in ('failure','error','skipped')) and unchanged
    report=dict(rtl_revision='final-8x4-build-4',clock_profile=args.clock_profile,frequency_hz=clock['frequency_hz'],core_period_ps=clock['core_period_ps'],compiled_rtl_sources=rtl,status='passed' if passed else 'failed',exit=exit_code,timed_out=timed_out,timeout_seconds=args.timeout_seconds,sources_unchanged=unchanged,runtime=str(runtime),runtime_sha256=digest(runtime),client_command=client,heap=args.heap,command=command,plan_sha256=digest(ROOT/'experiments/micropython_controller/plan.json'),clock_plan_sha256=digest(ROOT/'experiments/micropython_controller/clock-plan.json'))
    (out/'execution.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
    if not passed:raise SystemExit(1)
if __name__=='__main__':main()
