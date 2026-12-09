# SPDX-License-Identifier: Apache-2.0
"""Run the actual synchronous loader in a subprocess against public-pin RTL."""
import json,os,socket,subprocess,sys
from pathlib import Path
import cocotb
from cocotb.triggers import Timer
from cocotb.utils import get_sim_time

@cocotb.test()
async def sdk_loader_to_rtl(dut):
    flex=os.environ.get('BOARD_PROFILE', 'legacy-v1')!='legacy-v1'
    engine=int(os.environ.get('BOARD_ENGINE','0'))
    pico_mask=0 if flex else 7
    output=Path(os.environ['BOARD_OUTPUT']);output.mkdir(parents=True,exist_ok=True)
    sock=Path('/tmp')/('board-loader-'+str(os.getpid())+'.sock')
    server=socket.socket(socket.AF_UNIX);server.bind(str(sock));server.listen(1);server.settimeout(30)
    env=dict(os.environ,BOARD_SOCKET=str(sock))
    log=(output/'client.log').open('w')
    child=subprocess.Popen([sys.executable,'-m','experiments.asic_board_loader.client'],env=env,stdout=log,stderr=subprocess.STDOUT)
    dut.clk.value=0;dut.rst_n.value=0;dut.ena.value=0;dut.ui_in.value=0;dut.uio_in.value=0
    await Timer(1,unit='ns')
    state=dict(pico_oe=0,clock_owned=False,ui=0,uio=0,ui_direction=0,inject='none',ack_latched=0)
    rows=[];rpc=[];report=None;connection=None;stream=None
    def sample():
        return dict(t_ps=int(get_sim_time(unit='ps')),clk=int(dut.clk.value),rst_n=int(dut.rst_n.value),
            ena=int(dut.ena.value),ui_in=int(dut.ui_in.value),uio_in=int(dut.uio_in.value),
            uo_out=int(dut.uo_out.value),uio_out=int(dut.uio_out.value),uio_oe=int(dut.uio_oe.value),
            pico_oe=state['pico_oe'],clock_owned=state['clock_owned'])
    def record():
        row=sample()
        if not rows or any(row[k]!=rows[-1][k] for k in row if k!='t_ps'):rows.append(row)
        assert not row['pico_oe'] & row['uio_oe'], 'simultaneous ASIC/Pico drive ownership'
    try:
        connection,_=server.accept();connection.settimeout(30);stream=connection.makefile('rwb',buffering=0)
        while True:
            line=stream.readline()
            if not line:raise RuntimeError('loader client ended before finish')
            request=json.loads(line);op=request['op'];response=dict(id=request['id']);value=None
            if op=='write':
                name=request['name'];v=request['value']
                if name=='uio_oe_pico':
                    assert v in (0,pico_mask),'loader attempted forbidden drive mask';state['pico_oe']=v
                elif name=='ui_in':state['ui']=v;dut.ui_in.value=v
                elif name=='uio_in':state['uio']=v
                else:raise AssertionError('unsupported write')
            elif op=='read':
                name=request['name'];s=sample()
                value=state['pico_oe'] if name=='uio_oe_pico' else s[name]
                if state['inject']=='ownership_wrong' and name=='uio_oe_pico':value=0x17
                if state['inject']=='ack_stuck' and name==('uo_out' if flex else 'uio_out'):
                    shift=0 if flex else 3;value=(value&~(1<<shift))|(state['ack_latched']<<shift)
            elif op=='direction':
                if request['port']=='ui':state['ui_direction']|=1<<request['index']
                else:
                    assert request['index']>=(0 if flex else 3) and request['value']==0
                    state['pico_oe']&=~(1<<request['index'])
            elif op=='pull':assert request['port']=='uio' and request['index']>=(0 if flex else 3) and request['value'] is None
            elif op=='clock_owned':state['clock_owned']=request['value']
            elif op=='clock':
                assert state['clock_owned']
                if request['value'] and int(dut.rst_n.value):
                    assert state['pico_oe']==pico_mask and state['ui_direction']==255
                dut.clk.value=request['value']
            elif op=='reset':dut.rst_n.value=request['value']
            elif op=='select':
                assert int(dut.rst_n.value)==0 and int(dut.clk.value)==0
                dut.ena.value=1;state['pico_oe']=0;value=True
            elif op=='wait':await Timer(request['ms'],unit='ms')
            elif op=='checkpoint':value=sample()
            elif op=='inject':
                state['inject']=request['kind'];state['ack_latched']=(int(dut.uo_out.value)&1) if flex else (int(dut.uio_out.value)>>3&1)
                if request['kind']=='actual_ownership_wrong':state['pico_oe']=8<<(engine*4)
            elif op=='finish':report=request['report']
            else:raise AssertionError(op)
            # The external drive changes when either Pico data or its enable changes.
            dut.uio_in.value = state['uio'] & state['pico_oe']
            await Timer(1,unit='ns');record()
            response['value']=value
            rpc.append(dict(request=request,response=response,t_ps=int(get_sim_time(unit='ps'))))
            stream.write((json.dumps(response)+'\n').encode());stream.flush()
            if op=='finish':break
        child.wait(timeout=10);assert child.returncode==0
        names={r['name']:r for r in report}
        for name in (() if flex else ('stop_releases_protocol_pins','stopped_clock_reset_masks_outputs','short_image_invalid_tail_fault_cleanup','ack_timeout_cleanup','ownership_cleanup','changed_project_cleanup')):
            assert names[name]['pins']['uio_oe']&0xF0==0
        for name in (() if flex else ('short_image_invalid_tail_fault_cleanup','ack_timeout_cleanup','ownership_cleanup','changed_project_cleanup')):
            p=names[name]['pins'];assert p['rst_n']==0 and p['clk']==0 and p['pico_oe']==0
        (output/'result.json').write_text(json.dumps(dict(status='passed',hardware_profile=os.environ.get('BOARD_PROFILE','legacy-v1'),engine=engine,report=report),indent=2)+'\n')
    finally:
        if child.poll() is None:child.terminate();child.wait(timeout=5)
        if stream is not None:stream.close()
        if connection is not None:connection.close()
        log.close();server.close();sock.unlink(missing_ok=True)
        (output/'pins.json').write_text(json.dumps(rows,indent=2)+'\n')
        (output/'rpc.json').write_text(json.dumps(rpc,indent=2)+'\n')
