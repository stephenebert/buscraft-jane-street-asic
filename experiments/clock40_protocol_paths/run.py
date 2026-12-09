#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Additive public-pin SPI recovery and JTAG checks at an explicit clock."""
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.clock40_protocol_paths import firmware, observe

BASELINE = '39baefd6d366a2acd9d109141b951e8599530738'
CORE = 'ac574a7a398fe23e1d275e266706a111628ce7dc7665e4f739ff42d31acedb39'
FROZEN = {'src/flex_core.v':'8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4',
          'src/flex_loader.v':'0b34b801d3210a68643392accc79639e2faf9344462176c67f2308faefbd8325',
          'src/flex_top.v':'6906ac6fb0fbe0c8b65195696c17b34e1466e9298a302970d2ad0766a8258c46'}
require = observe.require


def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(path, value): Path(path).write_text(json.dumps(value, indent=2, sort_keys=True)+'\n')


def replace(text, old, new):
    require(text.count(old)==1, 'fixture derivation anchor differs: '+old)
    return text.replace(old,new,1)


def module(path, name):
    spec=importlib.util.spec_from_file_location(name,path)
    value=importlib.util.module_from_spec(spec);spec.loader.exec_module(value)
    return value


def invoke(command, folder, name, timeout=180):
    command=list(map(str,command))
    result=subprocess.run(command,cwd=folder,text=True,stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT,timeout=timeout)
    (folder/(name+'.log')).write_text(result.stdout)
    save(folder/(name+'.json'),dict(command=command,returncode=result.returncode,
                                  log_sha256=sha(folder/(name+'.log'))))
    require(result.returncode==0,'command failed: '+str(folder/(name+'.log')))


def clock_fixture(text, hz):
    text=replace(text,' always #25 clk=~clk;',
                 ' always #'+('25' if hz==20_000_000 else '12.5')+' clk=~clk;')
    text=replace(text,' reg trace_on=0;', ' reg trace_on=0;\n integer clock_fd;')
    text=replace(text,'trace_zero=$time;trace_on=1;',
        'clock_fd=$fopen({output_dir,"/clock.csv"},"w");$fdisplay(clock_fd,"time_ps");'
        'trace_zero=$time;trace_on=1;')
    text=replace(text,'endmodule',
        ' always @(posedge clk) if(trace_on)'
        ' $fdisplay(clock_fd,"%0.0f",($realtime-trace_zero)*1000.0);\nendmodule')
    return text


def spi_fixture(hz):
    text=clock_fixture((ROOT/'experiments/spi_recovery/testbench.v').read_text(),hz)
    return replace(text,'trace_end=$time-trace_zero;trace_on=0;',
                   'trace_end=$time-trace_zero;trace_on=0;$fclose(clock_fd);')


def jtag_fixture(hz):
    from experiments.application_jtag_paths.run import derive
    tap,text=derive((ROOT/'experiments/jtag_flex/tap.v').read_text(),
                    (ROOT/'experiments/jtag_flex/testbench.v').read_text())
    text=clock_fixture(text,hz)
    text=replace(text,' integer reset_clocks;', ' integer reset_clocks,alone,reference_end;')
    text=replace(text,'  peer=1-engine;base=engine*4;uart_pin=peer*4;',
        '  if(!$value$plusargs("ALONE=%d",alone))alone=0;\n'
        '  if(!$value$plusargs("REFERENCE_END=%d",reference_end))reference_end=0;\n'
        '  peer=1-engine;base=engine*4;uart_pin=peer*4;')
    text=replace(text,'  command(peer,3,1);command(engine,3,1);paused();',
        '  command(peer,3,1);\n'
        '  if(alone)begin\n'
        '   if(reference_end<=($time-trace_zero))$fatal(1,"bad reference duration");\n'
        '   #(reference_end-($time-trace_zero));\n'
        '  end else begin\n'
        '  command(engine,3,1);paused();')
    text=replace(text,'  ticks(3000);trace_on=0;$fclose(trace_fd);$fclose(rx_fd);',
        '  ticks('+str(3000*firmware.factor(hz))+');end\n'
        '  trace_on=0;\n'
        '  $fdisplay(trace_fd,"%0d,%02x,%02x,%02x,%02x",$time-trace_zero,po,oe,pi,uo);\n'
        '  $fclose(clock_fd);$fclose(trace_fd);$fclose(rx_fd);')
    return tap,text


def compile_fixture(args, folder, hz, protocol):
    fixture=folder/'fixture';fixture.mkdir()
    if protocol=='spi':
        text=spi_fixture(hz);extras=[];top='spi_recovery_tb'
    else:
        tap,text=jtag_fixture(hz)
        (fixture/'tap.v').write_text(tap);extras=[fixture/'tap.v'];top='jtag_flex_tb'
    (fixture/'testbench.v').write_text(text)
    invoke([args.iverilog,'-g2012','-s',top,'-o',folder/'test.vvp',
        ROOT/'src/flex_top.v',ROOT/'src/flex_loader.v',
        ROOT/'experiments/hardware_extension/rtl/flex_core.v',*extras,fixture/'testbench.v'],folder,'compile')
    save(folder/'fixture-sha256.json',{p.name:sha(p) for p in fixture.iterdir()})


def hexfile(path, words): Path(path).write_text(''.join('%04x\n'%w for w in words))


def make_plan(quick=False):
    return dict(schema='buscraft-clock40-protocol-plan-v1',engineering_only=quick,
        clocks_hz=[20_000_000,40_000_000],engines=[0] if quick else [0,1],
        spi=dict(command_values=list(range(256)),cases_per_busy_run=384,
            phases_ns={'20000000':[1],'40000000':[1] if quick else [1,13]},
            physical_sclk_half_ns=1600,watchdog_ns=3276800,
            reply_setup_hold_each_ns=50,deselection_release_bound_ns=800,
            uart_bit_ns=6400,negative='Removing CS polling must violate the same deselection bound.'),
        jtag=dict(initial_states={'20000000':[0],'40000000':[0] if quick else list(range(16))},
            positive_reset_clocks=5,negative_initial_state=11,negative_reset_clocks=4,
            uart_bit_ns=3200,negative='Four reset clocks from SHIFTIR must produce wrong IDCODE readback.'),
        hypotheses=['All normal cases retain their expected public-wire and application results.',
            'The project clock must have the selected cadence across the complete capture.',
            'Each peer UART output/enable trace must equal an isolated run over the same full interval.'])


def spi_run(args, output, hz, quick=False):
    from experiments.spi_recovery import run as historical
    audit=module(ROOT/'experiments/spi_recovery/audit.py','spi_observer_'+str(hz))
    folder=output/('spi-'+str(hz));folder.mkdir();compile_fixture(args,folder,hz,'spi')
    programs={'candidate':firmware.spi(hz),'uart':firmware.uart(hz,'spi')}
    programs['no_cs_checks']=[0x2000 if w>>12==12 and w>>6&3==3 and w>>8&1 else w
                              for w in programs['candidate']]
    for name,words in programs.items():hexfile(folder/(name+'.hex'),words)
    save(folder/'programs.json',{name:dict(words=words,sha256=sha(folder/(name+'.hex')))
                               for name,words in programs.items()})
    records=[]
    phases=(1,) if hz==20_000_000 or quick else (1,13)
    for engine in ((0,) if quick else (0,1)):
        for phase in phases:
            pair=[]
            for alone in (False,True):
                dest=folder/('e%d-p%d%s'%(engine,phase,'-isolated' if alone else ''));dest.mkdir()
                schedule=historical.schedule(engine,32,'full')
                spec=schedule.write(dest)
                # Preserve the original nanosecond stimulus, not its old cycle label.
                spec.update(clock_period_ns=10**9//hz,half_period_clocks=32*firmware.factor(hz),
                            stimulus_time_basis='unchanged physical nanoseconds from the 20 MHz plan')
                save(dest/'schedule.json',spec)
                command=[args.vvp,folder/'test.vvp',f'+OUT={dest}',f'+PROGRAM={folder/"candidate.hex"}',
                    f'+STIMULUS={dest/"stimulus.dat"}',f'+ENGINE={engine}',
                    f'+SPI_WORDS={len(programs["candidate"])}',f'+UART_WORDS={len(programs["uart"])}',
                    f'+ALONE={int(alone)}',f'+PHASE={phase}']
                invoke(command,dest,'simulation')
                meta=json.loads((dest/'observed.json').read_text())
                meta.update(spi_engine=engine,spi_mapping=historical.MAPS[engine],
                    uart_pin=historical.UART_PINS[engine],phase_ns=phase,alone=alone,
                    duration_ns=spec['duration_ns'],clock_hz=hz)
                save(dest/'meta.json',meta)
                measured=observe.clock_coverage(dest/'clock.csv',10**12//hz,0,meta['trace_end_ns']*1000)
                result=None if alone else audit.audit_run(dest)
                if result is not None:
                    require(result['passed'],str(result['failure_counts']))
                    require(result['case_count']==384,'SPI transaction coverage differs from plan')
                record=dict(folder=str(dest.relative_to(output)),clock=measured,audit=result,alone=alone)
                save(dest/'audit.json',record);records.append(record);pair.append(dest)
            comparison=audit.compare_uart(pair)
            require(comparison['passed'],str(comparison['issues']))
            # The inherited observer's ns bounds remain unchanged. Its old cycle
            # label is retained as provenance, not presented as the new clock.
            comparison['contract_reference_period_clocks']=comparison.pop('period_core_clocks')
            comparison.update(contract_reference_clock_hz=20_000_000,actual_clock_hz=hz,
                              actual_uart_period_clocks=128*firmware.factor(hz))
            save(pair[0]/'uart-comparison.json',comparison)
    # Deliberately broken CS polling must fail the same release bound.
    dest=folder/'no-cs-control';dest.mkdir();spec=historical.schedule(0,32,'abort-control').write(dest)
    spec.update(clock_period_ns=10**9//hz,half_period_clocks=32*firmware.factor(hz))
    save(dest/'schedule.json',spec)
    invoke([args.vvp,folder/'test.vvp',f'+OUT={dest}',f'+PROGRAM={folder/"no_cs_checks.hex"}',
        f'+STIMULUS={dest/"stimulus.dat"}','+ENGINE=0',f'+SPI_WORDS={len(programs["no_cs_checks"])}',
        f'+UART_WORDS={len(programs["uart"])}','+ALONE=0','+PHASE=1'],dest,'simulation')
    meta=json.loads((dest/'observed.json').read_text());meta.update(spi_engine=0,spi_mapping=historical.MAPS[0],
        uart_pin=historical.UART_PINS[0],duration_ns=spec['duration_ns'],phase_ns=1,alone=False,clock_hz=hz)
    save(dest/'meta.json',meta)
    control=audit.audit_run(dest);save(dest/'audit.json',control)
    require(not control['passed'] and control['failure_counts'].get('deselection_release_bound'),
            'broken CS polling was not rejected')
    result=dict(clock_hz=hz,runs=records,negative_control=control,
                preserved_contract=dict(spi_hz=312500,setup_hold_each_ns=50,release_bound_ns=800,
                    watchdog_ns=3276800,uart_baud=156250),
                note='Historical auditor evaluates preserved nanosecond limits; independent clock.csv proves actual cadence.')
    save(folder/'result.json',result);return result


def jtag_run(args, output, hz, quick=False):
    from experiments.application_jtag_paths.audit import audit
    folder=output/('jtag-'+str(hz));folder.mkdir();compile_fixture(args,folder,hz,'jtag')
    code=firmware.jtag(hz);uart=firmware.uart(hz,'jtag')
    hexfile(folder/'jtag.hex',code.words);hexfile(folder/'uart.hex',uart)
    plan=json.loads((ROOT/'experiments/application_jtag_paths/plan.json').read_text())
    initial_states=(0,) if hz==20_000_000 or quick else range(16)
    cases=[]
    for engine in ((0,) if quick else (0,1)):
        for state,reset in [(s,5) for s in initial_states]+[(11,4)]:
            dest=folder/('e%d-state%d-reset%d'%(engine,state,reset));dest.mkdir()
            base=[args.vvp,folder/'test.vvp',f'+PROGRAM={folder/"jtag.hex"}',f'+UART={folder/"uart.hex"}',
                f'+ENGINE={engine}',f'+WORDS={len(code.words)}',f'+UART_WORDS={len(uart)}',
                f'+TMS_PC={code.labels["tms"]}',f'+DATA_PC={code.labels["data"]}',f'+LAST_PC={code.labels["last"]}',
                '+IDCODE='+plan['idcode'],'+BYPASS='+plan['bypass'],f'+INITIAL_STATE={state}',f'+RESET_CLOCKS={reset}']
            invoke(base+[f'+OUT={dest}','+ALONE=0'],dest,'simulation')
            pins=observe.pin_rows(dest/'pins.csv');end=pins[-1]['time_ns']
            measured=observe.clock_coverage(dest/'clock.csv',10**12//hz,0,end*1000)
            result=audit(dest,engine,state,reset,plan);save(dest/'audit.json',result)
            if reset==5:require(result['status']=='passed',str(result['errors']))
            else:require(result['status']=='failed' and 'IDCODE host readback differs' in result['errors'],
                         'short-reset control did not reject actual incorrect readback')
            reference=folder/(dest.name+'-isolated');reference.mkdir()
            invoke(base+[f'+OUT={reference}','+ALONE=1',f'+REFERENCE_END={end}'],reference,'simulation')
            isolated_clock=observe.clock_coverage(reference/'clock.csv',10**12//hz,0,end*1000)
            peer=observe.compare_peer(dest/'pins.csv',reference/'pins.csv',(1-engine)*4)
            save(dest/'peer-comparison.json',peer)
            cases.append(dict(engine=engine,initial_state=state,reset_clocks=reset,clock=measured,
                              isolated_clock=isolated_clock,peer=peer,audit=result))
    result=dict(clock_hz=hz,program_words=code.words,cases=cases,
                external_contract=dict(uart_baud=312500,tms_high_ns=200,data_high_ns=250,steady_low_ns=450))
    save(folder/'result.json',result);return result


def execute(args):
    output=args.output.resolve()
    report=dict(schema='buscraft-clock40-protocol-paths-v1',status='running',
        candidate_core_sha256=CORE,baseline_commit=BASELINE,engineering_only=args.quick,
        executions=[],limits=['Candidate RTL only, not routed or SDF simulation.',
            'No physical board, pad, package or silicon measurements.',
            'Two representative 40 MHz SPI phases do not enumerate every continuous phase.',
            'JTAG uses one synthetic TAP; no commercial target or arbitrary scan chain.'])
    try:
        plan=json.loads((output/'plan.json').read_text())
        require(plan==make_plan(args.quick),'prospective plan differs')
        report['plan_sha256']=sha(output/'plan.json')
        require(sha(ROOT/'experiments/hardware_extension/rtl/flex_core.v')==CORE,'candidate core changed')
        for path,digest in FROZEN.items():require(sha(ROOT/path)==digest,'frozen production RTL changed')
        for hz in (20_000_000,40_000_000):
            for protocol in ('spi','jtag'):
                print('Executing',protocol,hz,flush=True)
                result=(spi_run if protocol=='spi' else jtag_run)(args,output,hz,args.quick)
                report['executions'].append(dict(protocol=protocol,clock_hz=hz,result=result))
                save(output/'result.json',report)
        manifest=json.loads((output/'source-manifest.json').read_text())
        require(all(sha(ROOT/name)==digest for name,digest in manifest.items()),'execution snapshot changed')
        report['status']='passed'
    except Exception as error:
        report.update(status='failed',error=repr(error));raise
    finally:save(output/'result.json',report)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--iverilog',required=True)
    parser.add_argument('--vvp',required=True)
    parser.add_argument('--quick',action='store_true',help='Engineering subset, not full migration evidence')
    parser.add_argument('--frozen',action='store_true',help=argparse.SUPPRESS)
    args=parser.parse_args();args.iverilog=str(Path(args.iverilog).resolve());args.vvp=str(Path(args.vvp).resolve())
    if args.frozen:
        execute(args);return
    output=args.output.resolve();require(not output.exists(),'use a fresh output directory');output.mkdir(parents=True)
    paths=set(FROZEN)|{'experiments/hardware_extension/rtl/flex_core.v'}
    for folder in ('tools','experiments/spi_recovery','experiments/jtag_flex',
                   'experiments/application_jtag_paths','experiments/clock40_protocol_paths'):
        paths.update(str(p.relative_to(ROOT)) for p in (ROOT/folder).iterdir()
                     if p.is_file() and p.suffix in ('.py','.v','.json','.md','.sha256'))
    manifest={name:sha(ROOT/name) for name in sorted(paths)}
    for name,digest in manifest.items():
        dest=output/'source'/name;dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(ROOT/name,dest);require(sha(dest)==digest,'source changed while copying')
    save(output/'source-manifest.json',manifest)
    save(output/'plan.json',make_plan(args.quick))
    tool_paths=[Path(args.iverilog),Path(args.vvp),Path(sys.executable).resolve()]
    for path in tuple(tool_paths):
        native=path.parent.parent/'libexec'/path.name
        if native.is_file():tool_paths.append(native)
    invoke([args.iverilog,'-V'],output,'iverilog-version')
    invoke([args.vvp,'-V'],output,'vvp-version')
    save(output/'declaration.json',dict(frozen_at=datetime.now(timezone.utc).isoformat(),
        working_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        source_manifest_sha256=sha(output/'source-manifest.json'),plan_sha256=sha(output/'plan.json'),
        clock_hz=[20_000_000,40_000_000],candidate_core_sha256=CORE,
        tool_sha256={str(path):sha(path) for path in tool_paths},
        source_execution='Fresh subprocess imports only the copied source tree; production RTL is preserved.'))
    command=[sys.executable,'-I','-B',output/'source/experiments/clock40_protocol_paths/run.py',
             '--frozen','--output',output,'--iverilog',args.iverilog,'--vvp',args.vvp]
    if args.quick:command.append('--quick')
    invoke(command,output,'execution',timeout=1800)
    print(json.dumps(dict(status='passed',output=str(output))))


if __name__=='__main__':main()
