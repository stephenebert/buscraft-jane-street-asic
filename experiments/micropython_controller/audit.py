# SPDX-License-Identifier: Apache-2.0
"""Independent checks of loader-pin words, route readback, sensor bits and UART."""
import argparse,bisect,hashlib,json,shlex
import xml.etree.ElementTree as ET
from pathlib import Path
from experiments.continuous_board.clock_contract import (DEFAULT,EXPERIMENTAL,expected as clock_expected,check_identity,check_intervals,check_pwm_requests,check_deadline_case,check_execution)
from experiments.asic_board_loader.flex_audit import uploaded_images,routing_frames
from experiments.micropython_controller.rtl import FINAL_RTL, TESTBENCH

if not __debug__:
    raise SystemExit('This evidence audit requires Python assertions; do not use -O.')

HISTORICAL_RTL={
 'src/flex_core.v':'8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4',
 'src/flex_loader.v':'0b34b801d3210a68643392accc79639e2faf9344462176c67f2308faefbd8325',
 'src/flex_top.v':'6906ac6fb0fbe0c8b65195696c17b34e1466e9298a302970d2ad0766a8258c46'}
REVIEWED_VM='289fea435e23c025598b4983ea19d2962a0cdab916d853b8ddeb1cf0c03dd9d8'

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def image_hash(words):return hashlib.sha256(bytes(x for w in words for x in (w>>8,w&255))).hexdigest()
HISTORICAL_CANDIDATE = 'experiments/hardware_extension/rtl/flex_core.v'
HISTORICAL_CANDIDATE_SHA = 'ac574a7a398fe23e1d275e266706a111628ce7dc7665e4f739ff42d31acedb39'
HISTORICAL_CLOCK_PLAN_SHA = '318f45c5eb255db68228b3df66ad4296d27c4ae5de73f952e540e3a55e05c7f8'
BASE_PLAN_SHA = '695eff80ad5d63c7522a0c2e3f412d414c61cac157c82bf475a526c78a9041a6'


def check_rtl(execution, sources, makefile, clock):
    production = {name: sources[name] for name in FINAL_RTL}
    core = 'src/flex_core.v'
    if production == FINAL_RTL:
        revision = 'final-8x4-build-4'
        assert 'clock_profile' in execution, 'missing clock evidence for final RTL'
    else:
        assert production == HISTORICAL_RTL, 'unrecognized frozen RTL'
        revision = 'historical-20mhz'
        if clock['clock_profile'] == EXPERIMENTAL:
            revision = 'historical-40mhz-candidate'
            core = HISTORICAL_CANDIDATE
            assert sources[core] == HISTORICAL_CANDIDATE_SHA, 'unrecognized candidate core'
    assert execution.get('rtl_revision', revision) == revision
    rtl = [core, 'src/flex_loader.v', 'src/flex_top.v', TESTBENCH]
    tb_sha = ('e6e42dbd6afc33e5a40eee90bedd09380a674bb07fbb2b12273a6d357ab0cb7a'
              if 'clock_profile' in execution else '5c402912b1a89c3fc4c6a4759c31a8e0fb99e2bfa05f67868831348f7c2299d7')
    assert sources[TESTBENCH] == tb_sha, 'unexpected clock testbench'
    check_execution(execution, sources, makefile, clock, expected_rtl=rtl)
    return revision, production, core


def check_compile_log(log, makefile, clock):
    declared = next(line.split(' = ',1)[1].split() for line in makefile.splitlines()
                    if line.startswith('VERILOG_SOURCES = '))
    commands = [shlex.split(line) for line in log.splitlines()
                if ' -o ' in line and ' -s tb ' in line]
    assert len(commands) == 1, 'missing or duplicate Icarus compilation'
    argv = commands[0]
    assert Path(argv[0]).name == 'iverilog', 'expected Icarus compiler'
    assert [arg for arg in argv if arg.endswith('.v')] == declared, 'compiler used different RTL files'
    period = '-DBOARD_HALF_PERIOD_NS=' + str(clock['core_period_ps']/2000)
    assert [arg for arg in argv if arg.startswith('-DBOARD_HALF_PERIOD_NS=')] == [period]


def audit(folder, *, micropython_binary=None):
    load=lambda name:json.loads((folder/(name+'.json')).read_text())
    execution=load('execution');clock=clock_expected(execution.get('clock_profile',DEFAULT));extra=int(clock['clock_profile']==EXPERIMENTAL); assert execution['status']=='passed' and execution['exit']==0 and execution['sources_unchanged']
    tests=list(ET.parse(folder/'results.xml').iter('testcase'))
    assert len(tests)==1 and all(tests[0].find(k) is None for k in ('failure','error','skipped'))
    sources=load('sources')
    for name,h in sources.items():assert sha(folder/'source'/name)==h
    makefile = (folder/'Makefile').read_text()
    revision, production, core = check_rtl(execution, sources, makefile, clock)
    if production == FINAL_RTL:
        check_compile_log((folder/'simulation.log').read_text(), makefile, clock)
    assert 'experiments/robust_trigger/program.py' in sources
    plan=json.loads((folder/'source/experiments/micropython_controller/plan.json').read_text())
    assert execution['plan_sha256']==BASE_PLAN_SHA==sha(folder/'source/experiments/micropython_controller/plan.json')
    if extra:
        extension_path=folder/'source/experiments/micropython_controller/clock-plan.json'
        assert execution['clock_plan_sha256']==sha(extension_path)
        extension=json.loads(extension_path.read_text())
        assert extension['base_plan_sha256']==execution['plan_sha256']
        assert extension['additional_cases']==['profile_deadline_before_watchdog'] and extension['case_count']==14
        assert all(extension[k]==clock[k] for k in ('clock_profile','frequency_hz','core_period_ps','active_limit_us','watchdog_us'))
        if execution['clock_plan_sha256'] == HISTORICAL_CLOCK_PLAN_SHA:
            # The retained final runs reused the October behavioral plan. Their
            # captured Makefiles and source hashes identify the actual hardware.
            assert extension['candidate_core'] == HISTORICAL_CANDIDATE
        else:
            assert extension['schema'] == 'final-8x4-clock-controller-plan-v2'
            assert extension['rtl_revision'] == revision == 'final-8x4-build-4'
            assert extension['compiled_production_files'] == list(FINAL_RTL)
    result=load('result');assert result['status']=='passed'
    assert result.get('clock_profile',DEFAULT)==clock['clock_profile']
    assert result['report']['implementation'] in ('micropython','cpython')
    if result['report']['implementation']=='micropython':
        expected_vm = sha(micropython_binary) if micropython_binary is not None else REVIEWED_VM
        if revision != 'final-8x4-build-4':
            assert expected_vm == REVIEWED_VM, 'historical evidence requires its reviewed VM'
        assert execution['runtime_sha256']==expected_vm, 'MicroPython binary hash differs'
        assert execution['runtime']==execution['client_command'][0]
        assert execution['heap'] in ('128K','256K')
        assert execution['client_command'][1:3]==['-X','heapsize='+execution['heap']]
        memory=result['report']['memory_after_gc']
        assert memory['allocated']>0 and memory['free']>=0
        assert memory['allocated']+memory['free']<=int(execution['heap'][:-1])*1024
    reports={v['name']:v for v in result['report']['cases']}
    assert set(reports)==set(plan['cases']) | ({'profile_deadline_before_watchdog'} if extra else set())
    assert len(reports)==len(result['report']['cases'])==13+extra
    pins=load('pins');rpc=load('rpc');bus=load('bus');outputs=load('outputs');payload=load('payload')
    finish = rpc[-1]['request']
    assert finish['op'] == 'finish'
    if 'case_stream' in finish['report']:
        assert finish['report']['case_stream'] == 'jsonl-v1'
        with (folder/'cases.jsonl').open() as entries:
            cases = [json.loads(line) for line in entries]
        assert result['report'] == dict(finish['report'], cases=cases)
    else:
        assert result['report'] == finish['report']
    assert payload.get('clock_profile',DEFAULT)==clock['clock_profile']
    if extra:
        assert payload['peer_uart_period_clocks']==256
        check_deadline_case(reports['profile_deadline_before_watchdog'],clock)
    check_pwm_requests(rpc,clock)
    checkpoints=[r['response']['value'] for r in rpc if r['request']['op']=='checkpoint']
    checkpoint_count=0
    def check_receipts(value):
        nonlocal checkpoint_count
        if isinstance(value,dict):
            if 'frequency_hz' in value:
                check_identity(value,clock,active='active_limit_us' in value)
            if {'t_ps','clk','rst_n','pico_oe','uio_oe'} <= set(value):
                assert value in checkpoints;checkpoint_count+=1
            else:
                for v in value.values():check_receipts(v)
        elif isinstance(value,list):
            for v in value:check_receipts(v)
    check_receipts(result['report']['cases'])
    assert checkpoint_count>=10
    intervals=check_intervals(pins,clock)
    assert intervals>1000
    # Decode instructions from the independently recorded public REQ/data pins.
    images=uploaded_images(pins,acknowledged=False, max_read_selector=10 if production == FINAL_RTL else 5)
    allowed=[payload['mcp_words'],payload['uart_words'],[0xb001,0x1001,0x3002]]+[v['words'] for v in payload['sensors']]
    assert all(words in allowed for engine,words in images)
    assert sum(words==payload['uart_words'] for _,words in images)==2
    assert sum(words==payload['mcp_words'] for _,words in images)==4+extra
    for sensor in payload['sensors']:
        assert sum(words==sensor['words'] for _,words in images)==1
        report=reports['max31855_'+sensor['name']]
        assert report['sampled_word']==sensor['raw_word']
        assert report['loaded']['program_sha256']==image_hash(sensor['words'])==sensor['program_sha256']
        assert report['loaded']['pin_mapping']==[5,0,7,2] and report['loaded']['writable_mask']==1
    routes=routing_frames(pins)
    frames=[b for b in bus if b.get('kind')=='max31855'];assert len(frames)==2
    times=[r['t_ps'] for r in outputs]
    def row_at(t):
        index=bisect.bisect_right(times,t)-1;assert index>=0
        return outputs[index]
    def value_at(t,pin):return (row_at(t)['uio_out']>>pin)&1
    uart_counts=[]
    for frame,sensor in zip(frames,payload['sensors']):
        assert len(frame['bits'])==32
        word=0
        for index,bit in enumerate(frame['bits']):
            assert bit['t_ns']==frame['start_ns']+3200*(2*index+1)
            assert bit['oe']&32
            assert row_at(bit['t_ns']*1000)['uio_oe']&32
            observed=value_at(bit['t_ns']*1000,5)
            assert observed==bit['bit'];word=(word<<1)|observed
        assert word==sensor['raw_word']==frame['word']
        # UART bytes are decoded at bit centers from separate edge observations.
        lo,hi=frame['start_ns']*1000,frame['end_ns']*1000
        decoded=[];period=6_400_000
        # Begin before the SPI window so a UART data edge cannot be mistaken
        # for its start bit when SPI starts midway through a running frame.
        next_start=max(r['t_ps'] for r in pins if r['t_ps']<lo and not r['rst_n'])
        for a,b in zip(outputs,outputs[1:]):
            start=b['t_ps']
            if start<next_start or start+9.5*period>hi or not b['uio_oe']&2 or not ((a['uio_out']&2) and not (b['uio_out']&2)):continue
            assert value_at(start+period/2,1)==0
            byte=sum(value_at(start+(i+1.5)*period,1)<<i for i in range(8))
            assert value_at(start+9.5*period,1)==1
            for index in range(10):
                expected=value_at(start+(index+.5)*period,1)
                centre=row_at(start+(index+.5)*period);assert centre['uio_oe']&2
                left=start+index*period+1000;right=start+(index+1)*period-1000
                interior=[row_at(left)]+outputs[bisect.bisect_left(times,left):bisect.bisect_right(times,right)]
                assert all(r['uio_oe']&2 and (r['uio_out']>>1)&1==expected for r in interior)
            if start>=lo:decoded.append(byte)
            next_start=start+9.5*period
        assert len(decoded)>=2 and all(v in (66,67) for v in decoded)
        assert all(a!=b for a,b in zip(decoded,decoded[1:]))
        uart_counts.append(len(decoded))
    slow=reports['slow_host_no_event_watchdog'];assert slow['expired']['edges']-slow['before']['edges']>=60000*clock['clocks_per_us']
    assert slow['expired']['uo_out']&128 and slow['result']['state']=='invalid'
    wrap=reports['timer_wrap'];assert wrap['after']<wrap['before'] and wrap['event']['event_seen'] and 0<wrap['event']['event_elapsed_us']<clock['active_limit_us']
    ack=reports['continuous_ack_timeout'];assert 'ACK timeout' in ack['error'] and ack['after']['pwm']==ack['after']['rst_n']==1 and ack['after']['pico_oe']==0
    peer=reports['actual_pico_drive_released_peer_continues'];assert peer['after']['uio_oe']==16 and peer['after']['edges']>peer['released']['edges']
    shut=reports['output_failure_shutdown']['pins'];assert shut['rst_n']==shut['pwm']==shut['pico_oe']==0
    assert reports['invalid_images_before_io']['count']==5
    return dict(passed=True,clock_profile=clock['clock_profile'],frequency_hz=clock['frequency_hz'],rtl_revision=revision,selected_core_sha256=sources[core],auditor_sha256=sha(Path(__file__)),cases=len(reports),runtime=result['report']['implementation'],runtime_version=result['report']['version'],heap=execution['heap'],memory_after_gc=result['report']['memory_after_gc'],runtime_sha256=execution['runtime_sha256'],source_files=len(sources),checkpoint_receipts_matched=checkpoint_count,frozen_rtl_hashes=production,started_images=len(images),started_image_hashes=[dict(engine=e,sha256=image_hash(w)) for e,w in images],max31855_frames=len(frames),max31855_bits=sum(len(f['bits']) for f in frames),uart_frames_within_spi_frames=uart_counts,continuous_intervals=intervals,route_commits=routes['route_commits'],route_entries_read_back=routes['route_entries_read_back'],timer_wrap_event_elapsed_us=wrap['event']['event_elapsed_us'],negative_cases=['ACK timeout','incorrect frequency','unloaded ARM','ownership loss','invalid image','malformed/duplicate request','output transport failure','late host'],limits=plan['limits'])
def main():
    p=argparse.ArgumentParser();p.add_argument('folder',type=Path)
    p.add_argument('--micropython-binary',type=Path,help='independent local VM binary for a new final-RTL run')
    args=p.parse_args()
    try:report=audit(args.folder,micropython_binary=args.micropython_binary)
    except Exception as error:
        report=dict(passed=False,error=repr(error));(args.folder/'audit.json').write_text(json.dumps(report,indent=2)+'\n');raise
    (args.folder/'audit.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
if __name__=='__main__':main()
