# SPDX-License-Identifier: Apache-2.0
"""Free-running RTL clock during explicit modeled board/host time.

Python socket wall time is not mapped to physical elapsed time. Every modeled
API access advances 250 ns; explicit host delays advance full continuous time.
The I2C waveform is a controller/target test vector, not a Linux or MCP model.
"""
import json, os, socket, subprocess, sys
from pathlib import Path
from experiments.continuous_board.clock_contract import DEFAULT,expected
import cocotb
from cocotb.triggers import Timer, Edge, First
from cocotb.utils import get_sim_time


@cocotb.test()
async def continuous_controller(dut):
    clock=expected(os.environ.get('BOARD_CLOCK_PROFILE',DEFAULT))
    flex=os.environ.get('BOARD_PROFILE','legacy-v1')!='legacy-v1';engine=int(os.environ.get('BOARD_ENGINE','0'))
    shift=engine*4 if flex else 4;pico_mask=0 if flex else 7
    mapping=((2,0,5,3) if engine==0 else (6,4,1,7)) if os.environ.get('BOARD_PROFILE')=='flex-v3' else tuple(shift+p for p in range(4))
    p2_mask=1<<mapping[2]
    output=Path(os.environ['BOARD_OUTPUT']); output.mkdir(parents=True,exist_ok=True)
    server=socket.socket(socket.AF_INET); server.bind(('127.0.0.1', 0)); server.listen(1); server.settimeout(30)
    log=(output/'client.log').open('w')
    case_log=(output/'cases.jsonl').open('w')
    command=json.loads(os.environ['CLIENT_COMMAND'])+[str(server.getsockname()[1]),os.environ['PAYLOAD']]
    child=subprocess.Popen(command,stdout=case_log,stderr=log)
    dut.manual_clk.value=0; dut.pwm_enabled.value=0; dut.rst_n.value=0
    dut.ena.value=0; dut.ui_in.value=0; dut.uio_in.value=(1<<mapping[0])|(1<<mapping[1])
    await Timer(1,unit='ns')
    state=dict(pico_oe=0,clock_owned=False,ui_direction=0,host=0,bus=3,inject='none')
    rows=[]; rpc=[]; bus_rows=[]; event_rows=[]; output_rows=[]; streams=[]; tasks=[]
    state['tick_offset']=0; state['max_mode']=False
    def sample():
        return dict(t_ps=int(get_sim_time(unit='ps')),clk=int(dut.clk.value),rst_n=int(dut.rst_n.value),
            ena=int(dut.ena.value),ui_in=int(dut.ui_in.value),uio_in=int(dut.uio_in.value),
            uo_out=int(dut.uo_out.value),uio_out=int(dut.uio_out.value),uio_oe=int(dut.uio_oe.value),
            pwm=int(dut.pwm_enabled.value),edges=int(dut.rising_edges.value),pico_oe=state['pico_oe'])
    def drive(): dut.uio_in.value=sum(((state['bus']>>p)&1)<<mapping[p] for p in range(4))|(state['host']&state['pico_oe'])
    def record():
        row=sample(); rows.append(row)
        assert not row['pico_oe'] & row['uio_oe'], 'conflicting output enables'
    async def observe_event():
        previous=int(dut.uio_out.value)&p2_mask
        while True:
            await Edge(dut.uio_out)
            await Timer(1,unit='ps')
            current=int(dut.uio_out.value)&p2_mask
            if current != previous:
                event_rows.append(sample())
                previous=current
    tasks.append(cocotb.start_soon(observe_event()))
    async def observe_outputs():
        while True:
            await First(dut.uio_out.value_change, dut.uio_oe.value_change)
            await Timer(1,unit='ps')
            output_rows.append(sample())
    tasks.append(cocotb.start_soon(observe_outputs()))
    async def bus(delay):
        await Timer(delay,unit='us')
        async def put(value, label=''):
            state['bus']=value; drive()
            bus_rows.append(dict(t_ps=int(get_sim_time(unit='ps')),drive=value,label=label))
            await Timer(6,unit='us')
        async def start():
            await put(1); await put(3); await put(2,'start'); await put(0)
        async def byte(value,label):
            for index in range(7,-1,-1):
                bit=value>>index&1
                await put(bit); await put(bit|2)
            await put(0); await put(2,'ack '+label); await put(0)
        await start(); await byte(0x40,'write address'); await byte(0x0e,'pointer')
        await start(); await byte(0x41,'read address'); await byte(0,'data zero')
        for index in range(8):
            await put(2); await put(0,'data one fall %d'%(index+1))
        await put(1); await put(3,'controller nack'); await put(0); await put(2); await put(3,'stop')
    try:
        connection,_=server.accept(); connection.settimeout(30)
        stream=connection.makefile('rwb',buffering=0); streams=[stream,connection]
        while True:
            line=stream.readline()
            if not line: raise RuntimeError('client stopped without finish')
            request=json.loads(line); op=request['op']; value=None
            if op=='write':
                name=request['name'];v=request['value']
                if name=='uio_oe_pico': assert v in (0,pico_mask);state['pico_oe']=v;drive()
                elif name=='ui_in': dut.ui_in.value=v
                elif name=='uio_in':state['host']=v;drive()
                else: raise AssertionError(name)
            elif op=='read':
                name=request['name']; value=state['pico_oe'] if name=='uio_oe_pico' else sample()[name]
                if state['inject']=='ack_stuck' and name==('uo_out' if flex else 'uio_out'):
                    mask=1 if flex else 8;value=(value&~mask)|state['stuck_ack']
            elif op=='direction':
                if request['port']=='ui':state['ui_direction']|=1<<request['index']
                else:assert request['index']>=(0 if flex else 3) and request['value']==0;state['pico_oe']&=~(1<<request['index'])
            elif op=='pull':assert request['port']=='uio' and request['index']>=(0 if flex else 3) and request['value'] is None
            elif op=='clock_owned':state['clock_owned']=request['value']
            elif op=='clock':assert not int(dut.pwm_enabled.value);dut.manual_clk.value=request['value']
            elif op=='reset':dut.rst_n.value=request['value']
            elif op=='select':
                assert not int(dut.rst_n.value);dut.ena.value=1;state['pico_oe']=0;state['bus']=3;drive()
            elif op=='wait':await Timer(request['ms'],unit='ms')
            elif op=='wait_us':await Timer(request['us'],unit='us')
            elif op=='ticks_us':value=(int(get_sim_time(unit='us'))+state['tick_offset'])%(1<<30)
            elif op=='wrap_next':state['tick_offset']=(1<<30)-int(get_sim_time(unit='us'))-request['in_us']
            elif op=='pwm':
                assert int(dut.rst_n.value)==0, 'clock-source handover must be under reset'
                assert request['frequency']==clock['frequency_hz'] and request['duty']==32768 and request['max_rp']==133_000_000
                dut.pwm_enabled.value=1
            elif op=='stop_pwm':dut.pwm_enabled.value=0;dut.manual_clk.value=0
            elif op=='frequency':value=clock['frequency_hz']-1_000_000 if state['inject']=='wrong_frequency' else clock['frequency_hz']
            elif op=='launch_bus':tasks.append(cocotb.start_soon(bus(request['delay_us'])))
            elif op=='max_idle':dut.uio_in.value=0xff & ~1
            elif op=='max_frame':
                start=int(get_sim_time(unit='ns'));dut.uio_in.value=0x7e
                word=0; bits=[]
                for index in range(32):
                    await Timer(3200,unit='ns');dut.uio_in.value=0x7f
                    bit=(int(dut.uio_out.value)>>5)&1
                    assert int(dut.uio_oe.value)&32, 'sensor SO not enabled'
                    word=(word<<1)|bit; bits.append(dict(t_ns=int(get_sim_time(unit='ns')),bit=bit,oe=int(dut.uio_oe.value)))
                    await Timer(3200,unit='ns');dut.uio_in.value=0x7e
                await Timer(3200,unit='ns');dut.uio_in.value=0xfe
                await Timer(3200,unit='ns')
                assert not int(dut.uio_oe.value)&32, 'sensor SO not released'
                value=dict(word=word,bits=bits,start_ns=start,end_ns=int(get_sim_time(unit='ns')))
                bus_rows.append(dict(kind='max31855',**value))
            elif op=='checkpoint':value=sample()
            elif op=='inject':
                state['inject']=request['kind'];state['stuck_ack']=int(dut.uo_out.value)&1 if flex else int(dut.uio_out.value)&8
                if request['kind']=='actual_ownership_wrong':state['pico_oe']=8<<shift;drive()
            elif op!='finish':raise AssertionError(op)
            await Timer(250,unit='ns');record()
            response=dict(id=request['id'],value=value)
            rpc.append(dict(request=request,response=response,t_ps=int(get_sim_time(unit='ps'))))
            stream.write((json.dumps(response)+'\n').encode())
            if op=='finish':break
        child.wait(timeout=10); assert child.returncode==0
        case_log.close()
        report=dict(request['report'])
        if report.get('case_stream') == 'jsonl-v1':
            with (output/'cases.jsonl').open() as entries:
                report['cases'] = [json.loads(line) for line in entries]
        (output/'result.json').write_text(json.dumps(dict(status='passed',clock_profile=clock['clock_profile'],hardware_profile=os.environ.get('BOARD_PROFILE','legacy-v1'),engine=engine,report=report),indent=2)+'\n')
    finally:
        if child.poll() is None:
            try:child.wait(timeout=2)  # retain a final interpreter traceback
            except subprocess.TimeoutExpired:child.terminate();child.wait(timeout=5)
        for task in tasks:
            if not task.done(): task.cancel()
        for stream in streams:stream.close()
        case_log.close();log.close();server.close()
        for name,values in (('pins',rows),('rpc',rpc),('bus',bus_rows),('events',event_rows),('outputs',output_rows)):
            (output/(name+'.json')).write_text(json.dumps(values,indent=2)+'\n')
