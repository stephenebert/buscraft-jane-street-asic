# SPDX-License-Identifier: Apache-2.0
"""Independent receipt, public-pin and continuously advancing clock checks."""
import argparse, hashlib, json
from pathlib import Path
from experiments.continuous_board.clock_contract import (DEFAULT,EXPERIMENTAL,expected,check_identity,check_intervals,check_pwm_requests,check_deadline_case,check_execution)

if not __debug__:
    raise SystemExit("Evidence auditing requires assertions; do not use -O.")
ROOT=Path(__file__).resolve().parents[2]
EXPECTED='fee215578348fae1cc5ee0c1db98191991fe86dcd283ac923ccabd2405106e04'


def audit_data(result, pins, rpc, bus, events):
    assert result['status']=='passed'
    clock=expected(result.get('clock_profile',DEFAULT));extra=int(clock['clock_profile']==EXPERIMENTAL)
    profile=result.get('hardware_profile','legacy-v1');flex=profile!='legacy-v1';routing=profile=='flex-v3';engine=result.get('engine',0)
    shift=engine*4 if flex else 4
    mapping=((2,0,5,3) if engine==0 else (6,4,1,7)) if routing else tuple(shift+p for p in range(4))
    mask=sum(1<<pin for pin in mapping);p2_mask=1<<mapping[2]
    status_mask,running,fault=(0xe0,0x20,0x80) if flex else (0xf0,0x10,0x40)
    reports={r['name']:r for r in result['report']}
    assert len(reports)==len(result['report'])
    assert set(reports)=={'timely_event_then_late_finish','slow_host_no_event_watchdog',
        'changed_frequency_rejected','unloaded_arm_rejected_before_io',
        'continuous_ack_timeout','json_arm_then_local_monitor_then_finish'} | ({'actual_pico_drive_released_peer_continues'} if flex else set()) | ({'profile_deadline_before_watchdog'} if extra else set())
    first=reports['timely_event_then_late_finish']
    serial=reports['json_arm_then_local_monitor_then_finish']['responses']
    assert [r['id'] for r in serial]==[1,2,3] and all(r['ok'] for r in serial)
    for receipt in [first['arm'],first['final']]+[r['result'] for r in serial]:
        check_identity(receipt,clock,active=receipt['state']!='loaded')
        assert receipt['hardware_profile']==profile and receipt['engine']==engine
        if routing:assert receipt['pin_mapping']==list(mapping) and receipt['writable_mask']==4
        assert receipt['program_word_count']==64 and receipt['program_sha256']==EXPECTED
        assert receipt['sdk_revision']=='d485c7a9986336024e35d790568fca33be1c5665'
        if receipt['state']=='complete':
            assert receipt['stimulus_valid'] and receipt['event_seen'] and receipt['p2_high_observed']
            assert 0<receipt['event_elapsed_us']<clock['active_limit_us']
            assert receipt['event_status']&status_mask==running
    assert first['final']['elapsed_us']>60_000 and first['final']['post_event_status']&fault
    slow=reports['slow_host_no_event_watchdog']
    before,expired=slow['before'],slow['expired']
    assert before['pwm']==expired['pwm']==1
    assert expired['t_ps']-before['t_ps']>=60_000_000_000
    assert expired['edges']-before['edges']>=60_000*clock['clocks_per_us']
    assert expired['uo_out']&fault and expired['uio_oe']&mask==0
    assert slow['result']['state']=='invalid' and slow['result']['event_seen'] is False
    ack=reports['continuous_ack_timeout']
    assert ack['after']['edges']-ack['before']['edges']>=(640 if flex else 20_000)
    for row in [first['pins'],reports['json_arm_then_local_monitor_then_finish']['pins']]:
        assert row['rst_n']==row['pwm']==row['pico_oe']==0 and row['uio_oe']==0
    for row in [slow['pins'],ack['after']]:
        assert row['pico_oe']==0 and row['uio_oe']&mask==0
        assert (row['rst_n'],row['pwm'])==((1,1) if flex else (0,0))
    # Count every elapsed interval while oscillator selection remains active.
    checked=check_intervals(pins,clock)
    assert checked>1000
    # Reconstruct program bytes directly from public loader pins when REQ
    # changes. No compiler result or client receipt supplies these words.
    images=[]; words=None; low=None
    if flex:
        from experiments.asic_board_loader.flex_audit import commands
        decoded=commands(pins,acknowledged=False)
        assert all(e==engine or (e==1-engine and command in (0,1,2,3)) for e,command,value in decoded)
        peer_decoded=[(command,value) for e,command,value in decoded if e!=engine]
        if routing:
            # Six startup sequences each release peer P1 while stopped, using
            # the unchanged default map. The final peer program owns only P0.
            peer=1-engine
            release=[]
            for p in range(4):release.extend([(1,(peer*4+p)|(8 if p!=1 else 0)),(3,0x10+p)])
            release.append((3,0x14))
            assert peer_decoded[:(6+extra)*len(release)]==release*(6+extra)
            peer_decoded=peer_decoded[(6+extra)*len(release):]
            config=[]
            for p in range(4):config.extend([(1,(peer*4+p)|(8 if p==0 else 0)),(3,0x10+p)])
            config.append((3,0x14))
            assert peer_decoded[-len(config)-1:-1]==config
            peer_decoded=peer_decoded[:-len(config)-1]+peer_decoded[-1:]
        assert peer_decoded==[(3,0),(3,2),(0,0),(1,1),(2,0xb0),(1,1),(2,0x10),(1,2),(2,0x30),(3,1)]
        decoded=[(command,value) for e,command,value in decoded if e==engine]
    else:
        decoded=[]
        for previous,current in zip(pins,pins[1:]):
            if not (previous['rst_n'] and current['rst_n'] and current['pico_oe']==7):continue
            if (previous['uio_in']^current['uio_in'])&1:
                decoded.append((current['uio_in']>>1&3,current['ui_in']))
    for command,value in decoded:
        if command==3 and value==2:
            if words is not None:images.append(words)
            words=[]
        elif command==1:low=value
        elif command==2:
            assert words is not None and low is not None
            words.append(low|(value<<8));low=None
    if words is not None:images.append(words)
    assert len(images)==4+extra
    for words in images:
        assert len(words)==64
        assert hashlib.sha256(bytes(v for w in words for v in (w>>8,w&255))).hexdigest()==EXPECTED
    # An independently recorded public P2 rise follows the designated third
    # SCL falling edge, rather than trusting the controller's event receipt.
    rises=[r for r in events if r['uio_out']&p2_mask]
    falls=[r for r in bus if r['label']=='data one fall 3']
    assert len(rises)==len(falls)==2
    latencies=[]
    for rise,fall in zip(rises,falls):
        latency=rise['t_ps']-fall['t_ps']
        assert 0<latency<1_000_000
        assert rise['uio_oe']&mask==p2_mask and rise['uo_out']&status_mask==running
        latencies.append(latency)
    pwm_requests=check_pwm_requests(rpc,clock)
    assert len(pwm_requests)==(6 if flex else 5)+extra
    if flex:
        control=reports['actual_pico_drive_released_peer_continues'];peer=1-engine
        before,released,after=(control[k] for k in ('before','released','after'))
        assert before['pico_oe']==8<<shift and before['uio_oe']==1<<(peer*4)
        assert not before['pico_oe']&before['uio_oe']
        for row in (released,after):
            assert row['pico_oe']==0 and row['rst_n']==row['pwm']==1
            assert row['uio_oe']==1<<(peer*4) and row['uio_out']&(1<<(peer*4))
        assert after['edges']-released['edges']>=100*clock['clocks_per_us']
        assert any(row['pico_oe']==8<<shift for row in pins)
        for checkpoint in (before,released,after):
            assert any(all(row[k]==v for k,v in checkpoint.items()) for row in pins)
    if extra:
        deadline=reports['profile_deadline_before_watchdog']
        check_deadline_case(deadline,clock)
        check_identity(deadline['arm'],clock,active=True)
        for key in ('before','delayed'):
            assert any(row==deadline[key] for row in pins)
    routes={}
    if routing:
        from experiments.asic_board_loader.flex_audit import routing_frames
        routes=routing_frames(pins,engine,mapping,4)
    return dict(**routes,clock_profile=clock['clock_profile'],frequency_hz=clock['frequency_hz'],status='passed',hardware_profile=profile,engine=engine,loaded_images=len(images),public_pin_event_count=len(rises),
        event_latency_ps=latencies,continuous_intervals_checked=checked,
        delayed_host_clock_edges=slow['expired']['edges']-slow['before']['edges'],
        scope='Real RTL under explicit modeled time, SDK-shaped API transport; no physical board, Linux or analog model.')


def check(output):
    load=lambda name:json.loads((output/(name+'.json')).read_text())
    result=audit_data(*(load(name) for name in ('result','pins','rpc','bus','events')))
    sources=load('sources')
    assert all(hashlib.sha256((output/'source'/p).read_bytes()).hexdigest()==h for p,h in sources.items())
    execution=load('execution')
    assert execution['status']=='passed' and execution['sources_unchanged']
    check_execution(execution,sources,(output/'Makefile').read_text(),expected(result['clock_profile']))
    result['source_files_checked']=len(sources)
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('output',type=Path);a=p.parse_args()
    report=check(a.output);(a.output/'audit.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
