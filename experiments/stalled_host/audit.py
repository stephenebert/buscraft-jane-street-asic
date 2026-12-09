# SPDX-License-Identifier: Apache-2.0
"""Independent public-pin observer for the bounded stalled-host experiment.

audit(rows, isolated_rows, events, contract) returns a report, including failures;
it never imports firmware, a controller, or a device model. Rows/events may also
be CSV paths. The runner separately binds this contract and the loaded programs.
controls() corrupts copies only and requires the baseline to qualify first.
"""
import bisect
import copy
import csv
import hashlib
import json
from pathlib import Path

SDA, SCL, UART = 64, 16, 8
FIELDS = ('t_ps', 'ui_in', 'uio_out', 'uio_oe', 'external', 'uio_in',
          'uo_out', 'rst_n', 'ena')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True,
                                    separators=(',', ':')).encode()).hexdigest()


def load_csv(path):
    rows = list(csv.DictReader(Path(path).open()))
    for row in rows:
        for key, value in row.items():
            if key != 'event':
                try:
                    row[key] = int(value, 16 if key in FIELDS[1:-2] else 10)
                except (ValueError, AttributeError):
                    pass
    if rows and 'event' not in rows[0]:
        canonical = []
        for row in rows:
            if canonical and row['t_ps'] == canonical[-1]['t_ps']:
                require(row == canonical[-1], 'conflicting rows at the same timestamp')
            else:
                canonical.append(row)
        rows = canonical
    return rows


def _read(value):
    return load_csv(value) if isinstance(value, (str, Path)) else value


def _rows(value):
    rows = _read(value)
    require(isinstance(rows, list) and len(rows) >= 3, 'insufficient public rows')
    for row in rows:
        require(all(type(row.get(k)) is int for k in FIELDS), 'missing/invalid public field')
        require(row['t_ps'] >= 0, 'negative timestamp')
        require(all(0 <= row[k] <= 255 for k in FIELDS[1:-2]), 'invalid public byte')
        require(row['rst_n'] in (0, 1) and row['ena'] in (0, 1), 'invalid reset/enable')
        require(row['uio_in'] == row['external'] & (255 ^ row['uio_oe'] | row['uio_out']),
                'resolved pin differs from external, output and enable')
        require(not row['uio_oe'] & row['uio_out'] & (SDA | SCL),
                'SDA/SCL driven high instead of open-drain release')
    require(all(b['t_ps'] > a['t_ps'] for a, b in zip(rows, rows[1:])),
            'pin timestamps not strictly increasing')
    return rows


def _clip(rows, begin, end):
    at = bisect.bisect_right([r['t_ps'] for r in rows], begin) - 1
    require(at >= 0 and end <= rows[-1]['t_ps'] and begin < end, 'incomplete capture interval')
    return [dict(rows[at], t_ps=begin)] + [r for r in rows[at+1:] if r['t_ps'] <= end]


def _projection(rows, begin, end, mask):
    result = []
    for row in _clip(rows, begin, end):
        item = (row['uio_out'] & mask, row['uio_oe'] & mask,
                row['uio_in'] & mask)
        if not result or result[-1][1:] != item:
            result.append((row['t_ps'], *item))
    return result


def _state(rows, at):
    index = bisect.bisect_right([r['t_ps'] for r in rows], at)-1
    require(index >= 0, 'sample precedes captured pins')
    return rows[index]


def _host_requests(rows, begin, end, tempo):
    """Decode complete public nibble handshakes, including ACK at the pad."""
    selected = _clip(rows, begin, end)
    request_bit, ack_bit = (128, 16) if tempo else (1, 1)
    requests, pending = [], None
    for before, row in zip(selected, selected[1:]):
        if bool(before['ui_in'] & request_bit) != bool(row['ui_in'] & request_bit):
            require(pending is None, 'host issued overlapping requests')
            ui = row['ui_in']
            pending = dict(request_ps=row['t_ps'], level=bool(ui & request_bit),
                           command=(ui >> 4) & 7 if tempo else (ui >> 1) & 3,
                           nibble=ui & 15 if tempo else ui >> 4,
                           engine=None if tempo else (ui >> 3) & 1)
        if pending is not None and bool(row['uo_out'] & ack_bit) == pending['level']:
            require(row['t_ps'] > pending['request_ps'], 'ACK already matched request before synchronization')
            pending['ack_ps'] = row['t_ps']; requests.append(pending); pending = None
    require(pending is None, 'unacknowledged host request at interval end')
    return requests


def _wire(rows):
    """Decode every complete byte and actual ACK rise/fall, without host labels."""
    frames, current = [], None
    for before, row in zip(rows, rows[1:]):
        bs, bc = bool(before['uio_in'] & SDA), bool(before['uio_in'] & SCL)
        s, c = bool(row['uio_in'] & SDA), bool(row['uio_in'] & SCL)
        start, stop = bc and c and bs and not s, bc and c and not bs and s
        if start or stop:
            if current is not None:
                pulses = current.pop('pulses')
                if len(pulses) % 9 == 1 and 'fall_ps' not in pulses[-1]:
                    pulses.pop()  # STOP/repeated-START preparation, not a data bit.
                require(pulses and len(pulses) % 9 == 0, 'partial byte at bus boundary')
                require(all('fall_ps' in p for p in pulses), 'missing clock falling edge')
                current.update(end_ps=row['t_ps'], end_kind='restart' if start else 'stop',
                    bytes=[sum(pulses[i+j]['sda'] << (7-j) for j in range(8))
                           for i in range(0, len(pulses), 9)],
                    acks=[pulses[i]['sda'] for i in range(8, len(pulses), 9)],
                    ack_rises_ps=[pulses[i]['rise_ps'] for i in range(8, len(pulses), 9)],
                    ack_falls_ps=[pulses[i]['fall_ps'] for i in range(8, len(pulses), 9)])
                frames.append(current)
            else:
                require(start, 'STOP without START')
            current = dict(start_ps=row['t_ps'], pulses=[]) if start else None
        elif current is not None and not bc and c:
            require(bs == s, 'SDA changed on clock sampling edge')
            current['pulses'].append(dict(rise_ps=row['t_ps'], sda=int(s)))
        elif current is not None and bc and not c and current['pulses']:
            require('fall_ps' not in current['pulses'][-1], 'duplicate clock falling edge')
            current['pulses'][-1]['fall_ps'] = row['t_ps']
    require(current is None, 'unfinished controller transfer')
    return frames


def _uart(rows, begin, end, bit_ps):
    projection = _projection(rows, begin, end, UART)
    require(all(item[2] == UART for item in projection), 'UART output enable dropped')
    edges = [(item[0], bool(item[3])) for prev, item in zip(projection, projection[1:])
             if prev[3] != item[3]]
    require(len(edges) >= 20, 'insufficient UART activity')
    # Repeating 0x55 8N1 alternates at every data/start/stop boundary, including
    # the boundary between frames. Any missing/extra edge changes the stream.
    require(all(b[0]-a[0] == bit_ps and b[1] != a[1] for a, b in zip(edges, edges[1:])),
            'UART is not continuous 0x55 with the declared bit period')
    require(edges[0][0]-begin <= bit_ps and end-edges[-1][0] <= bit_ps,
            'UART missing at beginning/end of observed interval')
    return dict(edges=len(edges), complete_frames_lower_bound=(len(edges)-1)//10,
                projection_sha256=digest(projection))


def audit(rows, isolated_rows, events, contract):
    """Return passed/failed, retaining observed results for ordinary DUT failures."""
    report = dict(schema='stalled-host-pin-audit-v1', status='failed', failures=[])
    try:
        rows, isolated_rows, events = _rows(rows), _rows(isolated_rows), _read(events)
        if isinstance(contract, (str, Path)):
            contract = json.loads(Path(contract).read_text())
        begin, end = contract['observe_begin_ps'], contract['runtime_end_ps']
        bit_ps = contract.get('uart_bit_ps', 6_400_000)
        require(type(contract['expected_success']) is bool, 'invalid expected success')
        responses = contract['responses_ps']
        require(len(responses) == 3 and all(type(t) is int and t >= -1 for t in responses),
                'invalid declared response schedule')
        require(isinstance(events, list) and all(type(e.get('t_ps')) is int and
                isinstance(e.get('event'), str) for e in events), 'invalid events')
        require(all(b['t_ps'] >= a['t_ps'] for a, b in zip(events, events[1:])),
                'event timestamps not monotonic')
        selected = _clip(rows, begin, end)
        check = lambda condition, message: None if condition else report['failures'].append(message)
        check(all(r['rst_n'] == r['ena'] == 1 for r in selected), 'reset or disable during session')
        check(all(r['rst_n'] == r['ena'] == 1 for r in _clip(isolated_rows, begin, end)),
              'reset or disable during isolated reference')
        check(all(not r['uio_oe'] & ~(SDA | SCL | UART) for r in selected),
              'undeclared protocol output enabled')
        for r in selected:
            check(r['external'] & ~(SDA | SCL | 1) == 255 & ~(SDA | SCL | 1),
                  'external source changed an undeclared pin')
            check(bool(r['external'] & 1) == (bool(r['uo_out'] & 32) if contract.get('loopback') else True),
                  'external ready wire differs from declared loopback')
        check(rows[-1]['t_ps'] == isolated_rows[-1]['t_ps'] == end,
              'busy/isolated duration differs from contract')
        for observed, reference, name in ((selected, None, 'busy'),
                                        (_clip(isolated_rows, begin, end), None, 'isolated')):
            try:
                report[name+'_uart'] = _uart(observed, begin, end, bit_ps)
            except ValueError as error:
                check(False, name+': '+str(error))
        check(_projection(rows, begin, end, UART) == _projection(isolated_rows, begin, end, UART),
              'busy UART differs from its isolated reference')
        holds = [r['t_ps'] for p, r in zip(rows, rows[1:])
                 if begin <= r['t_ps'] < end and not p['uio_oe'] & SCL and r['uio_oe'] & SCL]
        require(holds, 'no physical SCL hold')
        first_hold = holds[0]
        report['first_hold_ps'] = first_hold
        # Retain the preceding sample: a START may occur exactly at begin.
        frames = [f for f in _wire(rows) if begin <= f['start_ps'] < end]
        report['frames'] = frames
        require(len(frames) == 2, 'expected exactly initial and retried transfers')
        first, retry = frames
        def named(name):
            return [e for e in events if e['event'] == name]
        def one(name):
            matches = named(name)
            require(len(matches) == 1, 'expected one '+name+' event')
            return matches[0]['t_ps']
        tempo = contract['arm'].startswith('tempo')
        approval = [(0, 6), (1, 8), (2, 12), (3, 10)]*4 if tempo else [(0, 5), (1, 0), (2, 3)]
        def host_matches(start, stop, expected, label):
            messages = _host_requests(rows, start, stop, tempo)
            check([(m['command'], m['nibble']) for m in messages] == expected,
                  label+' public commands differ from declared intervention')
            check(tempo or all(m['engine'] == 1 for m in messages), label+' selected wrong engine')
            return messages
        tolerance = contract.get('event_tolerance_ps', 500_000)
        stop_tolerance = contract.get('stop_event_tolerance_ps', 10_000_000)
        check(abs(one('first_hold')-first_hold) <= tolerance, 'first_hold label disagrees with OE')
        require(first['start_ps'] < first_hold < first['end_ps'], 'first hold outside initial transfer')
        deadline_min = first_hold + contract.get('deadline_min_ps', 16_000_000_000)
        deadline_max = first_hold + contract.get('deadline_max_ps', 16_100_000_000)
        missing = next((i for i, t in enumerate(responses)
                        if t < 0 or first_hold+t >= deadline_min), None)
        if contract['expected_success']:
            check(missing is None, 'success contract contains missing/late decision')
            check(max(responses) < 15_500_000_000, 'success decision exceeds declared qualification budget')
            expected_bytes, expected_acks = [0xa0, 0, 0x5a], [0, 0, 0]
            check(first['end_ps'] < deadline_min, 'successful transfer exceeded operation deadline')
        else:
            require(missing is not None, 'failure contract has no missing/late decision')
            expected_bytes, expected_acks = [0xa0, 0, 0x5a][:missing+1], [0]*missing+[1]
        check(first['bytes'] == expected_bytes and first['acks'] == expected_acks,
              'initial controller bytes/ACK outcome differs from contract')
        check(first['end_kind'] == retry['end_kind'] == 'stop', 'transfer does not end with STOP')
        check(retry['bytes'] == [0xa0, 0, 0x5a] and retry['acks'] == [0, 0, 0],
              'explicitly rearmed retry failed or returned invented success')
        check(one('rearm_begin') < one('rearm_end') <= one('retry_begin') <= retry['start_ps'],
              'retry lacks completed explicit rearm')
        rearm_commands = ([(0, 0), (1, 8), (2, 0), (3, 0),
                           (0, 0), (1, 8), (2, 7), (3, 0)] if tempo else
                          [(0, 0), (1, 0), (2, 3), (0, 1), (1, 0), (2, 3)])
        report['rearm_requests'] = host_matches(one('rearm_begin'), one('rearm_end'),
                                               rearm_commands, 'rearm')
        for label, frame in (('stop', first), ('retry_stop', retry)):
            check(0 <= one(label)-frame['end_ps'] <= stop_tolerance, label+' log differs from wire')
        for name, frame in (('ack', first), ('retry_ack', retry)):
            logged = named(name)
            check(len(logged) == len(frame['acks']), name+' count differs from wire')
            for event, value, rise in zip(logged, frame['acks'], frame['ack_rises_ps']):
                check(event.get('value') == value and 0 <= event['t_ps']-rise <= stop_tolerance,
                      name+' outcome/timestamp differs from independently decoded pin')
                row = _state(rows, rise)
                check(bool(row['external'] & SDA), name+' controller did not release SDA for ACK')
                check(bool(row['uio_oe'] & SDA) == (value == 0),
                      name+' ACK/NACK not explained by target output enable')
        initial_holds = [t for t in holds if t < first['end_ps']]
        check(len(initial_holds) == len(expected_acks), 'unexpected/missing initial hold')
        for hold in initial_holds:
            released = next((r['t_ps'] for r in rows if hold < r['t_ps'] <= first['end_ps']
                             and not r['uio_oe'] & SCL), None)
            check(released is not None and any(hold <= r['t_ps'] < released and
                  r['external'] & SCL and r['uio_oe'] & SCL and not r['uio_in'] & SCL
                  for r in rows), 'claimed hold never opposed a released controller clock')
        hold_events = [e for e in named('hold') if e['t_ps'] < first['end_ps']]
        check(len(hold_events) == len(initial_holds), 'hold labels do not match physical holds')
        for stage, (event, hold) in enumerate(zip(hold_events, initial_holds), 1):
            check(event.get('value') == stage and abs(event['t_ps']-hold) <= tolerance,
                  'hold stage/timestamp differs from OE')
        release = next((r['t_ps'] for p, r in zip(rows, rows[1:])
                        if initial_holds[-1] < r['t_ps'] <= first['end_ps'] and
                        p['uio_oe'] & SCL and not r['uio_oe'] & SCL), None)
        report['final_hold_release_ps'] = release
        if not contract['expected_success']:
            check(release is not None and deadline_min <= release <= deadline_max,
                  'failed operation did not release within fixed deadline')
            if release is not None:
                after_release = _clip(rows, release, one('rearm_begin'))
                check(all(not r['uio_oe'] & (SDA | SCL) for r in after_release),
                      'expired operation drove I2C again before explicit rearm')
        stale_begin, stale_end = one('stale_begin'), one('stale_end')
        check(stale_end-stale_begin >= 500_000_000, 'stale-command observation window too short')
        stale_rows = _clip(rows, stale_begin, stale_end)
        check(all(not r['uio_oe'] & (SDA | SCL) for r in stale_rows),
              'stale host action revived I2C output')
        check(stale_end <= one('rearm_begin'), 'stale check overlaps explicit rearm')
        host_matches(stale_begin, stale_end, approval, 'stale approval')
        disconnection = named('disconnect_begin')
        reconnection = named('disconnect_end')
        check(len(disconnection) == len(reconnection) and bool(disconnection),
              'missing/unpaired disconnection evidence')
        for start, stop in zip(disconnection, reconnection):
            quiet = _clip(rows, start['t_ps'], stop['t_ps'])
            check(all(r['ui_in'] == quiet[0]['ui_in'] for r in quiet),
                  'host interface changed during declared disconnection')
        scheduled = [(i+1, first_hold+t) for i, t in enumerate(responses) if t >= 0]
        actual = [e for e in named('response_begin') if e['t_ps'] < stale_begin]
        check(len(actual) == len(scheduled), 'response schedule count differs')
        for event, (stage, intended) in zip(actual, scheduled):
            check(event.get('value') == stage and abs(event['t_ps']-intended) <= tolerance,
                  'response stage/timing differs from contract')
        completed = [e for e in named('response') if e['t_ps'] < stale_begin]
        check(len(completed) == len(actual), 'response command did not complete')
        for start, stop in zip(actual, completed):
            check(start.get('value') == stop.get('value') and start['t_ps'] < stop['t_ps'],
                  'response completion does not match its beginning')
            host_matches(start['t_ps'], stop['t_ps'], approval, 'approval')
        if contract.get('partial_stage', 0):
            partial_start, partial_end = named('partial_begin'), named('partial_end')
            require(len(partial_start) == len(partial_end) == 1, 'missing partial approval interval')
            pa, pb = partial_start[0], partial_end[0]
            check(pa.get('value') == pb.get('value') == contract['partial_stage'] == 3,
                  'wrong partial approval stage')
            check(abs(pa['t_ps']-first_hold-15_000_000_000) <= tolerance and pa['t_ps'] < pb['t_ps'],
                  'partial approval timing differs from fixed contract')
            requests = _host_requests(rows, pa['t_ps'], pb['t_ps'], tempo)
            observed = [(r['command'], r['nibble']) for r in requests]
            expected = [(0, 6), (1, 8), (2, 12), (3, 10)]*2 if tempo else [(0, 5), (1, 0)]
            check(observed == expected, 'partial intervention was not the declared incomplete public approval')
            check(tempo or all(r['engine'] == 1 for r in requests), 'partial command targeted wrong engine')
            report['partial_requests'] = requests
        else:
            check(not named('partial_begin') and not named('partial_end'), 'undeclared partial intervention')
        report.update(contract_sha256=digest(contract), trace_sha256=digest(rows),
                      isolated_sha256=digest(isolated_rows), events_sha256=digest(events),
                      expected_success=contract['expected_success'],
                      deadline_window_ps=[deadline_min, deadline_max],
                      initial_success=first['bytes'] == [0xa0, 0, 0x5a] and first['acks'] == [0, 0, 0])
    except (ValueError, KeyError, TypeError, IndexError) as error:
        report['failures'].append('invalid or incomplete evidence: '+str(error))
    report['status'] = 'passed' if not report['failures'] else 'failed'
    return report


def controls(rows, isolated_rows, events, contract):
    """Observer self-checks on copied evidence; these are not DUT executions."""
    rows, isolated_rows, events = _read(rows), _read(isolated_rows), _read(events)
    if isinstance(contract, (str, Path)):
        contract = json.loads(Path(contract).read_text())
    baseline = audit(rows, isolated_rows, events, contract)
    require(baseline['status'] == 'passed', 'controls require passing unmodified evidence')
    tests = []
    def trial(name, mutate):
        r, i, e, c = copy.deepcopy((rows, isolated_rows, events, contract))
        mutate(r, i, e, c)
        result = audit(r, i, e, c)
        tests.append(dict(name=name, rejected=result['status'] == 'failed', failures=result['failures']))
    trial('incorrect_outcome', lambda r, i, e, c: c.update(expected_success=not c['expected_success']))
    trial('incorrect_deadline', lambda r, i, e, c: c.update(deadline_min_ps=1, deadline_max_ps=2,
                                                         expected_success=False))
    trial('duration_truncated', lambda r, i, e, c: r.pop())
    trial('resolved_input_corruption', lambda r, i, e, c: r[len(r)//2].update(uio_in=r[len(r)//2]['uio_in'] ^ SDA))
    def reset(r, i, e, c):
        next(x for x in r if x['t_ps'] > c['observe_begin_ps'])['rst_n'] = 0
    trial('reset_hidden_in_session', reset)
    def ack(r, i, e, c):
        x = next(x for x in e if x['event'] == 'ack'); x['value'] ^= 1
    trial('invented_controller_ack', ack)
    def retry(r, i, e, c):
        e[:] = [x for x in e if x['event'] != 'rearm_end']
    trial('missing_explicit_rearm', retry)
    def moved_origin(r, i, e, c):
        next(x for x in e if x['event'] == 'first_hold')['t_ps'] += 2_000_000
    trial('invented_hold_origin', moved_origin)
    def host_activity(r, i, e, c):
        start = next(x['t_ps'] for x in e if x['event'] == 'disconnect_begin')
        stop = next(x['t_ps'] for x in e if x['event'] == 'disconnect_end')
        next(x for x in r if start < x['t_ps'] < stop)['ui_in'] ^= 128
    trial('host_changed_while_disconnected', host_activity)
    def push_pull(r, i, e, c):
        x = next(x for x in r if x['uio_oe'] & SCL)
        x['uio_out'] |= SCL
        x['uio_in'] = x['external'] & (255 ^ x['uio_oe'] | x['uio_out'])
    trial('push_pull_clock_drive', push_pull)
    def edge(r, i, e, c):
        x = next(x for x in r if x['t_ps'] > c['observe_begin_ps']+1_000_000)
        x['uio_out'] ^= UART; x['uio_in'] ^= UART
        # Corrupt the matching isolated sample too where present, to ensure the
        # independent UART decoder catches even a coordinated reference error.
        for y in i:
            if y['t_ps'] == x['t_ps']:
                y['uio_out'] ^= UART; y['uio_in'] ^= UART
    trial('uart_and_reference_corruption', edge)
    return dict(schema='stalled-host-observer-controls-v1', passed=all(t['rejected'] for t in tests),
                tests=tests, rejected_count=sum(t['rejected'] for t in tests),
                baseline_audit_sha256=digest(baseline), executed_simulations=0)
