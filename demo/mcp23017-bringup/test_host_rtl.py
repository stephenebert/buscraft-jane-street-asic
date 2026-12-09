"""Same portable C host and Linux controller through public board-wrapper pins.

Ideal 20MHz RTL; explicit loader GPIO/complete CAP2-word costs. This is not
RP2040 execution, physical PIO/DMA arbitration, analog pads or board timing.
"""
import ctypes
import json
import os
from pathlib import Path
import cocotb
from cocotb.task import bridge,resume
from cocotb.triggers import Event,Timer
from test_eeprom_breakpoint import Controller
NOW=ctypes.CFUNCTYPE(ctypes.c_uint64,ctypes.c_void_p)
DELAY=ctypes.CFUNCTYPE(None,ctypes.c_void_p,ctypes.c_uint32)
READ=ctypes.CFUNCTYPE(ctypes.c_uint32,ctypes.c_void_p)
WRITE=ctypes.CFUNCTYPE(None,ctypes.c_void_p,ctypes.c_uint32,ctypes.c_uint32)
WORD=ctypes.CFUNCTYPE(ctypes.c_uint32,ctypes.c_void_p,ctypes.c_uint32)
EVENT=ctypes.CFUNCTYPE(None,ctypes.c_void_p,ctypes.c_uint32,ctypes.c_uint64,ctypes.c_uint32)
CREAD=ctypes.CFUNCTYPE(ctypes.c_int,ctypes.c_void_p,ctypes.c_uint8,ctypes.POINTER(ctypes.c_uint8))
CIRQ=ctypes.CFUNCTYPE(ctypes.c_int,ctypes.c_void_p)
class Hal(ctypes.Structure):
 _fields_=[('context',ctypes.c_void_p),('now_us',NOW),('delay_us',DELAY),('read_gpio',READ),('write_gpio',WRITE),('available',READ),('word',WORD),('capture_loss',READ),('event',EVENT)]
class ControllerHal(ctypes.Structure):
 _fields_=[('context',ctypes.c_void_p),('read16',CREAD),('irq_pending',CIRQ)]
CASES=[]
for fixed in (False,True):
 for policy in (1,2):
  for paired in (True,False):
   CASES.append(dict(id=('fixed' if fixed else 'old')+('_clear' if policy==1 else '_preserve')+('_paired' if paired else '_single'),fixed=fixed,policy=policy,mask=3 if paired else policy))
CASES += [dict(id='stale_paired',policy=1,mask=3,stale=1,error=9),dict(id='stale_single',policy=1,mask=1,stale=1,error=9),
 dict(id='capture_loss',policy=1,mask=3,loss=True,error=7),dict(id='ack_timeout',policy=1,mask=3,ack_stuck=True,error=3),
 dict(id='stopped_host',policy=1,mask=3,stall=14000,error=2),dict(id='slower_hal',policy=1,mask=3,fixed=True,word_cost=4,gpio_cost=20),
 dict(id='no_event',policy=1,mask=3,fixed=True,input=0),dict(id='no_dump',policy=1,mask=3,dump=0),
 dict(id='old_no_event',policy=1,mask=3,input=0),dict(id='fixed_no_dump',policy=1,mask=3,fixed=True,dump=0)]

class Controller16(Controller):
 def _add(self,value,count=100,wait_scl=False,kind=None):
  # RP2040 SDK programs >=300ns transmit hold. Preserve each 5us low
  # phase while separating falling SCL from changed SDA by 350ns.
  if self.actions:
   old=self.actions[-1][0]
   if old&2 and not(value&2) and (old^value)&1:
    self.actions.append((old&1,7,False,'sda_hold'));count-=7
  super()._add(value,count,wait_scl,kind)
 def __init__(self,reg):super().__init__(dict(addr=0x20,tx=[reg],op='write_read',read_len=1))
 def _read(self):
  for byte in range(2):
   for _ in range(8):self._add(1);self._add(3,wait_scl=True,kind='sample_read')
   bit=int(byte==1);self._add(bit);self._add(bit|2,wait_scl=True);self._add(1)

class PublicPins:
 def __init__(self,dut,harness):
  self.dut=dut;self.h=harness;self.cycles=0;self.external_value=3
  for name in ('clk20','pll_locked','reset_n','loader_data','loader_command','loader_request','policy','peer_sda_low','peer_scl_low','peer_irq_low'):getattr(dut,name).value=0
  dut.pll_locked.value=1
 def resolved_pins(self):return int(self.dut.sda.value)|(int(self.dut.scl.value)<<1)|(int(self.dut.irq_n.value)<<2)|(int(self.dut.policy.value)<<3)
 def set_external(self,value,mask=3):
  assert mask==3
  self.external_value=value&3;self.dut.peer_sda_low.value=not(value&1);self.dut.peer_scl_low.value=not(value&2)
 async def cycle(self,count):
  for _ in range(count):
   self.dut.clk20.value=0;await Timer(24,unit='ns');self.dut.clk20.value=1;await Timer(1,unit='ns');self.cycles+=1
   self.h.observe('rtl')
   if self.h.controller is not None and not self.h.controller.done and not self.h.transport_timeout:
    if self.h.deadline is not None and self.cycles>=self.h.deadline:
     self.h.transport_timeout=True;self.h.read_done.set()
    else:self.h.controller.step(self)
   await Timer(1,unit='ns');self.h.observe('controller');self.h.sample();self.h.pads=self.resolved_pins()
   if self.h.controller is not None and self.h.controller.done and not self.h.read_done.is_set():self.h.read_done.set()
   await Timer(24,unit='ns')
  self.h.refresh()

class Harness:
 def __init__(self,dut,spec):
  self.spec=spec;self.controller=None;self.controllers=[];self.controller_results=[]
  self.triggered=Event();self.read_done=Event();self.started=False;self.done=False;self.aborted=False;self.transport_timeout=False;self.deadline=None
  self.outputs=0;self.clock_us=0;self.gpio_snapshot=0;self.pads=7;self.errors=[]
  self.words=[];self.partial=0;self.sample_count=0;self.loss=0;self.origin=None
  self.events=[];self.changes=[];self.irq_edges=[];self.last_value=None;self.capture=bytearray();self.watchdog=None
  self.pins=PublicPins(dut,self)
  self.lib=ctypes.CDLL(os.environ['MCP_HOST_LIBRARY'])
  self.lib.fixture_run.argtypes=[Hal]+[ctypes.c_uint]*6;self.lib.fixture_run.restype=ctypes.c_int
  self.lib.fixture_field.argtypes=[ctypes.c_uint];self.lib.fixture_field.restype=ctypes.c_uint64
  self.lib.controller_run.argtypes=[ControllerHal]+[ctypes.c_uint]*3;self.lib.controller_run.restype=ctypes.c_int
  self.lib.controller_field.argtypes=[ctypes.c_uint];self.lib.controller_field.restype=ctypes.c_int64
  self.callbacks=(NOW(lambda _:self.clock_us),DELAY(self.safe_delay),READ(self.safe_read),WRITE(self.safe_write),READ(lambda _:len(self.words)),WORD(self.safe_word),READ(lambda _:self.loss),EVENT(self.safe_event))
  self.hal=Hal(None,*self.callbacks)
  self.ccallbacks=(CREAD(self.safe_read16),CIRQ(lambda _:int(not(self.pads&4))))
  self.chal=ControllerHal(None,*self.ccallbacks)
 def refresh(self):
  self.clock_us=self.pins.cycles//20;self.pads=self.pins.resolved_pins()
  self.gpio_snapshot=self.outputs|(int(self.pins.dut.loader_acknowledge.value)<<11)|(int(self.pins.dut.status.value)<<12)|(int(self.done)<<22)|((self.pads&3)<<26)
 def packed(self):
  d=self.pins.dut;return (self.pins.resolved_pins()&3)|(((self.outputs>>21)&1)<<2)|(int(d.clock_probe.value)<<3)|(int(self.done)<<4)|(int(d.irq_n.value)<<5)|(int(d.policy.value)<<6)|(int(d.reset_n.value)<<7)
 def observe(self,stage):
  v=self.packed();old=self.last_value
  if old!=v:
   self.changes.append(dict(cycle=self.pins.cycles,stage=stage,value=v))
   if old is not None and (old^v)&32:self.irq_edges.append(dict(cycle=self.pins.cycles,level=(v>>5)&1,reset=(v>>7)&1))
   self.last_value=v
  if int(self.pins.dut.status.value)&64 and self.watchdog is None:self.watchdog=self.pins.cycles
 def sample(self):
  if not self.started:return
  if self.sample_count>=320000:self.loss|=2;return
  self.partial|=(self.pins.resolved_pins()&3)<<(2*(self.sample_count%16))
  if self.sample_count%2==0:self.capture.append(self.packed())
  self.sample_count+=1
  if self.sample_count%16==0:self.words.append(self.partial);self.partial=0
 def safe_read(self,_):return (1<<18) if self.errors else self.gpio_snapshot&~(1<<11) if self.spec.get('ack_stuck') else self.gpio_snapshot
 def safe_delay(self,_,us):
  try:self.delay(us)
  except BaseException as e:self.errors.append(repr(e))
 def safe_write(self,_,mask,value):
  try:self.write(mask,value)
  except BaseException as e:self.errors.append(repr(e))
 def safe_word(self,_,index):
  try:return self.word(index)
  except BaseException as e:self.errors.append(repr(e));return 0
 def safe_event(self,_,kind,cycle,value):
  self.events.append(dict(kind=kind,cycle=cycle,value=value,rtl_cycle=self.pins.cycles,pads=self.pads))
  if kind==4 and value&512 and self.spec.get('loss'):self.loss|=1
 def safe_read16(self,_,reg,buffer):
  try:
   values=self.read16(reg)
   if values is None:return -1
   buffer[0],buffer[1]=values;return 0
  except BaseException as e:self.errors.append(repr(e));return -1
 @resume
 async def delay(self,us):await self.pins.cycle(us*20)
 @resume
 async def write(self,mask,value):
  old=self.outputs;self.outputs=(old&~mask)|(value&mask);d=self.pins.dut
  d.loader_data.value=self.outputs&255;d.loader_command.value=(self.outputs>>9)&3;d.loader_request.value=(self.outputs>>8)&1
  d.reset_n.value=(self.outputs>>20)&1;d.policy.value=(self.outputs>>28)&1
  if self.outputs&(1<<21) and not old&(1<<21):
   self.started=True;self.origin=self.pins.cycles+1;self.deadline=self.origin+260000;self.triggered.set()
  if old&(1<<20) and not self.outputs&(1<<20):
   self.aborted=not self.done # Reset is NOT a controller cancellation signal.
  await self.pins.cycle(self.spec.get('gpio_cost',1))
 @resume
 async def word(self,index):
  value=self.words[index]
  if self.spec.get('word_cost'):await self.pins.cycle(self.spec['word_cost'])
  return value
 @resume
 async def read16(self,reg):
  if self.deadline is not None and self.pins.cycles>=self.deadline:return None
  self.read_done.clear();self.controller=Controller16(reg)
  if self.controllers:self.controller.actions.insert(0,(3,2000,True,'inter_transfer_gap'))
  self.controllers.append(self.controller)
  await self.read_done.wait()
  if self.transport_timeout:return None
  c=self.controller
  assert c.done
  if c.nacked or len(c.read_bytes)!=2:return None
  self.controller_results.append(dict(register=reg,bytes=list(c.read_bytes),acks=list(c.acks),irq_pending=int(not(self.pads&4))))
  return c.read_bytes
 @bridge
 def run_host(self):
  return self.lib.fixture_run(self.hal,self.spec['policy'],self.spec['mask'],self.spec.get('decision',25),self.spec.get('stale',0),self.spec.get('input',1),self.spec.get('stall',0))
 @bridge
 def run_controller(self):return self.lib.controller_run(self.chal,self.spec.get('fixed',False),self.spec.get('dump',1),self.spec.get('input',1))
 async def controller_task(self):
  await self.triggered.wait()
  result=await self.run_controller()
  self.pins.set_external(3);self.done=True;self.refresh();return result
 def report(self):
  hn=['error','model_error','commands','transfers','decisions','commits','pending','generation','elapsed_us','selected','samples']
  cn=['error','delivered','read_count','initial_irq','after_dump_irq','final_irq','complete']
  return dict(host={n:self.lib.fixture_field(i) for i,n in enumerate(hn)},controller={n:self.lib.controller_field(i) for i,n in enumerate(cn)} if self.started else None)

@cocotb.test()
async def portable_mcp_host_board_gate(dut):
 out=Path(os.environ['MCP_HOST_OUTPUT']);results=[];traces={}
 for spec in CASES:
  h=Harness(dut,spec);task=cocotb.start_soon(h.controller_task());ok=await h.run_host()
  if h.started:
   while not task.done() and h.pins.cycles<h.origin+280000:await h.pins.cycle(20)
   assert task.done(),'Controller exceeded declared14ms case budget'
   controller_ok=await task
  else:task.cancel();controller_ok=False
  # Capture real post-cleanup samples too; never pad an imagined MCU frame.
  if h.started:await h.pins.cycle(60)
  r=h.report();trace=dict(spec=spec,report=r,events=h.events,pad_changes=h.changes,irq_edges=h.irq_edges,
   capture_origin_cycle=h.origin,capture_sample_hz=10000000,capture_channel_map=['sda','scl','trigger','clock_probe','done','irq_n','policy','reset_n'],
   watchdog_cycle=h.watchdog,controller_transport_timeout=h.transport_timeout,controller_results=h.controller_results,controller_events=[c.events for c in h.controllers],errors=h.errors)
  (out/(spec['id']+'.json')).write_text(json.dumps(trace,indent=2)+'\n');(out/(spec['id']+'.raw')).write_bytes(h.capture)
  assert not h.errors,(spec,h.errors)
  assert r['host']['error']==spec.get('error',0),(spec,r,h.events[-8:])
  assert bool(ok)==('error' not in spec),(spec,r)
  assert int(dut.reset_n.value)==0 and int(dut.irq_n.value)==1
  assert (h.pins.resolved_pins()&3)==(h.pins.external_value&3), 'Reset must release bus to current controller drive'
  if ok:
   assert controller_ok and r['controller']['error']==0
   expected=int(spec.get('input',1) and (spec.get('fixed') or not spec.get('dump',1) or spec['policy']==2))
   assert r['controller']['delivered']==expected,(spec,r)
   assert r['controller']['final_irq']==int(spec.get('input',1) and spec['policy']==2),(spec,r)
   assert r['host']['transfers']==r['controller']['read_count'] and r['host']['elapsed_us']<10000
  if spec.get('stale'):
   assert r['host']['model_error']==3 and r['host']['generation']==3
   proposal=next(e for e in reversed(h.events) if e['kind']==4)
   assert not any(e['kind'] in (5,6,9) and e['rtl_cycle']>proposal['rtl_cycle'] for e in h.events)
   abort=next(e for e in h.events if e['kind']==8);assert not(abort['pads']&4)
  if spec['id']=='stopped_host':assert h.watchdog is not None and h.watchdog<next(e['rtl_cycle'] for e in h.events if e['kind']==8)
  # Model boundary timestamps refer to actual sampled edges, not CPU notice time.
  for e in h.events:
   if e['kind']==9:
    t=e['cycle']+h.origin
    changes=[x for x in h.changes if x['cycle']==t]
    before=next(x for x in reversed(h.changes) if x['cycle']<t)
    assert before['value']&2 and any(not(x['value']&2) for x in changes),(spec,e,t,changes)
  traces[spec['id']]=trace;results.append(dict(id=spec['id'],passed=True,report=r));dut._log.info('PASS MCP board host %s %s',spec['id'],r)
 comparisons=[]
 for fixed in ('old','fixed'):
  for policy in ('clear','preserve'):
   a=fixed+'_'+policy+'_paired';b=fixed+'_'+policy+'_single'
   assert traces[a]['controller_results']==traces[b]['controller_results']
   comparisons.append(dict(paired=a,single=b,controller_wire_and_irq_equal=True))
 (out/'metrics.json').write_text(json.dumps(dict(status='passed',cases=results,comparisons=comparisons),indent=2)+'\n')
