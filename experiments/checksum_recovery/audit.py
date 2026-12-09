# SPDX-License-Identifier: Apache-2.0
"""Public-wire checks for the recovering checksum target.

This observer does not import the firmware generator or stimulus generator.
Expected checksums come from independent arithmetic; scheduled external edges
must also appear in the captured pins before any reply is credited.
"""
import bisect
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path

PLAN = Path(__file__).with_name('plan.json')
MONITOR_PS = 1
RELEASE_PS = 800_000
SETUP_HOLD_PS = 50_000
UART_BIT_PS = 6_400_000


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def checksum(payload, algorithm):
    """Independent reference: no assembler, core model or generated words."""
    if not payload or any(type(v) is not int or not 0 <= v <= 255 for v in payload):
        raise ValueError('payload must contain bytes')
    if algorithm == 'sum8':
        return sum(payload) % 256
    if algorithm not in ('crc8_smbus', 'crc8_maxim'):
        raise ValueError('unknown checksum algorithm')
    state = 0
    for byte in payload:
        state ^= byte
        for _ in range(8):
            if algorithm == 'crc8_smbus':
                state = ((state << 1) ^ (0x07 if state & 0x80 else 0)) & 255
            else:
                state = (state >> 1) ^ (0x8c if state & 1 else 0)
    return state


class Trace:
    def __init__(self, path):
        with Path(path).open() as stream:
            reader = csv.DictReader(stream)
            if reader.fieldnames != ['time_ps', 'pins', 'oe', 'ext', 'inputs', 'status', 'host']:
                raise ValueError('public pin trace columns differ')
            self.rows = [dict(time_ps=int(row['time_ps']),
                              **{key: int(row[key], 16) for key in reader.fieldnames[1:]})
                         for row in reader]
        self.times = [row['time_ps'] for row in self.rows]
        if not self.rows or self.times != sorted(self.times) or self.times[0] != 0:
            raise ValueError('empty, nonmonotonic or shifted public trace')
        if any(not 0 <= row[k] <= 255 for row in self.rows for k in ('pins','oe','ext','inputs','status')):
            raise ValueError('invalid public byte')

    def at(self, time, before=False):
        i = (bisect.bisect_left if before else bisect.bisect_right)(self.times, time)-1
        return self.rows[max(0, i)]

    def between(self, start, end):
        return self.rows[bisect.bisect_left(self.times, start):bisect.bisect_right(self.times, end)]

    def edges(self, field, pin, level=1):
        old = bit(self.rows[0], field, pin)
        edges = []
        for row in self.rows[1:]:
            new = bit(row, field, pin)
            if new != old and new == level:
                edges.append(row['time_ps'])
            old = new
        return edges


def bit(row, field, pin):
    return row[field] >> pin & 1


def edge_present(edges, time):
    index = bisect.bisect_left(edges, time)
    return index < len(edges) and edges[index] <= time+MONITOR_PS


def clock_coverage(path, hz, end_ps):
    if type(hz) is not int or hz not in (20_000_000, 40_000_000):
        raise ValueError('invalid declared clock')
    period = 1_000_000_000_000//hz
    first = last = None
    count = 0
    with Path(path).open() as stream:
        if stream.readline().strip() != 'time_ps':
            raise ValueError('clock header differs')
        for line in stream:
            value = int(line.strip())
            if first is None:
                first = value
            elif value-last != period:
                raise ValueError('actual clock cadence differs')
            last = value
            count += 1
    if (count < 100 or first < 0 or first > period or last > end_ps or
            end_ps-last > period or last-first != (count-1)*period):
        raise ValueError('clock capture omits complete interval')
    return dict(period_ps=period, edges=count, first_ps=first, last_ps=last, sha256=sha(path))


def expected_case_specs(suite, length):
    """Exact prospective inventory, independent of the stimulus generator."""
    if type(length) is not int or not 1 <= length <= 255:
        raise ValueError('invalid payload length')
    specs = [dict(name='startup-selected', kind='startup_selected', check_reply=False)]
    def add(name, kind='valid', **fields):
        specs.append(dict(name=name,kind=kind,check_reply=kind=='valid',**fields))
    if suite == 'values':
        if length != 1: raise ValueError('values suite requires one byte')
        for value in range(256): add('value-%03d'%value, payload=[value])
    elif suite == 'boundary':
        if length not in (9,16,255): raise ValueError('unknown directed boundary length')
        if length == 9: add('known-123456789',payload=list(b'123456789'))
        add('valid-zero',payload=[0]*length)
        add('valid-ones',payload=[255]*length)
        add('valid-mixed')
    elif suite in ('abort-control','reset-control','crc-control'):
        add('control-first')
        if suite == 'abort-control': add('control-abort','abort',abort_index=0,abort_side='before')
        add('control-second')
    elif suite in ('full','quick'):
        if length != 4: raise ValueError('interruption matrix requires four bytes')
        add('valid-zero',payload=[0]*length)
        add('valid-ones',payload=[255]*length)
        add('valid-walk',payload=[1 << (i%8) for i in range(length)])
        add('valid-mixed')
        indices = range(8*(length+1)) if suite=='full' else (0,7,8*length-1,8*length,8*length+7)
        for index in indices:
            for side in ('before','after'):
                add('abort-%03d-%s'%(index,side),'abort',abort_index=index,abort_side=side)
                add('retry-%03d-%s'%(index,side))
        if suite=='full':
            for byte in range(length):
                for offset in (25,75,125,225,425,825):
                    add('boundary-%d-%d'%(byte,offset),'abort',abort_index=byte*8+7,
                        abort_side='after',abort_offset_ns=offset)
                    add('boundary-retry-%d-%d'%(byte,offset))
            for width in (50,100,200,400,800,1600):
                add('short-%d'%width,'abort')
                add('short-retry-%d'%width)
        add('extra-clocks',extra_bits=16)
        add('after-extra-clocks')
        add('deselected-idle','idle')
        add('after-idle')
        add('near-timeout-before','abort')
        add('after-near-before')
        stalls=((0,'before'),(0,'after'),(8*length,'before'),(8*length,'after'))
        if suite=='quick':stalls=stalls[:1]
        for index,side in stalls:
            name='stall-%03d-%s'%(index,side)
            add(name,'watchdog',stall_index=index,stall_side=side)
            add('restart-'+name,'restart')
            add('retry-'+name)
    else:
        raise ValueError('unknown schedule suite')
    return specs


def expected_case_ids(suite,length):
    return [case['name'] for case in expected_case_specs(suite,length)]


def case_inventory_matches(schedule,length,algorithm):
    specs=expected_case_specs(schedule['suite'],length)
    cases=schedule.get('cases')
    return (isinstance(cases,list) and len(cases)==len(specs) and
            schedule.get('length')==length and schedule.get('algorithm')==algorithm and
            all(isinstance(actual,dict) and all(actual.get(k)==v for k,v in spec.items())
                for actual,spec in zip(cases,specs)))


def _inputs(folder):
    folder = Path(folder)
    return (json.loads((folder/'meta.json').read_text()),
            json.loads((folder/'schedule.json').read_text()), Trace(folder/'trace.csv'))


def image_observation(folder,meta):
    """Bind actual simulator launch to captured, bounded instruction images."""
    folder=Path(folder)
    launch=json.loads((folder/'launch.json').read_text())
    execution=json.loads((folder/'simulation.json').read_text())
    image=json.loads((folder.parent/'program.json').read_text())
    words=[int(line,16) for line in (folder.parent/'target.hex').read_text().splitlines()]
    uart=[int(line,16) for line in (folder.parent/'uart.hex').read_text().splitlines()]
    if (not 1<=len(words)<=128 or not 1<=len(uart)<=128 or
            any(not 0<=v<=65535 for v in words+uart) or
            image['words']!=words or image['word_count']!=len(words) or image['uart_words']!=len(uart) or
            image['instruction_set']!='byte-ops-v1'):
        raise ValueError('instruction image inventory differs')
    if [v&4095 for v in words if v>>12==14 and v&4095]!=[meta['watchdog_units']]:
        raise ValueError('actual watchdog image differs')
    for name in ('target','uart'):
        actual=sha(folder.parent/(name+'.hex'))
        if image[name+'_sha256']!=actual or launch[name+'_sha256']!=actual:
            raise ValueError('loaded image hash differs')
    if (execution['returncode']!=0 or execution['command']!=launch['command'] or
            execution['log_sha256']!=sha(folder/'simulation.log') or
            launch['schedule_sha256']!=sha(folder/'schedule.json') or
            launch['stimulus_sha256']!=sha(folder/'stimulus.dat') or
            launch['vvp_sha256']!=sha(Path(launch['command'][1]))):
        raise ValueError('execution input receipt differs')
    arguments={arg.split('=',1)[0]:arg.split('=',1)[1] for arg in launch['command'][2:] if '=' in arg}
    if (Path(arguments['+PROGRAM']).resolve()!=(folder.parent/'target.hex').resolve() or
            Path(arguments['+UART']).resolve()!=(folder.parent/'uart.hex').resolve() or
            Path(arguments['+STIMULUS']).resolve()!=(folder/'stimulus.dat').resolve() or
            int(arguments['+SPI_WORDS'])!=len(words) or int(arguments['+UART_WORDS'])!=len(uart) or
            int(arguments['+ENGINE'])!=meta['spi_engine'] or int(arguments['+ALONE'])!=int(meta['alone']) or
            int(arguments['+PHASE'])!=meta['phase_ns']):
        raise ValueError('actual simulator launch differs')
    config=launch['configuration']
    if any(config[k]!=meta[k] for k in ('clock_hz','algorithm','length','watchdog_units','phase_ns')):
        raise ValueError('launch configuration differs')
    return dict(target_words=len(words),uart_words=len(uart),target_sha256=image['target_sha256'])


def host_observation(folder, meta, schedule, trace):
    """Bind planned selected-engine recovery to real host request transitions."""
    with (Path(folder)/'host.csv').open() as stream:
        reader=csv.DictReader(stream)
        if reader.fieldnames!=['time_ps','engine','transport','nibble']:
            raise ValueError('host capture schema differs')
        rows=[{k:int(v) for k,v in row.items()} for row in reader]
    observed=[]
    previous=trace.rows[0]['host'] & 1
    for row in trace.rows[1:]:
        host=row['host']
        if host & 1 != previous:
            observed.append(dict(time_ps=row['time_ps'],engine=host>>3&1,transport=host>>1&3,nibble=host>>4))
            previous=host & 1
    if rows!=observed:
        raise ValueError('host request log differs from public input transitions')
    with (Path(folder)/'actions.csv').open() as stream:
        reader=csv.DictReader(stream)
        if reader.fieldnames!=['action_id','start_ps','end_ps','engine','alone','status_before','status_after']:
            raise ValueError('host action capture schema differs')
        actions=[{k:int(v,16 if k.startswith('status_') else 10) for k,v in row.items()} for row in reader]
    planned=schedule['host_actions']
    restart_cases=[c for c in schedule['cases'] if c['kind']=='restart']
    if [a['name'] for a in planned]!=[c['name'] for c in restart_cases] or len(actions)!=len(planned):
        raise ValueError('host restart inventory differs')
    expected=[(1-meta['spi_engine'],0,1),(1-meta['spi_engine'],1,0),(1-meta['spi_engine'],2,3)]
    if len(rows)<3 or rows[2]['time_ps']>=meta['stimulus_epoch_ps']:
        raise ValueError('peer start not observed before stimulus')
    for index,(plan,actual,case) in enumerate(zip(planned,actions,restart_cases)):
        start=meta['stimulus_epoch_ps']+plan['time_ns']*1000
        stop=start+plan['window_ns']*1000
        if (plan['operation']!='stop-start' or plan['engine']!=meta['spi_engine'] or
                plan['time_ns']!=case['start_ns'] or plan['window_ns']!=16000 or
                case['end_ns']!=case['start_ns']+16000 or
                actual['action_id']!=index or actual['engine']!=meta['spi_engine'] or
                actual['alone']!=int(meta['alone']) or actual['start_ps']!=start or
                not start < actual['end_ps'] <= stop):
            raise ValueError('host restart placement differs')
        subset=rows[3+index*6:3+(index+1)*6]
        if len(subset)!=6 or subset[0]['time_ps']<start or subset[-1]['time_ps']>actual['end_ps']:
            raise ValueError('host restart transfer is incomplete')
        if not meta['alone'] and (actual['status_before'] & 0xe0 != 0x80 or actual['status_after'] & 0xe0 != 0x20):
            raise ValueError('host restart failed to clear selected fault')
        expected.extend([(meta['spi_engine'],0,0),(meta['spi_engine'],1,0),(meta['spi_engine'],2,3),
                         (meta['spi_engine'],0,0 if meta['alone'] else 1),
                         (meta['spi_engine'],1,0),(meta['spi_engine'],2,3)])
    if [(r['engine'],r['transport'],r['nibble']) for r in rows]!=expected:
        raise ValueError('unplanned host service or peer restart')
    if meta['restart_actions']!=len(actions):
        raise ValueError('restart metadata differs')
    return dict(actual_host_requests=len(rows),selected_restarts=len(actions),
                no_interframe_host_service=True)


def audit_run(folder, expected_success=True):
    folder = Path(folder)
    failures, issues = Counter(), []
    checks = 0
    results, releases = [], []
    observed_clock = None

    def check(ok, code, **detail):
        nonlocal checks
        checks += 1
        if not ok:
            failures[code] += 1
            if len(issues) < 100:
                issues.append(dict(code=code, **detail))

    try:
        meta, schedule, trace = _inputs(folder)
        epoch, end = meta['stimulus_epoch_ps'], meta['trace_end_ps']
        hz = meta['clock_hz']
        mosi, miso, sclk, cs = meta['spi_mapping']
        uart = meta['uart_pin']
        length, algorithm = meta['length'], meta['algorithm']
        check(type(length) is int and 1 <= length <= 255, 'invalid_length')
        check(algorithm in ('sum8','crc8_smbus','crc8_maxim'), 'invalid_algorithm')
        check(meta['plan_sha256'] == sha(PLAN), 'plan_identity')
        check(meta['spi_engine'] in (0,1) and meta['spi_mapping']=={0:[2,5,0,7],1:[6,1,4,3]}[meta['spi_engine']]
              and uart=={0:1,1:7}[meta['spi_engine']],'physical_pin_mapping')
        check(meta['phase_ns'] in ((1,) if hz==20_000_000 else (1,13)) and
              epoch % (1_000_000_000_000//hz)==meta['phase_ns']*1000,'actual_stimulus_phase')
        image_observation(folder,meta)
        check(trace.times[-1] == end and end == epoch+schedule['duration_ns']*1000+2,
              'capture_duration', meta_end=end, raw_end=trace.times[-1])
        observed_clock = clock_coverage(folder/'clock.csv', hz, end)
        host_observation(folder,meta,schedule,trace)
        check(meta['final_spi_status']==0,'final_execution_status')
        expected_units=(1024 if schedule['suite']=='boundary' else 64)*(hz//20_000_000)
        check(meta['watchdog_units']==expected_units,'watchdog_configuration')
        specs = expected_case_specs(schedule['suite'], length)
        ids = [case['name'] for case in schedule['cases']]
        check(ids == [case['name'] for case in specs], 'case_inventory', actual=ids)
        check(case_inventory_matches(schedule,length,algorithm),'complete_case_specifications')
        for actual,spec in zip(schedule['cases'],specs):
            check(all(actual.get(key)==value for key,value in spec.items()),
                  'case_specification',case=spec['name'])
        check(len(set(meta['spi_mapping'])) == 4 and uart != miso, 'pin_mapping')
        allowed = (1 << miso) | (1 << uart)
        for row in trace.rows:
            check(not row['oe'] & ~allowed, 'unexpected_output_owner', time_ps=row['time_ps'])
            check(row['inputs'] == ((row['pins'] & row['oe']) | (row['ext'] & ~row['oe'] & 255)),
                  'resolved_pin_mismatch', time_ps=row['time_ps'])
        # Bind every external transition, including extra clocks and idle CS.
        expected_events = []
        prior = trace.at(epoch, before=True)['ext']
        for event in schedule['external_events']:
            if event['ext'] != prior:
                expected_events.append((epoch+event['time_ns']*1000,event['ext']))
                prior = event['ext']
        observed_events = []
        prior = trace.at(epoch, before=True)['ext']
        for row in trace.between(epoch, end):
            if row['ext'] != prior:
                observed_events.append((row['time_ps'],row['ext']))
                prior = row['ext']
        check(len(expected_events) == len(observed_events), 'external_event_count')
        for expected, actual in zip(expected_events, observed_events):
            check(expected[1] == actual[1] and expected[0] <= actual[0] <= expected[0]+MONITOR_PS,
                  'external_event_mismatch', expected=expected, actual=actual)
        sclk_rises = trace.edges('ext', sclk)
        cs_rises, cs_falls = trace.edges('ext',cs), trace.edges('ext',cs,0)
        for case in schedule['cases']:
            name, kind = case['name'], case['kind']
            start = epoch+case['start_ns']*1000
            stop = epoch+case['end_ns']*1000
            rise = None if case.get('cs_rise_ns') is None else epoch+case['cs_rise_ns']*1000
            samples = [epoch+t*1000 for t in case.get('sample_ns',[])]
            check(epoch <= start < stop <= end, 'case_bounds', case=name)
            check(case['length']==length and case['algorithm']==algorithm,'case_configuration',case=name)
            if kind in ('valid','abort','watchdog'):
                expected_samples=[start+(1600+i*3200)*1000 for i in range(len(samples))]
                check(samples==expected_samples,'sample_schedule_contract',case=name)
            if kind=='valid':
                count=8*(length+1)+case.get('extra_bits',0)
                check(len(samples)==count and rise==start+(count*3200+1600)*1000 and stop==rise+1_600_000,
                      'complete_frame_contract',case=name)
            elif kind=='abort':
                if name.startswith('short-'):
                    expected_rise=start+int(name.split('-')[1])*1000
                    expected_count=0
                elif name=='near-timeout-before':
                    expected_rise=start+(meta['watchdog_units']*256*(1_000_000_000//hz)-3200)*1000
                    expected_count=0
                else:
                    index=case['abort_index']
                    after=case['abort_side']=='after'
                    expected_count=index+int(after)
                    expected_rise=start+(index*3200+(1600+case['abort_offset_ns'] if after else 800))*1000
                check(len(samples)==expected_count and rise==expected_rise and stop==rise+1_600_000,
                      'abort_placement',case=name)
            elif kind=='watchdog':
                expected_count=case['stall_index']+int(case['stall_side']=='after')
                budget=meta['watchdog_units']*256*(1_000_000_000_000//hz)
                check(len(samples)==expected_count and stop==start+budget+3_200_000,
                      'watchdog_stimulus',case=name)
            if kind in ('valid','abort','watchdog'):
                check(edge_present(cs_falls,start), 'missing_cs_assertion', case=name)
            if kind in ('idle','startup_selected'):
                idle_end = rise if kind=='startup_selected' and rise is not None else stop-1
                check(all(not bit(row,'oe',miso) for row in
                          [trace.at(start)]+trace.between(start,idle_end)), 'idle_miso_driven', case=name)
            if kind != 'restart':
                status = trace.at(stop-1)['status'] & 0xe0
                wanted = 0x80 if kind == 'watchdog' else 0x20
                check(status == wanted, 'public_execution_status', case=name, wanted=wanted,actual=status)
            if kind == 'watchdog':
                fault = next((row for row in trace.between(start,stop) if row['status'] & 0x80),None)
                budget = meta['watchdog_units']*256*(1_000_000_000_000//hz)
                elapsed = None if fault is None else fault['time_ps']-start
                check(elapsed is not None and budget <= elapsed <= budget+32*(1_000_000_000_000//hz)+MONITOR_PS,
                      'watchdog_deadline', case=name, observed_ps=elapsed, budget_ps=budget)
                if fault:
                    check(all(not bit(row,'oe',miso) and row['status'] & 0x80 for row in
                              [fault]+trace.between(fault['time_ps'],stop-1)), 'watchdog_not_latched_safe',case=name)
            payload = case.get('payload',[])
            if kind in ('valid','abort'):
                check(len(payload) == length, 'payload_length', case=name)
                ending = rise if rise is not None else stop
                actual_edges = sclk_rises[bisect.bisect_left(sclk_rises,start):bisect.bisect_left(sclk_rises,ending)]
                check(len(actual_edges) == len(samples), 'unlisted_sclk_edges', case=name)
            for index, edge in enumerate(samples):
                check(edge_present(sclk_rises,edge), 'missing_sclk_sample', case=name,bit=index)
                row = trace.at(edge+MONITOR_PS)
                check(not bit(row,'ext',cs), 'sample_while_deselected',case=name,bit=index)
                if index < length*8 and payload:
                    wanted = payload[index//8] >> (7-index%8) & 1
                    check(bit(trace.at(edge,before=True),'ext',mosi) == wanted,
                          'payload_stimulus',case=name,bit=index)
            if case.get('check_reply'):
                check(len(samples) >= length*8+8, 'incomplete_reply',case=name)
                expected = checksum(payload,algorithm)
                value = 0
                for index, edge in enumerate(samples[length*8:length*8+8]):
                    wanted = expected >> (7-index) & 1
                    row = trace.at(edge,before=True)
                    value = (value << 1) | bit(row,'pins',miso)
                    check(bit(row,'oe',miso) and bit(row,'pins',miso) == wanted,
                          'reply_bit',case=name,bit=index,wanted=wanted)
                    interval = [trace.at(edge-SETUP_HOLD_PS)] + trace.between(
                        edge-SETUP_HOLD_PS,edge+SETUP_HOLD_PS+MONITOR_PS)
                    check(all(bit(r,'oe',miso) and bit(r,'pins',miso)==wanted for r in interval),
                          'reply_setup_hold',case=name,bit=index)
                results.append(dict(case=name,expected=expected,observed=value))
                check(value == expected,'reply_byte',case=name)
                for edge in samples[length*8+8:]:
                    check(not bit(trace.at(edge,before=True),'oe',miso),'extra_clock_miso_driven',case=name)
            if rise is not None:
                check(edge_present(cs_rises,rise),'missing_cs_release',case=name)
                next_index = bisect.bisect_right(cs_falls,rise+MONITOR_PS)
                next_select = cs_falls[next_index] if next_index<len(cs_falls) else end+1
                release_stop = min(next_select-1,end)
                interval = [trace.at(rise)]+trace.between(rise,release_stop)
                last_on = max((row['time_ps'] for row in interval if bit(row,'oe',miso)),default=None)
                released = rise if last_on is None else next((row['time_ps'] for row in interval
                    if row['time_ps'] > last_on and not bit(row,'oe',miso)),None)
                elapsed = None if released is None else released-rise
                check(elapsed is not None and elapsed <= RELEASE_PS+MONITOR_PS,
                      'deselection_release_bound',case=name,observed_ps=elapsed)
                deadline = rise+RELEASE_PS+MONITOR_PS
                check(all(not bit(row,'oe',miso) for row in [trace.at(deadline)]+
                          trace.between(deadline,release_stop)), 'deselected_reenabled',case=name)
                releases.append(dict(case=name,observed_ps=elapsed))
    except (OSError,KeyError,ValueError,TypeError,IndexError) as error:
        check(False,'input_error',detail=str(error))
    passed = not failures
    return dict(passed=passed,expectation_met=passed==expected_success,checks=checks,
                failure_counts=dict(failures),issues=issues,clock=observed_clock,
                case_count=len(schedule['cases']) if 'schedule' in locals() else 0,
                replies=results,releases=releases,
                worst_release_observed_ps=max((r['observed_ps'] for r in releases if r['observed_ps'] is not None),default=None))


def _uart_projection(trace,pin):
    result=[]
    for row in trace.rows:
        state=(bit(row,'pins',pin),bit(row,'oe',pin))
        if not result or state != tuple(result[-1][1:]):
            result.append([row['time_ps'],*state])
    return result


def decode_uart(trace,pin):
    frames,errors=[],[]
    old,ready=1,-1
    end=trace.times[-1]
    for row in trace.rows:
        t=row['time_ps'];line=bit(row,'pins',pin) if bit(row,'oe',pin) else 1
        falling=old==1 and line==0;old=line
        if not falling or t<ready:continue
        if t+10*UART_BIT_PS>end:break
        samples=[trace.at(t+UART_BIT_PS*(2*i+1)//2) for i in range(10)]
        value=sum(bit(samples[i+1],'pins',pin)<<i for i in range(8))
        if bit(samples[0],'pins',pin)!=0 or bit(samples[9],'pins',pin)!=1 or not all(bit(s,'oe',pin) for s in samples):
            errors.append('framing')
        if value!=0xa5:errors.append('wrong_byte')
        frames.append(dict(start_ps=t,byte=value));ready=t+19*UART_BIT_PS//2
    first=next((r['time_ps'] for r in trace.rows if bit(r,'oe',pin)),None)
    if not frames or first is None:errors.append('no_complete_frames')
    elif (frames[0]['start_ps']-first>11*UART_BIT_PS or
          any(b['start_ps']-a['start_ps']>11*UART_BIT_PS for a,b in zip(frames,frames[1:])) or
          end-(frames[-1]['start_ps']+10*UART_BIT_PS)>11*UART_BIT_PS):errors.append('gap_or_stopped_uart')
    if first is not None and any(not bit(r,'oe',pin) for r in trace.between(first,end)):
        errors.append('uart_enable_interrupted')
    return dict(passed=not errors,frame_count=len(frames),errors=errors)


def compare_uart(folders):
    errors,results=[],[]
    reference=None
    for folder in folders:
        try:
            meta,schedule,trace=_inputs(folder)
            if trace.times[-1]!=meta['trace_end_ps'] or meta['trace_end_ps']!=meta['stimulus_epoch_ps']+schedule['duration_ns']*1000+2:
                raise ValueError('UART capture end differs')
            clock=clock_coverage(Path(folder)/'clock.csv',meta['clock_hz'],trace.times[-1])
            host_observation(folder,meta,schedule,trace)
            projection=_uart_projection(trace,meta['uart_pin'])
            identity=(trace.times[0],trace.times[-1],projection)
            if reference is None:reference=identity
            elif identity!=reference:errors.append('peer_full_output_enable_trace_differs')
            decoded=decode_uart(trace,meta['uart_pin'])
            if not decoded['passed']:errors.extend(decoded['errors'])
            results.append(dict(folder=str(folder),clock=clock,decoded=decoded,
                projection_sha256=hashlib.sha256(json.dumps(projection,separators=(',',':')).encode()).hexdigest()))
        except (OSError,ValueError,KeyError,TypeError) as error:
            errors.append(str(error))
    if len(folders)!=2 or len(results)!=2:errors.append('need_exact_busy_and_isolated_pair')
    return dict(passed=not errors,issues=errors,runs=results)
