"""Observe acquisition from public pins and literal Linux output, not firmware internals."""
import csv,json,re
from pathlib import Path
from experiments.max31855.audit import Trace,Checks,bit,decode_uart
from experiments.reply_sequence.linux.audit import ROWS,WORDS


def loader_requests(trace,start,end):
    requests=[]; previous=trace.at(start)['ui']&1
    for row in trace.physical_interval(start,end):
        ui=row['ui']
        if (ui&1)!=previous:
            requests.append(dict(engine=(ui>>3)&1,transport=(ui>>1)&3,nibble=ui>>4))
            previous=ui&1
    return requests


def audit(folder,extra):
    folder=Path(folder);wire=folder/'wire';c=Checks();metrics={}
    try:
        text=(folder/'console.log').read_text().replace('\r','')
        n=5+extra;wanted=WORDS+[WORDS[-1]]*(n-3)+WORDS
        c.check(re.findall(r'^GUEST_EXIT=(\d+)$',text,re.M)==['0'] and text.count('MX_COMPLETE')==1,'guest_completion')
        c.check(not re.search('MX_ERROR|Kernel panic|BUG:|Oops:',text),'guest_failure')
        c.check(re.findall(r'MX_BINDING spi_id=(\S+) driver=(\S+) mode=(\d+) speed_hz=(\d+)',text)==[('max31855k','maxim_thermocouple','0','156250')],'real_driver_binding')
        rows=re.findall(r'^MX_DISPLAY .*$',text,re.M);c.check(rows==ROWS,'literal_application_rows')
        c.check(re.findall(r'^MX_PHASE (\S+)$',text,re.M)==['direct','raw','generic'],'original_phases')
        c.check(re.findall(r'^MX_RAW index=(\d+) bytes=([0-9a-f]{8})$',text,re.M)==[(str(i),WORDS[-1]) for i in range(3)],'original_raw_diagnostics')
        c.check(len(re.findall(r'^MX_DIRECT channel=',text,re.M))==2+extra,'direct_diagnostic_count')
        c.check('MX_DIRECT channel=temp ' in text and 'MX_DIRECT channel=temp_ambient ' in text,'both_direct_channels')
        c.check(re.findall(r'^MX_EXTRA_READ index=(\d+)$',text,re.M)==[str(i) for i in range(extra)],'extra_diagnostics')
        c.check('MX_STATE started=%d completed=%d errors=0 busy=0 last_status=0'%(n+3,n+3) in text,'kernel_accounting')
        c.check('MX_GENERIC_CLEANUP buffer_enabled=0' in text and 'MX_TRIGGER_AFTER value=NONE' in text,'application_cleanup')
        c.check('MX_GENERIC_END exit=1 signal=0' in text,'application_exit')
        ordered=['MX_GENERIC_ENABLE_BARRIER','MX_ARM_REQUEST completed=%d'%n,'MX_ARM_ACK completed=%d'%n,'MX_REQUEST SPI %d 4'%(n+1)]
        locations=[text.find(value) for value in ordered]
        c.check(all(text.count(value)==1 for value in ordered) and min(locations)>=0 and locations==sorted(locations),'arm_after_enable_before_read')
        c.check(re.findall(r'^MX_RESPONSE DATA (\d+) (\d+) ([0-9a-f]{8})$',text,re.M)==[(str(i+1),'0',v) for i,v in enumerate(wanted)],'kernel_response_bytes')
        transfers=json.loads((folder/'transfers.json').read_text());c.check(transfers==[dict(id=i+1,length=4,received=v,status=0) for i,v in enumerate(wanted)],'socket_bytes')
        arms=json.loads((wire/'arms.json').read_text());handshake=json.loads((folder/'arm-handshake.json').read_text())
        frames=json.loads((wire/'frames.json').read_text());reloads=json.loads((wire/'reloads.json').read_text())
        meta=json.loads((wire/'observed.json').read_text());proof=json.loads((wire/'bridge-proof.json').read_text())
        trace=Trace(wire/'trace.csv');end=proof['end_ns'];epoch=meta['stimulus_epoch_ns']
        c.check(len(frames)==n+3 and meta['frame_count']==n+3 and trace.times[-1]==end+2,'trace_inventory')
        c.check(not reloads,'no_program_reloads')
        c.check(meta['host_writes_during_stimulus']==0,'host_writes_within_reads')
        clock=[int(v) for v in (wire/'clock-edges.csv').read_text().splitlines()[1:]]
        c.check(len(clock)==16 and all(b-a==25000 for a,b in zip(clock,clock[1:])),'actual_40mhz_clock')
        c.check(all(not r['oe'] & ~0x22 for r in trace.rows),'output_ownership')
        c.check(all(r['inputs']==((r['pins']&r['oe'])|(r['ext']&~r['oe']&255)) for r in trace.rows),'resolved_pins')
        with (wire/'trace.csv').open(newline='') as handle:
            controls=list(csv.DictReader(handle))
        c.check(all(r['rst_n']=='1' and r['ena']=='1' for r in controls),'no_global_reset_or_disable')
        c.check(len(arms)==1 and len(handshake)==1,'one_explicit_arm')
        arm=arms[0];start,finish=arm['start_ns'],arm['end_ns']
        c.check(arm['completed_reads']==n and start==frames[n-1]['end_ns'] and finish==frames[n]['start_ns'],'arm_at_acquisition_boundary')
        c.check(handshake==[dict(request='ARM %d 0'%n,response='ARMED %d 0'%n,completed_reads=n,start_ns=start,end_ns=finish)],'explicit_arm_handshake')
        c.check(arm['performed'] and finish>start,'arm_performed')
        expected=[dict(engine=0,transport=t,nibble=v) for data in (0,1) for t,v in ((0,data),(1,0),(2,3))]
        c.check(loader_requests(trace,start,finish)==expected,'public_stop_start_only')
        c.check(all(bit(r,'ext',7) and not bit(r,'ext',0) and not bit(r,'oe',5) for r in trace.physical_interval(start,finish)),'arm_idle_bus')
        ui={r['ui'] for r in trace.physical_interval(finish,end)};c.check(len(ui)==1,'no_acquisition_host_writes')
        c.check(len({r['ui'] for r in trace.physical_interval(epoch,start)})==1,'no_diagnostic_host_writes')
        observed=[];max_release=0
        for i,frame in enumerate(frames):
            a,b,d=frame['start_ns'],frame['cs_rise_ns'],frame['end_ns']
            c.check(b-a==208000 and d-a==211200,'SPI_timing')
            rises=[v-1 for v in trace.edges('ext',0) if a<v<=b]
            c.check(rises==[a+3200*(2*k+1) for k in range(32)],'independent_edge_count')
            falls=[v-1 for v in trace.edges('ext',0,False) if a<v<=b]
            c.check(falls==[a+3200*(2*k+2) for k in range(32)],'independent_falling_edges')
            c.check(a+1 in trace.edges('ext',7,False) and b+1 in trace.edges('ext',7),'actual_chip_select_edges')
            c.check(all(not bit(r,'ext',7) for r in trace.physical_interval(a,b)),'selected_entire_frame')
            word=0
            for k,t in enumerate(rises):
                at=trace.at(t,before=True);word=word*2+bit(at,'inputs',5)
                expected_bit=(int(wanted[i],16)>>(31-k))&1
                c.check(all(bit(r,'oe',5) and bit(r,'pins',5)==expected_bit for r in trace.physical_interval(t-25,t+3200)),'wire_bit_and_hold')
            c.check(f'{word:08x}'==wanted[i] and frame['bytes_hex']==wanted[i],'wire_word');observed.append(f'{word:08x}')
            off=next((r['time_ns']-1 for r in trace.physical_interval(b,d) if not bit(r,'oe',5)),None)
            c.check(off is not None and off-b<=400,'output_release')
            if off is not None:max_release=max(max_release,off-b)
        uart=decode_uart(trace,1,end);c.check(uart['passed'],'peer_UART',errors=uart['errors'][:4])
        # Ten 256-cycle bits, then LOAD/COUNT; the C-to-B loop adds JMP.
        # Check exact cadence rather than the decoder's looser allowable idle gap.
        starts=uart['frames']
        c.check(len(starts)>2 and all(b['start_ns']-a['start_ns']==(64050 if i%2==0 else 64075)
                for i,(a,b) in enumerate(zip(starts,starts[1:]))),'UART_exact_phase_continuity')
        c.check(starts[0]['start_ns']<start and starts[-1]['start_ns']>finish,'UART_covers_arm')
        metrics=dict(wire_words=observed,application_rows=rows,expected_application_rows=ROWS,
                     diagnostic_reads=n,acquisition_reads=3,uart_frames=uart['frame_count'],uart_exact_frame_intervals=sorted({b['start_ns']-a['start_ns'] for a,b in zip(starts,starts[1:])}),
                     max_release_ns=max_release,reloads=len(reloads),acquisition_UI_states=len(ui),
                     public_arm_requests=loader_requests(trace,start,finish),arm_duration_ns=finish-start)
    except (OSError,ValueError,TypeError,KeyError,IndexError) as error:c.check(False,'input_error',detail=repr(error))
    return c.result(metrics)
