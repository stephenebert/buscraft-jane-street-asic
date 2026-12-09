# SPDX-License-Identifier: Apache-2.0
"""Real QEMU I2C requests coupled to public flex-v3 pins; digital time only."""
import json,os,socket,subprocess,sys
from pathlib import Path
import cocotb
from cocotb.triggers import Timer,FallingEdge,ValueChange,First
from cocotb.utils import get_sim_time
from experiments.stalled_host.flex_program import firmware

def absolute():return int(get_sim_time(unit='ps'))
def save(path,value):Path(path).write_text(json.dumps(value,indent=2)+'\n')
class Bench:
    def __init__(self,dut,output,isolated=False):
        self.d=dut;self.output=Path(output);self.isolated=isolated;self.zero=None
        self.rows=[];self.startup_rows=[];self.events=[];self.rpc=[];self.transfers=[];self.host=[];self.last=None
        self.first_hold=None;self.failure=None;self.finished=False;self.external=255;self.req=0
        self.plan=json.loads(Path(os.environ['SHR_PLAN']).read_text())
        self.spec=next(x for x in self.plan['cases'] if x['id']==os.environ['SHR_CASE'])
        self.d.ui_in.value=0;self.d.external.value=255;self.d.rst_n.value=0;self.d.ena.value=1
    def time(self):return absolute()-self.zero if self.zero is not None else None
    def event(self,event,value=0):self.events.append(dict(t_ps=self.time(),event=event,value=value))
    def row(self):
        return {name:int(getattr(self.d,name).value) for name in ('ui_in','uo_out','uio_out','uio_oe','external','uio_in','rst_n','ena')}
    def record(self,force=False):
        row=self.row()
        if self.zero is None:
            self.startup_rows.append(dict(t_ps=absolute(),**row));return
        if force or row!=self.last:
            new=dict(t_ps=self.time(),**row)
            if self.rows and self.rows[-1]['t_ps']==new['t_ps']:self.rows[-1]=new
            else:self.rows.append(new)
            self.last=row
    async def monitor(self):
        while True:
            await ValueChange(self.d.observation);await Timer(1,unit='ps');self.record()
    async def wait_to(self,time):
        delay=time-self.time()
        if delay<0:raise AssertionError('declared timing overrun')
        if delay:await Timer(delay,unit='ps')
    async def frame(self,e,transport,nibble,arm=False):
        await FallingEdge(self.d.clk)
        fields=(nibble<<4)|(e<<3)|(transport<<1)
        self.d.ui_in.value=fields|self.req
        await FallingEdge(self.d.clk);self.req^=1;self.d.ui_in.value=fields|self.req
        if arm:self.zero=absolute();await Timer(1,unit='ps');self.record(force=True)
        self.host.append(dict(t_ps=self.time(),absolute_t_ps=absolute(),engine=e,transport=transport,nibble=nibble))
        for _ in range(31):
            await FallingEdge(self.d.clk)
            if int(self.d.uo_out.value)&1==self.req:return
        raise AssertionError('public loader ACK timeout')
    async def command(self,e,op,data,arm=False):
        for transport,nibble in ((0,data&15),(1,data>>4),(2,op)):
            await self.frame(e,transport,nibble,arm and transport==2)
    async def routes(self,e,value):
        for logical in range(4):
            await self.command(e,1,(value>>(logical*4))&15);await self.command(e,3,0x10+logical)
        await self.command(e,3,0x14)
        for logical in range(4):
            await self.frame(e,3,logical+2)
            if (int(self.d.uo_out.value)>>1)&15 != (value>>(logical*4))&15:raise AssertionError('route readback')
    async def initialize(self):
        await Timer(300000,unit='ps');self.d.rst_n.value=1;await Timer(300000,unit='ps')
        for e in (0,1):await self.routes(e,0)
        program=firmware()
        for e in (0,1):await self.routes(e,program['routes'][e])
        for e in (0,1):
            for op,value in ((3,0),(3,2),(0,0)):await self.command(e,op,value)
            for word in program['engines'][e]['words']:
                await self.command(e,1,word&255);await self.command(e,2,word>>8)
        await self.command(1,3,1);await self.command(0,3,1,arm=True)
        await self.wait_to(100000000)
    def drive(self,pin,level):
        if level:self.external|=1<<pin
        else:self.external&=~(1<<pin)
        self.d.external.value=self.external
    async def rise_scl(self):
        self.drive(4,1);await Timer(1,unit='ps')
        # A physical controller may have its own stretch limit; this fixture's
        # 25ms limit is longer than the declared16ms hardware operation budget.
        timeout=absolute()+25000000000
        while not (int(self.d.uio_in.value)&16):
            await First(ValueChange(self.d.uio_in),Timer(timeout-absolute(),unit='ps'))
            if absolute()>=timeout and not(int(self.d.uio_in.value)&16):raise AssertionError('controller stretch timeout')
    async def transaction(self,msg,retry=False):
        if msg.get('addr')!=32 or msg.get('flags',0)&~0x200 or not isinstance(msg.get('data'),list) or len(msg['data'])!=2 or not all(type(v) is int and 0<=v<256 for v in msg['data']):raise ValueError('unsupported real kernel message')
        begin=self.time();acks=[]
        self.drive(6,1);self.drive(4,1);await Timer(5000000,unit='ps')
        self.drive(6,0);await Timer(5000000,unit='ps');self.drive(4,0)
        for value in [msg['addr']<<1,*msg['data']]:
            for bit in range(7,-1,-1):
                self.drive(6,(value>>bit)&1);await Timer(5000000,unit='ps')
                await self.rise_scl();await Timer(5000000,unit='ps');self.drive(4,0)
            await Timer(2000000,unit='ps');self.drive(6,1);await Timer(3000000,unit='ps')
            await self.rise_scl();await Timer(2500000,unit='ps')
            nack=(int(self.d.uio_in.value)>>6)&1;acks.append(nack);self.event('retry_ack' if retry else 'ack',nack)
            await Timer(2500000,unit='ps');self.drive(4,0)
            if nack:break
        self.drive(4,0);self.drive(6,0);await Timer(5000000,unit='ps');await self.rise_scl()
        await Timer(5000000,unit='ps');self.drive(6,1);await Timer(1,unit='ps')
        self.event('retry_stop' if retry else 'stop')
        status=-5 if any(acks) else 1
        self.transfers.append(dict(begin_ps=begin,end_ps=self.time(),msg=msg,acks=acks,status=status,retry=retry))
        return status
    async def next_hold(self):
        while int(self.d.uio_oe.value)&16:await ValueChange(self.d.uio_oe)
        while not(int(self.d.uio_oe.value)&16):await ValueChange(self.d.uio_oe)
        await Timer(1,unit='ps')
        return self.time()
    async def approvals(self,retry=False):
        process=None;reader=None;parent=None
        if not retry:
            parent,child=socket.socketpair()
            command=[sys.executable,str(Path(__file__).with_name('approval_client.py')),'--fd',str(child.fileno()),'--offsets',json.dumps(self.spec['responses_us'])]
            process=subprocess.Popen(command,pass_fds=(child.fileno(),),stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            child.close();reader=parent.makefile('rwb',buffering=0)
            self.event('approval_channel_open',process.pid)
        try:
            for stage in range(1,4):
                held=await self.next_hold()
                if self.first_hold is None:self.first_hold=held;self.event('first_hold')
                self.event('retry_hold' if retry else 'hold',stage)
                if retry:when=held+self.plan['retry_response_delay_ps']
                else:
                    request=dict(stage=stage)
                    try:
                        reader.write((json.dumps(request)+'\n').encode())
                        line=reader.readline()
                    except (BrokenPipeError, ConnectionResetError):
                        # A peer closing with unread request bytes may reset
                        # the socket. Both outcomes mean no approval arrived.
                        # The separate exit-code check still rejects a crash.
                        line=b''
                    if not line:
                        self.event('approval_channel_eof',stage);self.event('disconnect_begin',stage)
                        break
                    reply=json.loads(line)
                    if reply['stage']!=stage:raise AssertionError('approval stage mismatch')
                    when=self.first_hold+reply['offset_us']*1000000
                    self.events.append(dict(t_ps=self.time(),event='approval_channel_reply',value=stage,payload=reply))
                await self.wait_to(when)
                self.event('response_begin' if not retry else 'retry_response_begin',stage)
                await self.command(1,3,5)
                self.event('response' if not retry else 'retry_response',stage)
        finally:
            if reader:reader.close()
            if parent:parent.close()
            if process:
                stdout,stderr=process.communicate(timeout=10)
                self.events.append(dict(t_ps=self.time(),event='approval_client_exit',value=process.returncode,stdout=stdout.decode(),stderr=stderr.decode()))
                if process.returncode:raise AssertionError('approval client failed')
    async def reconnect(self):
        await self.wait_to(self.first_hold+self.plan['stale_offset_ps']);self.event('disconnect_end')
        self.event('stale_begin');await self.command(1,3,5)
        await Timer(self.plan['stale_observation_ps'],unit='ps');self.event('stale_end')
        await self.wait_to(self.first_hold+self.plan['rearm_offset_ps']);self.event('rearm_begin')
        await self.command(1,3,0);await self.command(1,3,1);self.event('rearm_end')
    def save(self,name):
        self.record(force=True)
        save(self.output/name,dict(schema='application-recovery-paths-observations-v1',case=self.spec,isolated=self.isolated,finished=self.finished,failure=self.failure,
            zero_absolute_ps=self.zero,end_ps=self.time(),first_hold_ps=self.first_hold,pin_rows=self.rows,startup_rows=self.startup_rows,events=self.events,rpc=self.rpc,transfers=self.transfers,loader=self.host,
            program=firmware(),plan=self.plan,limits=self.plan['limits']))

@cocotb.test()
async def linux_kernel_bridge(dut):
    output=Path(os.environ['LINUX_OUTPUT']);output.mkdir(exist_ok=True)
    b=Bench(dut,output);monitor=cocotb.start_soon(b.monitor());listener=connection=None
    try:
        await b.initialize()
        listener=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);listener.bind(os.environ['LINUX_BRIDGE_SOCKET']);listener.listen(1)
        save(output/'socket-ready.json',dict(t_ps=b.time()))
        connection,_=listener.accept();connection.settimeout(60);stream=connection.makefile('rwb',buffering=0)
        attempt=0
        while True:
            line=stream.readline()
            if not line:raise RuntimeError('unexpected Linux transport EOF')
            request=json.loads(line);b.rpc.append(dict(t_ps=b.time(),direction='request',payload=request))
            reply=dict(id=request['id'],status=0,irq=0)
            if request['op']=='xfer':
                if len(request['msgs'])!=1 or attempt>1:raise ValueError('unexpected transfer shape/count')
                retry=bool(attempt)
                if retry:b.event('retry_begin')
                approvals=cocotb.start_soon(b.approvals(retry))
                reply['status']=await b.transaction(request['msgs'][0],retry)
                await approvals;reply['data']=[[]];attempt+=1
            elif request['op']=='irq':await b.reconnect()
            elif request['op']=='finish':
                if attempt!=2:raise AssertionError('both real kernel transfers required')
                await b.wait_to(b.plan['end_ps']);b.finished=True
            else:raise ValueError('unexpected RPC')
            b.rpc.append(dict(t_ps=b.time(),direction='response',payload=reply))
            b.save('observations.json')
            stream.write((json.dumps(reply)+'\n').encode())
            if b.finished:break
        stream.close()
    except Exception as error:b.failure=repr(error);raise
    finally:
        b.save('observations.json');monitor.cancel()
        if connection:connection.close()
        if listener:listener.close()

@cocotb.test()
async def isolated_uart_reference(dut):
    b=Bench(dut,os.environ['LINUX_OUTPUT'],isolated=True);monitor=cocotb.start_soon(b.monitor())
    try:
        await b.initialize();await b.wait_to(b.plan['end_ps']);b.finished=True
    except Exception as error:b.failure=repr(error);raise
    finally:b.save('isolated.json');monitor.cancel()
