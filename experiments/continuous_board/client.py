# SPDX-License-Identifier: Apache-2.0
import json, os, socket, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT/'demo/asic-bringup'), str(ROOT/'demo/asic-startup')]
from continuous import ContinuousLoader, run_server
from clock_profiles import DEFAULT,EXPERIMENTAL,identity,profile as clock_profile_config
from loader import LoaderError, SDK_REVISION
from experiments.asic_board_loader.facade import Board, Remote
from experiments.transaction_lifetime.program import firmware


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
    profile=os.environ.get('BOARD_PROFILE','legacy-v1');flex=profile!='legacy-v1';routing=profile=='flex-v3';engine=int(os.environ.get('BOARD_ENGINE','0'))
    clock_name=os.environ.get('BOARD_CLOCK_PROFILE',DEFAULT)
    clock=clock_profile_config(clock_name)
    arm_args=identity(clock_name) if clock_name==EXPERIMENTAL else {}
    shift=engine*4 if flex else 4;fault_mask=0x80 if flex else 0x40
    mapping=((2,0,5,3) if engine==0 else (6,4,1,7)) if routing else tuple(shift+p for p in range(4))
    physical_mask=sum(1<<pin for pin in mapping)
    board = ContinuousBoard(remote)
    def make():
        loader=ContinuousLoader(board, board.design, board.sleep_ms, board.sleep_us,
            board.ticks_us, lambda a,b: (a-b+(1<<29)) % (1<<30)-(1<<29),
            board_identity='SIMULATED ETR SDK public-pin facade, no physical board',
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
    recipe = dict(id='physical', address=32, pointer=14, data_byte=1,
                  fall_in_byte=3, output_pin=2, output_level=1)
    words = firmware(recipe).words
    assert len(words) == 64
    reports = []
    loader = make(); loaded = loader.replace(words); arm = loader.arm(**arm_args)
    remote.call('launch_bus', delay_us=1000)
    event = loader.monitor(); assert event['event_seen']
    # Even if Linux diagnostics take a long time, preserve the sampled edge
    # separately from a later hardware fault instead of silently calling it clean.
    board.sleep_us(60000)
    final = loader.finish()
    assert final['stimulus_valid'] and final['post_event_status'] & fault_mask
    reports.append(dict(name='timely_event_then_late_finish',loaded=loaded,arm=arm,event=event,final=final,
                        pins=remote.call('checkpoint')))
    loader = make(); loader.replace(words); arm = loader.arm(**arm_args)
    before = remote.call('checkpoint')
    # No reads/monitor calls during this delay: actual RTL keeps ticking.
    board.sleep_us(60000)
    expired = remote.call('checkpoint')
    assert expired['uo_out'] & fault_mask and expired['uio_oe'] & physical_mask == 0
    assert expired['edges']-before['edges'] >= 60000*clock['clocks_per_us']
    result = loader.monitor()
    assert result['state']=='invalid' and not result['event_seen']
    reports.append(dict(name='slow_host_no_event_watchdog',arm=arm,before=before,expired=expired,
                        result=result,pins=remote.call('checkpoint')))
    loader = make(); loader.replace(words)
    remote.call('inject',kind='wrong_frequency')
    try: loader.arm(**arm_args)
    except LoaderError as e: reports.append(dict(name='changed_frequency_rejected',error=str(e)))
    else: raise AssertionError('wrong frequency accepted')
    remote.call('inject',kind='none'); loader.close()
    loader = make()
    before = remote.sequence
    try: loader.arm(**arm_args)
    except LoaderError as e:
        assert 'program image' in str(e)
        assert remote.sequence == before
        reports.append(dict(name='unloaded_arm_rejected_before_io'))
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
        reports.append(dict(name='continuous_ack_timeout',before=before,after=after,error=str(e)))
    else: raise AssertionError('stuck ACK accepted')
    remote.call('inject',kind='none')
    loader.close()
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
    reports.append(dict(name='json_arm_then_local_monitor_then_finish',responses=output.lines,
                        pins=remote.call('checkpoint')))
    if clock_name==EXPERIMENTAL:
        loader=make();loader.replace(words);arm=loader.arm(**arm_args)
        before=remote.call('checkpoint')
        board.sleep_us(clock['active_limit_us']+100)
        delayed=remote.call('checkpoint')
        assert delayed['uo_out'] & 0xe0 == 0x20, 'must exercise controller deadline before watchdog'
        result=loader.monitor()
        assert result['state']=='invalid' and not result['event_seen'] and 'deadline' in result['error']
        reports.append(dict(name='profile_deadline_before_watchdog',arm=arm,before=before,delayed=delayed,result=result))
        loader.close()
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
        reports.append(dict(name='actual_pico_drive_released_peer_continues',peer=peer_receipt,
                            before=before,released=released,after=after))
        remote.call('inject',kind='none');loader.close()
    remote.call('finish',report=reports)


if __name__=='__main__':
    sock=socket.socket(socket.AF_UNIX); sock.connect(os.environ['BOARD_SOCKET'])
    try: run(Remote(sock.makefile('rwb',buffering=0)))
    finally: sock.close()
