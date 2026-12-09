"""Portable C host through unchanged RTL, with declared digital HAL/capture costs.

The controller is the existing wire peer, not RP2040 instruction execution.
Sampling models packed complete DMA words, not DMA silicon arbitration.
"""
import ctypes
import json
import os
from pathlib import Path
import cocotb
from cocotb.task import bridge, resume
from test_programmable_output import Pins
from test_eeprom_breakpoint import Controller, WireObserver, Experiment

NOW=ctypes.CFUNCTYPE(ctypes.c_uint64,ctypes.c_void_p)
DELAY=ctypes.CFUNCTYPE(None,ctypes.c_void_p,ctypes.c_uint32)
READ=ctypes.CFUNCTYPE(ctypes.c_uint32,ctypes.c_void_p)
WRITE=ctypes.CFUNCTYPE(None,ctypes.c_void_p,ctypes.c_uint32,ctypes.c_uint32)
WORD=ctypes.CFUNCTYPE(ctypes.c_uint32,ctypes.c_void_p,ctypes.c_uint32)
EVENT=ctypes.CFUNCTYPE(None,ctypes.c_void_p,ctypes.c_uint32,ctypes.c_uint64,ctypes.c_uint32)
class Hal(ctypes.Structure):
    _fields_=[('context',ctypes.c_void_p),('now_us',NOW),('delay_us',DELAY),('read_gpio',READ),
              ('write_gpio',WRITE),('available',READ),('word',WORD),('capture_loss',READ),('event',EVENT)]

CASES=[
    dict(id='paired_instant',policy=1,mask=3),dict(id='paired_busy',policy=2,mask=3),
    dict(id='fixed_instant',policy=1,mask=1),dict(id='fixed_busy',policy=2,mask=2),
    dict(id='busy_no_retry',policy=2,mask=3,retry=False),
    dict(id='stale_choice',policy=2,mask=3,decision=2500,expected_error=9),
    dict(id='capture_loss',policy=2,mask=3,loss=True,expected_error=7),
    dict(id='ack_timeout',policy=2,mask=3,ack_stuck=True,expected_error=3),
    dict(id='slower_hal',policy=2,mask=3,word_cost=4,gpio_cost=20),
    dict(id='stopped_host',policy=2,mask=3,stall=True,expected_error=2),
    dict(id='bus_not_idle',policy=2,mask=3,bus_low=True,expected_error=10),
    dict(id='premature_done',policy=2,mask=3,early_done=True,expected_error=11),
]

class Harness:
    def __init__(self,dut,spec):
        self.spec=spec;self.pins=Pins(dut);self.pins.peer=self.peer
        if spec.get('bus_low'):self.pins.set_external(2,3)
        self.observer=WireObserver();self.controller=None;self.controllers=[]
        self.started=False;self.done=False;self.next_at=None;self.origin=None
        self.outputs=0;self.gpio_snapshot=0;self.clock_us=0;self.errors=[]
        self.words=[];self.partial=0;self.sample_count=0;self.loss=0
        self.events=[];self.divergence=False;self.stalled=False;self.watchdog_cycle=None
        self.library=ctypes.CDLL(os.environ['EEPROM_HOST_LIBRARY'])
        self.library.fixture_run.argtypes=[Hal,ctypes.c_uint,ctypes.c_uint,ctypes.c_uint]
        self.library.fixture_run.restype=ctypes.c_int
        self.library.fixture_field.argtypes=[ctypes.c_uint];self.library.fixture_field.restype=ctypes.c_uint64
        self.callbacks=(NOW(lambda _:self.clock_us),DELAY(self.safe_delay),READ(self.safe_read),
                        WRITE(self.safe_write),READ(lambda _:len(self.words)),WORD(self.safe_word),
                        READ(lambda _:self.loss),EVENT(self.safe_event))
        self.hal=Hal(None,*self.callbacks)

    def start_transfer(self):
        i=len(self.controllers)
        req=dict(addr=0x50,op='write' if i==0 else 'write_read',tx=[3,0xca] if i==0 else [3],read_len=0 if i==0 else 1)
        self.controller=Controller(req);self.controllers.append(self.controller);self.next_at=None

    def peer(self,pins):
        if pins.status()['fault'] and self.watchdog_cycle is None:
            self.watchdog_cycle=pins.cycles;self.observer.close_response()
        self.observer.observe(pins,'rtl')
        if self.started:
            if self.controller is None or (self.next_at is not None and pins.cycles>=self.next_at):
                self.start_transfer()
            c=self.controller
            old_done=c.done
            c.step(pins)
            # Assert DONE at the terminal STOP transition, earlier than the
            # peer's trailing hold/completion. This stresses host STOP/DONE order.
            terminal=len(self.controllers)>1 and (not c.nacked or not self.spec.get('retry',True) or len(self.controllers)==3)
            terminal=terminal or self.spec.get('early_done',False)
            if terminal and c.action_kind=='stop':self.done=True
            if c.done and not old_done:
                if len(self.controllers)==1:self.next_at=pins.cycles+2000
                elif c.nacked and self.spec.get('retry',True) and len(self.controllers)==2:
                    self.next_at=pins.cycles+100000
                else:self.done=True
            self.observer.observe(pins,'controller')
            if self.sample_count<320000:
                self.partial |= (pins.resolved_pins()&3) << (2*(self.sample_count%16))
                self.sample_count+=1
                if self.sample_count%16==0:self.words.append(self.partial);self.partial=0
            else:self.loss|=2

    def refresh(self):
        self.clock_us=self.pins.cycles//20
        self.gpio_snapshot=(self.outputs | (self.pins.status()['ack']<<11) |
                            (int(self.pins.dut.uo_out.value)<<12) | (int(self.done)<<22) |
                            ((self.pins.resolved_pins()&3)<<26))

    def safe_read(self,_):
        if self.errors:return 1<<18
        value=self.gpio_snapshot
        return value & ~(1<<11) if self.spec.get('ack_stuck') else value
    def safe_delay(self,_,us):
        try:self.delay(us)
        except BaseException as e:self.errors.append(e)
    def safe_write(self,_,mask,value):
        try:self.write(mask,value)
        except BaseException as e:self.errors.append(e)
    def safe_word(self,_,index):
        try:return self.word(index)
        except BaseException as e:self.errors.append(e);return 0
    def safe_event(self,_,kind,cycle,value):
        try:
            self.events.append(dict(kind=kind,cycle=cycle,value=value,rtl_cycle=self.pins.cycles))
            if kind==4:
                self.observer.close_response()
                self.observer.open_response('ack' if value>>8==1 else 'read',self.pins.cycles)
                self.divergence=bool(value&1)
                if self.divergence and self.spec.get('loss'):self.loss|=1
            elif kind==6:self.observer.authorize(self.pins.cycles)
            elif kind==8:self.observer.close_response()
        except BaseException as e:self.errors.append(e)

    @resume
    async def delay(self,us):
        if self.divergence and self.spec.get('stall') and not self.stalled:
            self.stalled=True;us=14000
        await self.pins.cycle(us*20);self.refresh()
    @resume
    async def write(self,mask,value):
        old=self.outputs;self.outputs=(old&~mask)|(value&mask)
        self.pins.data=self.outputs&255;self.pins.command_code=(self.outputs>>9)&3
        self.pins.request=(self.outputs>>8)&1
        self.pins.dut.rst_n.value=(self.outputs>>20)&1
        if self.outputs&(1<<21) and not old&(1<<21):
            self.started=True;self.origin=self.pins.cycles+1
        if old&(1<<20) and not self.outputs&(1<<20):self.observer.close_response()
        self.pins._drive_inputs()
        await self.pins.cycle(self.spec.get('gpio_cost',1));self.refresh()
    @resume
    async def word(self,index):
        value=self.words[index]
        if self.spec.get('word_cost',0):await self.pins.cycle(self.spec['word_cost']);self.refresh()
        return value
    @bridge
    def run(self):
        result=self.library.fixture_run(self.hal,self.spec['policy'],self.spec['mask'],self.spec.get('decision',200))
        if self.errors:raise self.errors[0]
        return result
    def report(self):
        names=['error','model_error','commands','transfers','nacks','decisions','read_valid','last_read','elapsed_us','selected','instant_memory3','busy_memory3','samples']
        return {name:self.library.fixture_field(i) for i,name in enumerate(names)}

@cocotb.test()
async def portable_eeprom_host_gate(dut):
    output=Path(os.environ['EEPROM_HOST_OUTPUT']);results=[];traces={}
    for spec in CASES:
        h=Harness(dut,spec);ok=await h.run();r=h.report()
        (output/(spec['id']+'-raw.json')).write_text(json.dumps(dict(report=r,events=h.events,watchdog_cycle=h.watchdog_cycle),indent=2)+'\n')
        assert r['error']==spec.get('expected_error',0),(spec,r,h.events[-5:])
        assert bool(ok)==('expected_error' not in spec),(spec,r)
        assert int(dut.rst_n.value)==0 and int(dut.uio_oe.value)==0
        if ok:
            assert not h.observer.violations,(spec,h.observer.violations)
            if spec['id']=='busy_no_retry':assert r['transfers']==2 and r['nacks']==1 and not r['read_valid']
            else:assert r['read_valid'] and r['last_read']==0xca and r['transfers']==(2 if spec['policy']==1 else 3)
            assert r['decisions']==(spec['mask']==3)
            assert r['elapsed_us']<10000
            assert h.done
            # Ordinary wire decoder must agree with every controller byte/ACK.
            offset=0
            for c in h.controllers:
                n=1 if c.request['op']=='write' or c.nacked else 2
                Experiment.validate_transfer(c.request,c,h.observer.segments[offset:offset+n]);offset+=n
        if spec['id']=='stale_choice':
            assert r['model_error']==8 and r['decisions']==1
            last_proposal=next(e for e in reversed(h.events) if e['kind']==4)
            assert not any(e['kind']==6 and e['rtl_cycle']>last_proposal['rtl_cycle'] for e in h.events)
        if spec['id']=='stopped_host':
            assert h.watchdog_cycle is not None
            abort=next(e for e in h.events if e['kind']==8)
            assert h.watchdog_cycle<abort['rtl_cycle']
        # Confirm C boundary timestamps really refer to sampled wire edges.
        for e in h.events:
            if e['kind'] in (1,2):
                observed=[x['cycle'] for x in h.observer.events if x['event']==('start' if e['kind']==1 else 'stop')]
                assert e['cycle']+h.origin in observed,(spec,e,observed,h.origin)
        trace=dict(spec=spec,report=r,events=h.events,wire_events=h.observer.events,
                   segments=h.observer.segments,violations=h.observer.violations,
                   watchdog_cycle=h.watchdog_cycle,capture_origin=h.origin,
                   controller_results=[dict(request=c.request,acks=c.acks,read_bytes=c.read_bytes,nacked=c.nacked) for c in h.controllers])
        (output/(spec['id']+'.json')).write_text(json.dumps(trace,indent=2)+'\n')
        traces[spec['id']]=trace
        results.append(dict(id=spec['id'],passed=True,report=r))
        dut._log.info('PASS EEPROM C host %s %s',spec['id'],r)
    comparisons=[]
    for personality in ('instant','busy'):
        def wire(name):return [(s['bytes'],s['acks']) for s in traces[name]['segments']]
        assert wire('paired_'+personality)==wire('fixed_'+personality)
        comparisons.append(dict(paired='paired_'+personality,fixed='fixed_'+personality,wire_bytes_acks_equal=True))
    (output/'metrics.json').write_text(json.dumps(dict(status='passed',cases=results,comparisons=comparisons),indent=2)+'\n')
