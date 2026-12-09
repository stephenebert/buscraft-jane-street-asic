# SPDX-License-Identifier: Apache-2.0
import json, socket, sys, gc
ROOT=sys.argv[0].rsplit('/',3)[0]
sys.path.insert(0, ROOT+'/demo/asic-bringup')
sys.path.insert(0, ROOT+'/demo/asic-startup')
sys.path.insert(0, ROOT+'/experiments/micropython_controller')
from continuous import ContinuousLoader, run_server
from clock_profiles import DEFAULT,EXPERIMENTAL,identity,profile as clock_profile_config
from loader import Loader, LoaderError, SDK_REVISION
from facade import Board, Remote

class ContinuousBoard(Board):
    @property
    def auto_clocking_freq(self): return self.remote.call('frequency')
    def clock_project_PWM(self, frequency, duty_u16, max_rp2040_freq):
        self.remote.call('pwm', frequency=frequency, duty=duty_u16, max_rp=max_rp2040_freq)
        self.is_auto_clocking = True
    def clock_project_stop(self):
        self.remote.call('stop_pwm')
        super().clock_project_stop()
    def clk(self, value=None):
        assert not self.is_auto_clocking, 'actual SDK clk becomes PWM object'
        return super().clk(value)
    def sleep_us(self, us): self.remote.call('wait_us', us=us)
    def ticks_us(self): return self.remote.call('ticks_us')


def run(remote):
    profile='flex-v3';flex=True;routing=True;engine=0
    with open(sys.argv[2]) as stream: payload=json.load(stream)
    clock_name=payload.get('clock_profile',DEFAULT)
    clock=clock_profile_config(clock_name)
    arm_args=identity(clock_name) if clock_name==EXPERIMENTAL else {}
    shift=engine*4 if flex else 4;fault_mask=0x80 if flex else 0x40
    mapping=((2,0,5,3) if engine==0 else (6,4,1,7)) if routing else tuple(shift+p for p in range(4))
    physical_mask=sum(1<<pin for pin in mapping)
    board = ContinuousBoard(remote)
    def make():
        loader=ContinuousLoader(board, board.design, board.sleep_ms, board.sleep_us,
            board.ticks_us, lambda a,b: (a-b+(1<<29)) % (1<<30)-(1<<29),
            board_identity='MicroPython Unix plus RTL pin facade; no physical board',
            sdk_revision=SDK_REVISION, exclusive_controls=True, compatible_board=True,hardware_profile=profile,
            design_profile=profile,engine=engine,clock_profile=clock_name,
            **(dict(pin_mapping=mapping,writable_mask=4) if routing else {}))
        if routing:
            peer=1-engine
            loader.select_engine(peer,pin_mapping=tuple(peer*4+p for p in range(4)),writable_mask=13)
            loader.configure_pins()
            released=loader.read_routes()
            assert released['mapping']==tuple(peer*4+p for p in range(4)) and released['writable_mask']==13
            loader.select_engine(engine,pin_mapping=mapping,writable_mask=4)
            loader.configure_pins()
            actual=loader.read_routes();assert actual['mapping']==mapping and actual['writable_mask']==4
        return loader
    words=payload['mcp_words']
    assert len(words)==64
    # Persist each complete case on the host without adding simulated pin time.
    def report(entry):
        json.dump(entry, sys.stdout)
        sys.stdout.write('\n')
    loader = make(); loaded = loader.replace(words); arm = loader.arm(**arm_args)
    remote.call('launch_bus', delay_us=1000)
    event = loader.monitor(); assert event['event_seen']
    # Even if Linux diagnostics take a long time, preserve the sampled edge
    # separately from a later hardware fault instead of silently calling it clean.
    board.sleep_us(60000)
    final = loader.finish()
    assert final['stimulus_valid'] and final['post_event_status'] & fault_mask
    report(dict(name='timely_event_then_late_finish',loaded=loaded,arm=arm,event=event,final=final,
                        pins=remote.call('checkpoint')))
    del loaded, arm, event, final, loader
    gc.collect()
    loader = make(); loader.replace(words); arm = loader.arm(**arm_args)
    before = remote.call('checkpoint')
    # No reads/monitor calls during this delay: actual RTL keeps ticking.
    board.sleep_us(60000)
    expired = remote.call('checkpoint')
    assert expired['uo_out'] & fault_mask and expired['uio_oe'] & physical_mask == 0
    assert expired['edges']-before['edges'] >= 60000*clock['clocks_per_us']
    result = loader.monitor()
    assert result['state']=='invalid' and not result['event_seen']
    report(dict(name='slow_host_no_event_watchdog',arm=arm,before=before,expired=expired,
                        result=result,pins=remote.call('checkpoint')))
    del arm, before, expired, result, loader
    gc.collect()
    loader = make(); loader.replace(words)
    remote.call('inject',kind='wrong_frequency')
    try: loader.arm(**arm_args)
    except LoaderError as e: report(dict(name='changed_frequency_rejected',error=str(e)))
    else: raise AssertionError('wrong frequency accepted')
    remote.call('inject',kind='none'); loader.close()
    loader = make()
    before = remote.sequence
    try: loader.arm(**arm_args)
    except LoaderError as e:
        assert 'program image' in str(e)
        assert remote.sequence == before
        report(dict(name='unloaded_arm_rejected_before_io'))
    else: raise AssertionError('unloaded program accepted')
    before = remote.call('checkpoint')
    remote.call('inject',kind='ack_stuck')
    try: loader.replace(words)
    except LoaderError as e:
        assert 'ACK timeout' in str(e)
        after = remote.call('checkpoint')
        assert after['edges']-before['edges'] >= (640 if flex else 20_000)
        assert after['pico_oe']==0
        assert (after['rst_n'],after['pwm'])==((1,1) if flex else (0,0))
        report(dict(name='continuous_ack_timeout',before=before,after=after,error=str(e)))
    else: raise AssertionError('stuck ACK accepted')
    remote.call('inject',kind='none')
    loader.close()
    del before, after, loader
    gc.collect()
    loader = make(); loader.replace(words)
    # Exercise the actual JSON protocol, including ARM flush before local wait.
    class Input:
        lines = iter([json.dumps(dict(id=1,op='describe'))+'\n',json.dumps(dict(id=2,op='arm',**arm_args))+'\n',json.dumps(dict(id=3,op='finish'))+'\n'])
        def readline(self): return next(self.lines, '')
    class Output:
        lines=[]
        # Like actual MicroPython sys.stdout, this unbuffered stream has no
        # flush attribute. Deliver the ARM response before scheduling the bus.
        def write(self, line):
            self.lines.append(json.loads(line))
            if self.lines[-1].get('result',{}).get('state')=='armed':
                remote.call('launch_bus', delay_us=1000)
    output = Output(); run_server(loader, Input(), output)
    assert [v['result']['state'] for v in output.lines]==['loaded','armed','complete']
    report(dict(name='json_arm_then_local_monitor_then_finish',responses=output.lines,
                        pins=remote.call('checkpoint')))
    del Input, Output, output, loader
    gc.collect()
    if clock_name==EXPERIMENTAL:
        loader=make();loader.replace(words);arm=loader.arm(**arm_args)
        before=remote.call('checkpoint')
        board.sleep_us(clock['active_limit_us']+100)
        delayed=remote.call('checkpoint')
        assert delayed['uo_out'] & 0xe0 == 0x20, 'must exercise controller deadline before watchdog'
        result=loader.monitor()
        assert result['state']=='invalid' and not result['event_seen'] and 'deadline' in result['error']
        report(dict(name='profile_deadline_before_watchdog',arm=arm,before=before,delayed=delayed,result=result))
        loader.close()
        del delayed, result, arm, before, loader
        gc.collect()
    if flex:
        loader=make();peer=1-engine
        peer_receipt=loader.start_peer(peer,[0xB001,0x1001,0x3002],**(dict(pin_mapping=tuple(peer*4+p for p in range(4)),writable_mask=1) if routing else {}))
        remote.call('inject',kind='actual_ownership_wrong')
        before=remote.call('checkpoint')
        assert before['pico_oe']==8<<shift and before['uio_oe']==1<<(peer*4)
        try:loader.stop()
        except LoaderError as error:assert 'Pico drive mask' in str(error)
        else:raise AssertionError('actual Pico drive accepted')
        released=remote.call('checkpoint')
        assert released['pico_oe']==0 and released['rst_n']==released['pwm']==1
        board.sleep_us(100)
        after=remote.call('checkpoint')
        assert after['edges']-released['edges']>=100*clock['clocks_per_us']
        assert after['uio_oe']==1<<(peer*4) and after['uio_out']&(1<<(peer*4))
        report(dict(name='actual_pico_drive_released_peer_continues',peer=peer_receipt,
                            before=before,released=released,after=after))
        remote.call('inject',kind='none');loader.close()
        del peer, peer_receipt, before, released, after, loader
        gc.collect()
    # Reconfigure the same deployment modules for the separate SPI application.
    # Calling Loader.start explicitly avoids the MCP-specific ContinuousLoader.arm contract.
    for sensor in payload['sensors']:
        loader=make()
        loader.select_engine(1, pin_mapping=(1,4,6,7), writable_mask=0)
        loader.configure_pins()
        loader.select_engine(0, pin_mapping=(5,0,7,2), writable_mask=1)
        loader.configure_pins()
        loaded=loader.replace(sensor['words'])
        assert loaded['program_word_count']==53
        assert loaded['program_sha256']==sensor['program_sha256']
        peer=loader.start_peer(1, payload['uart_words'], pin_mapping=(1,4,6,7), writable_mask=1)
        remote.call('max_idle'); board.sleep_us(10)
        Loader.start(loader); board.sleep_us(10)
        frame=remote.call('max_frame')
        assert frame['word']==sensor['raw_word']
        board.sleep_us(1000)
        report(dict(name='max31855_'+sensor['name'], loaded=loaded,
                            peer=peer, sampled_word=frame['word'], pins=remote.call('checkpoint')))
        loader.close()
        del frame, peer, loaded, loader
        gc.collect()
    # Clock-wrap handling uses the injected clock with the same power-of-two
    # modular contract as ticks_diff; the simulated RTL clock never jumps.
    loader=make();loader.replace(words)
    remote.call('wrap_next', in_us=500)
    arm=loader.arm(**arm_args); before=loader.armed_at
    remote.call('launch_bus', delay_us=1000)
    event=loader.monitor(); after=board.ticks_us()
    assert event['event_seen'] and after < before and 0 <= event['event_elapsed_us'] < clock['active_limit_us']
    final=loader.finish()
    report(dict(name='timer_wrap', before=before, after=after, event=event, final=final))
    del loader, arm, before, event, after, final
    gc.collect()
    loader=make();loader.replace(words)
    before=remote.sequence
    for invalid in ([], [True], [-1], [65536], [0]*129):
        try: loader.replace(invalid)
        except LoaderError: pass
        else: raise AssertionError('invalid image accepted')
    assert remote.sequence==before
    report(dict(name='invalid_images_before_io', count=5))
    del invalid
    gc.collect()
    # Rejected replacement intentionally invalidates the image receipt.
    loader.replace(words)
    # Validate malformed requests without a fabricated serial flush method.
    class BadInput:
        lines=iter(['[]\n', '{bad\n', '{"id":1,"op":"unknown"}\n',
                    '{"id":1,"op":"describe"}\n', '{"id":true,"op":"describe"}\n',
                    '{"id":2,"op":"describe"}\n', '{"id":3,"op":"close"}\n'])
        def readline(self):return next(self.lines, '')
    class Collect:
        def __init__(self):self.lines=[]
        def write(self,line):self.lines.append(json.loads(line))
    output=Collect();run_server(loader,BadInput(),output)
    assert [r['ok'] for r in output.lines]==[False]*5+[True,True], output.lines
    assert all(r.get('global_reset_issued') is False for r in output.lines[:5])
    report(dict(name='json_invalid_requests', responses=output.lines))
    del BadInput, Collect, output, loader
    gc.collect()
    # Transport failure is an explicit whole-trial shutdown, distinct from a
    # recoverable command rejection that must leave a peer alone.
    loader=make();loader.replace(words)
    class OneInput:
        def readline(self):return '{"id":1,"op":"describe"}\n'
    class BrokenOutput:
        def write(self,line):raise OSError('deliberate output failure')
    try:run_server(loader,OneInput(),BrokenOutput())
    except OSError:pass
    else:raise AssertionError('output failure hidden')
    pins=remote.call('checkpoint')
    assert pins['rst_n']==0 and pins['pwm']==0 and pins['pico_oe']==0
    report(dict(name='output_failure_shutdown',pins=pins))
    gc.collect()
    memory=dict(allocated=gc.mem_alloc(),free=gc.mem_free()) if hasattr(gc,'mem_free') else None
    remote.call('finish',report=dict(case_stream='jsonl-v1',implementation=sys.implementation.name,
                                    version=sys.version,memory_after_gc=memory))


if __name__=='__main__':
    sock=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
    sock.connect(socket.getaddrinfo('127.0.0.1',int(sys.argv[1]),socket.AF_INET,socket.SOCK_STREAM)[0][-1])
    try:run(Remote(sock.makefile('rwb',0)))
    finally:sock.close()
