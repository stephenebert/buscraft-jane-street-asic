"""Independent literal application/wire auditor, without generator or bridge imports."""
import json,re
from pathlib import Path
from experiments.max31855.audit import Trace,Checks,bit,decode_uart
WORDS=['01941400','01951401','ff5c1400']
ROWS=[
'MX_DISPLAY raw=01941400 status=OK faults=NONE issue=NONE thermocouple_mC=25250.0000 ambient_mC=20000.0000',
'MX_DISPLAY raw=01951401 status=FAULT faults=OPEN_CIRCUIT issue=NONE thermocouple_mC=INVALID ambient_mC=UNQUALIFIED',
'MX_DISPLAY raw=ff5c1400 status=OK faults=NONE issue=NONE thermocouple_mC=-10250.0000 ambient_mC=20000.0000']


def audit(folder,autonomous):
    folder=Path(folder);wire=folder/'wire';c=Checks()
    text=(folder/'console.log').read_text().replace('\r','')
    c.check(re.findall(r'^GUEST_EXIT=(\d+)$',text,re.M)==['0'] and text.count('MX_COMPLETE')==1,'guest_completion')
    c.check(not re.search('MX_ERROR|Kernel panic|BUG:|Oops:',text),'guest_failure')
    c.check(re.findall(r'MX_BINDING spi_id=(\S+) driver=(\S+) mode=(\d+) speed_hz=(\d+)',text)==
            [('max31855k','maxim_thermocouple','0','156250')],'real_driver_binding')
    application_rows=re.findall(r'^MX_DISPLAY .*$',text,re.M)
    c.check(application_rows==ROWS,'literal_application_rows')
    c.check(re.findall(r'^MX_PHASE (\S+)$',text,re.M)==['generic'],'application_only_phase')
    c.check('MX_STATE started=3 completed=3 errors=0 busy=0 last_status=0' in text,'kernel_accounting')
    c.check('MX_GENERIC_CLEANUP buffer_enabled=0' in text and 'MX_TRIGGER_AFTER value=NONE' in text,'application_cleanup')
    c.check('MX_GENERIC_END exit=1 signal=0' in text,'application_exit')
    c.check(text.count('MX_GENERIC_ENABLE_BARRIER')==1 and text.index('MX_GENERIC_ENABLE_BARRIER')<text.index('MX_REQUEST SPI 1 4'),'enable_barrier')
    c.check(re.findall(r'^MX_RESPONSE DATA (\d+) (\d+) ([0-9a-f]{8})$',text,re.M)==
            [(str(i+1),'0',v) for i,v in enumerate(WORDS)],'kernel_response_bytes')
    c.check(json.loads((folder/'transfers.json').read_text())==[dict(id=i+1,length=4,received=v,status=0) for i,v in enumerate(WORDS)],'socket_bytes')
    frames=json.loads((wire/'frames.json').read_text());reloads=json.loads((wire/'reloads.json').read_text())
    meta=json.loads((wire/'observed.json').read_text());proof=json.loads((wire/'bridge-proof.json').read_text())
    trace=Trace(wire/'trace.csv');end=proof['end_ns'];epoch=meta['stimulus_epoch_ns']
    c.check(len(frames)==3 and meta['frame_count']==3 and trace.times[-1]==end+2,'trace_inventory')
    c.check(meta['host_writes_during_stimulus']==0,'host_writes_within_reads')
    clock=[int(v) for v in (wire/'clock-edges.csv').read_text().splitlines()[1:]]
    c.check(len(clock)==16 and all(b-a==25000 for a,b in zip(clock,clock[1:])),'actual_40mhz_clock')
    c.check(all(not r['oe'] & ~0x22 for r in trace.rows),'output_ownership')
    ui={r['ui'] for r in trace.physical_interval(epoch,end)}
    c.check((not reloads and len(ui)==1) if autonomous else (len(reloads)==2 and len(ui)>1),'autonomy_vs_reload')
    if not autonomous:
        c.check([(v['word_hex'],v['start_ns'],v['end_ns']) for v in reloads] ==
                [(WORDS[i+1],frames[i]['end_ns'],frames[i+1]['start_ns']) for i in range(2)],
                'necessary_between_read_reloads')
    observed=[];max_release=0
    for i,frame in enumerate(frames):
        start,deselect,finish=frame['start_ns'],frame['cs_rise_ns'],frame['end_ns']
        c.check(deselect-start==208000 and finish-start==211200,'SPI_timing')
        rises=[v-1 for v in trace.edges('ext',0) if start<v<=deselect]
        c.check(rises==[start+3200*(2*b+1) for b in range(32)],'independent_edge_count')
        c.check(len({r['ui'] for r in trace.physical_interval(start,deselect)})==1,'selected_host_change')
        word=0
        for b,t in enumerate(rises):
            at=trace.at(t,before=True);word=word*2+bit(at,'inputs',5)
            expected=(int(WORDS[i],16)>>(31-b))&1
            c.check(all(bit(r,'oe',5) and bit(r,'pins',5)==expected for r in trace.physical_interval(t-25,t+3200)),'wire_bit_and_hold')
        c.check(f'{word:08x}'==WORDS[i] and frame['bytes_hex']==WORDS[i],'wire_word');observed.append(f'{word:08x}')
        off=next((r['time_ns']-1 for r in trace.physical_interval(deselect,finish) if not bit(r,'oe',5)),None)
        c.check(off is not None and off-deselect<=400,'output_release')
        if off is not None:max_release=max(max_release,off-deselect)
    uart=decode_uart(trace,1,end);c.check(uart['passed'],'peer_UART',errors=uart['errors'][:4])
    return c.result(dict(wire_words=observed,application_rows=application_rows,expected_application_rows=ROWS,uart_frames=uart['frame_count'],
                         max_release_ns=max_release,reloads=len(reloads),host_UI_states=len(ui)))
