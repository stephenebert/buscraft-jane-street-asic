# SPDX-License-Identifier: Apache-2.0
"""Retrospective host-coverage supplement; no new DUT execution is implied.

Use alongside audit.py. This checks all host handshakes in the declared
observation interval, including the fixed rearm time and retry approvals.
It reads public pins/events only and does not import firmware or a controller.
"""
import copy
import argparse
import bisect
import hashlib
import json
from pathlib import Path

from experiments.stalled_host.audit import (
    SCL, _host_requests, _read, _rows, _state, _wire, digest, require,
)


def audit_host(rows, events, contract):
    report = dict(schema='stalled-host-complete-host-audit-v1', status='failed', failures=[])
    try:
        rows, events = _rows(rows), _read(events)
        if isinstance(contract, (str, Path)):
            contract = json.loads(Path(contract).read_text())
        begin, end = contract['observe_begin_ps'], contract['runtime_end_ps']
        tempo = contract['arm'].startswith('tempo')
        tolerance = contract.get('event_tolerance_ps', 500_000)
        requests = _host_requests(rows, begin, end, tempo)
        times = [row['t_ps'] for row in rows]
        # Payload/engine bits may be prepared before a toggle, but cannot change
        # while that request is waiting for its public acknowledgement.
        for request in requests:
            start_index = bisect.bisect_right(times, request['request_ps'])-1
            end_index = bisect.bisect_right(times, request['ack_ps'])
            initial = rows[start_index]['ui_in']
            require(all(row['ui_in'] == initial for row in rows[start_index:end_index]),
                    'host payload changed before acknowledgement')
        holds = [row['t_ps'] for prev, row in zip(rows, rows[1:])
                 if begin <= row['t_ps'] < end and
                 not prev['uio_oe'] & SCL and row['uio_oe'] & SCL]
        require(holds, 'no physical SCL hold')
        first_hold = holds[0]
        named = lambda name: [event for event in events if event['event'] == name]
        def one(name):
            found = named(name)
            require(len(found) == 1, 'expected exactly one '+name)
            return found[0]['t_ps']
        rearm_begin, rearm_end = one('rearm_begin'), one('rearm_end')
        retry_begin = one('retry_begin')
        require(abs(rearm_begin-first_hold-36_000_000_000) <= tolerance,
                'selected-engine rearm is not 36 ms after first physical hold')
        require(rearm_begin < rearm_end <= retry_begin < end,
                'invalid rearm/retry ordering')
        approval = ([(0, 6), (1, 8), (2, 12), (3, 10)]*4 if tempo else
                    [(0, 5), (1, 0), (2, 3)])
        rearm = ([(0, 0), (1, 8), (2, 0), (3, 0),
                  (0, 0), (1, 8), (2, 7), (3, 0)] if tempo else
                 [(0, 0), (1, 0), (2, 3), (0, 1), (1, 0), (2, 3)])
        windows = []
        def window(label, start, stop, expected):
            require(begin <= start < stop <= end, label+' interval is invalid')
            windows.append(dict(label=label, begin_ps=start, end_ps=stop, expected=expected))
        starts, stops = named('response_begin'), named('response')
        scheduled = [(i+1, value) for i, value in enumerate(contract['responses_ps']) if value >= 0]
        require(len(starts) == len(stops) == len(scheduled), 'initial response count differs')
        for start, stop, (stage, offset) in zip(starts, stops, scheduled):
            require(start.get('value') == stop.get('value') == stage,
                    'initial response stage differs')
            require(abs(start['t_ps']-first_hold-offset) <= tolerance,
                    'initial response timing differs')
            window('initial approval '+str(stage), start['t_ps'], stop['t_ps'], approval)
        if contract.get('partial_stage'):
            partial = approval[:8] if tempo else approval[:2]
            pa, pb = one('partial_begin'), one('partial_end')
            require(abs(pa-first_hold-15_000_000_000) <= tolerance,
                    'partial response timing differs')
            window('partial approval', pa, pb, partial)
        else:
            require(not named('partial_begin') and not named('partial_end'),
                    'unexpected partial approval')
        window('stale approval', one('stale_begin'), one('stale_end'), approval)
        window('selected rearm', rearm_begin, rearm_end, rearm)
        windows.sort(key=lambda item: item['begin_ps'])
        require(all(left['end_ps'] <= right['begin_ps'] for left, right in zip(windows, windows[1:])),
                'intervention windows overlap')
        assigned = set()
        groups = []
        def validate(label, selected, expected):
            require([(r['command'], r['nibble']) for r in selected] == expected,
                    label+' command sequence differs')
            require(tempo or all(r['engine'] == 1 for r in selected),
                    label+' selected the wrong engine')
            groups.append(dict(label=label, requests=len(selected),
                               request_begin_ps=selected[0]['request_ps'],
                               last_request_ps=selected[-1]['request_ps'],
                               ack_end_ps=selected[-1]['ack_ps']))
        for interval in windows:
            indices = [i for i, request in enumerate(requests)
                       if interval['begin_ps'] <= request['request_ps'] and
                       request['ack_ps'] <= interval['end_ps']]
            require(not assigned.intersection(indices), 'host request assigned more than once')
            validate(interval['label'], [requests[i] for i in indices], interval['expected'])
            assigned.update(indices)
        retry_holds = [hold for hold in holds if retry_begin <= hold < end]
        require(len(retry_holds) == 3, 'expected exactly three independently observed retry holds')
        retry_indices = [i for i, request in enumerate(requests) if retry_begin <= request['request_ps']]
        require(len(retry_indices) == 3*len(approval), 'retry does not contain exactly three approvals')
        for stage, hold in enumerate(retry_holds):
            indices = retry_indices[stage*len(approval):(stage+1)*len(approval)]
            require(not assigned.intersection(indices), 'retry request also assigned to another intervention')
            selected = [requests[i] for i in indices]
            # The trace records the settled OE edge one picosecond after the
            # RTL edge. Public loader toggles occur on subsequent clock edges.
            delay = selected[0]['request_ps']-hold
            require(100_000_000-1 <= delay < 101_000_000,
                    'retry approval does not start 100 us after its physical hold')
            require(selected[-1]['ack_ps'] < (retry_holds[stage+1] if stage < 2 else end),
                    'retry approval extends into the following hold')
            validate('retry approval '+str(stage+1), selected, approval)
            assigned.update(indices)
        require(assigned == set(range(len(requests))),
                'unaccounted host request outside declared interventions')
        frames = [frame for frame in _wire(rows) if begin <= frame['start_ps'] < end]
        require(len(frames) == 2, 'expected initial and retry wire transfers')
        group_by_label = {group['label']: group for group in groups}
        causality = []
        for phase, frame, samples in (('initial', frames[0], named('ack')),
                                      ('retry', frames[1], named('retry_ack'))):
            require(len(samples) == len(frame['acks']), 'controller ACK sample count differs')
            for stage, (value, sample) in enumerate(zip(frame['acks'], samples), 1):
                rise, fall = frame['ack_rises_ps'][stage-1], frame['ack_falls_ps'][stage-1]
                require(sample.get('value') == value and rise <= sample['t_ps'] < fall,
                        'controller ACK sample is outside its decoded clock pulse')
                if value != 0:
                    continue
                label = phase+' approval '+str(stage)
                require(label in group_by_label, 'successful ACK has no stage approval')
                group = group_by_label[label]
                # The final request is the command's execution opportunity.
                # Its returned transport ACK may coincide with device action;
                # require it by the controller sample, not before device action.
                require(group['last_request_ps'] <= rise,
                        'successful wire ACK preceded final approval request')
                require(group['ack_end_ps'] <= sample['t_ps'],
                        'successful controller ACK sample preceded transport acknowledgement')
                causality.append(dict(label=label, final_request_ps=group['last_request_ps'],
                                      host_ack_ps=group['ack_end_ps'], wire_ack_rise_ps=rise,
                                      controller_sample_ps=sample['t_ps']))
        report.update(first_hold_ps=first_hold, rearm_begin_ps=rearm_begin,
                      rearm_offset_ps=rearm_begin-first_hold, retry_holds_ps=retry_holds,
                      total_requests=len(requests), accounted_requests=len(assigned), groups=groups,
                      approval_before_ack=causality,
                      trace_sha256=digest(rows), events_sha256=digest(events),
                      contract_sha256=digest(contract), executed_simulations=0)
    except (ValueError, KeyError, TypeError, IndexError) as error:
        report['failures'].append(str(error))
    report['status'] = 'passed' if not report['failures'] else 'failed'
    return report


def controls(rows, events, contract):
    """Corrupt copied observations only; originals and DUT are untouched."""
    rows, events = _rows(rows), _read(events)
    if isinstance(contract, (str, Path)):
        contract = json.loads(Path(contract).read_text())
    baseline = audit_host(rows, events, contract)
    require(baseline['status'] == 'passed', 'controls require qualifying host evidence')
    tests = []
    def trial(name, mutate):
        r, e, c = copy.deepcopy((rows, events, contract))
        mutate(r, e, c)
        result = audit_host(r, e, c)
        tests.append(dict(name=name, rejected=result['status']=='failed', failures=result['failures']))
    def move_rearm(r, e, c):
        next(x for x in e if x['event']=='rearm_begin')['t_ps'] += 2_000_000
    trial('rearm_schedule_moved', move_rearm)
    def move_retry_hold(r, e, c):
        # Add an extra physical hold after the actual retry; pin resolution is
        # recomputed, so rejection must come from retry coverage/hold semantics.
        final_request = max(x['ack_ps'] for x in _host_requests(r, c['observe_begin_ps'], c['runtime_end_ps'], c['arm'].startswith('tempo')))
        at = final_request+20_000_000
        first, second = dict(_state(r, at)), dict(_state(r, at+1_000))
        first.update(t_ps=at, uio_oe=first['uio_oe'] | SCL, uio_out=first['uio_out'] & ~SCL)
        first['uio_in'] = first['external'] & (255 ^ first['uio_oe'] | first['uio_out'])
        second['t_ps'] = at+1_000
        r.extend([first, second]);r.sort(key=lambda x:x['t_ps'])
    trial('spurious_retry_hold', move_retry_hold)
    def late_retry_hold(r, e, c):
        old = baseline['retry_holds_ps'][0]
        new = old+2_000_000
        delayed = dict(_state(r, new), t_ps=new)
        for row in r:
            if old <= row['t_ps'] < new:
                row['uio_oe'] &= ~SCL
                row['uio_in'] = row['external'] & (255 ^ row['uio_oe'] | row['uio_out'])
        if not any(row['t_ps'] == new for row in r):
            r.append(delayed);r.sort(key=lambda row:row['t_ps'])
    trial('retry_hold_timing_moved', late_retry_hold)
    def hidden_approval(r, e, c):
        tempo = c['arm'].startswith('tempo')
        request_bit, ack_bit = (128, 16) if tempo else (1, 1)
        commands = ([(0, 6), (1, 8), (2, 12), (3, 10)]*4 if tempo else
                    [(0, 5), (1, 0), (2, 3)]*2)
        final_request = max(x['ack_ps'] for x in _host_requests(r, c['observe_begin_ps'], c['runtime_end_ps'], tempo))
        # Choose a quiet gap between captured transitions. The complete packet
        # (two for Flex to restore toggle polarity) is genuinely acknowledged
        # in the corrupted public observations, outside all declared windows.
        gap = next((a, b) for a, b in zip(r, r[1:])
                   if a['t_ps'] > final_request+10_000_000 and b['t_ps']-a['t_ps'] > 100_000)
        base = gap[0]; at = base['t_ps']+1_000
        level, ack = bool(base['ui_in'] & request_bit), bool(base['uo_out'] & ack_bit)
        for command, nibble in commands:
            level = not level
            ui = ((int(level)<<7) | (command<<4) | nibble if tempo else
                  (nibble<<4) | 8 | (command<<1) | int(level))
            req = dict(base, t_ps=at, ui_in=ui,
                       uo_out=(base['uo_out'] & ~ack_bit) | (ack_bit if ack else 0))
            ack = level
            done = dict(req, t_ps=at+1_000,
                        uo_out=(base['uo_out'] & ~ack_bit) | (ack_bit if ack else 0))
            r.extend([req, done]);at += 2_000
        r.append(dict(base, t_ps=at));r.sort(key=lambda x:x['t_ps'])
    trial('hidden_acknowledged_approval', hidden_approval)
    def early_wire_ack(r, e, c):
        # Defer only the final request/ACK of the first retry approval until
        # after its wire ACK rise. Keep the request order, original first
        # request time, payload, handshake latency and complete bus waveform.
        # This defeats separate "commands exist" / "wire ACK exists" checks.
        group = next(g for g in baseline['groups'] if g['label']=='retry approval 1')
        causal = next(g for g in baseline['approval_before_ack'] if g['label']=='retry approval 1')
        old_request, old_ack = group['last_request_ps'], group['ack_end_ps']
        new_request = causal['wire_ack_rise_ps']+1_000_000
        new_ack = new_request+old_ack-old_request
        request_bit, ack_bit = (128, 16) if c['arm'].startswith('tempo') else (1, 1)
        requested = dict(_state(r, new_request), t_ps=new_request)
        acknowledged = dict(_state(r, new_ack), t_ps=new_ack)
        requested['uo_out'] ^= ack_bit
        for row in r:
            if old_request <= row['t_ps'] < new_request:
                row['ui_in'] ^= request_bit
            if old_ack <= row['t_ps'] < new_ack:
                row['uo_out'] ^= ack_bit
        for inserted in (requested, acknowledged):
            if not any(row['t_ps'] == inserted['t_ps'] for row in r):
                r.append(inserted)
        r.sort(key=lambda row:row['t_ps'])
    trial('wire_ack_before_complete_approval', early_wire_ack)
    return dict(schema='stalled-host-host-controls-v1', passed=all(t['rejected'] for t in tests),
                tests=tests, rejected_count=sum(t['rejected'] for t in tests),
                baseline_audit_sha256=digest(baseline), executed_simulations=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run_folder', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    matrix = json.loads((args.run_folder/'matrix.json').read_text())
    results = []
    for spec in matrix:
        if spec['isolated']:
            continue
        folder = args.run_folder/spec['id']
        require(json.loads((folder/'contract.json').read_text()) == spec,
                'case contract differs from matrix')
        report = audit_host(folder/'trace.csv', folder/'events.csv', spec)
        record = dict(id=spec['id'], report=report)
        if report['status'] == 'passed':
            record['controls'] = controls(folder/'trace.csv', folder/'events.csv', spec)
        results.append(record)
    from experiments.stalled_host import audit as frozen_audit
    result = dict(schema='stalled-host-host-coverage-supplement-v1',
                  retrospective_observer=True, executed_simulations=0,
                  source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  helper_source_sha256=hashlib.sha256(Path(frozen_audit.__file__).read_bytes()).hexdigest(),
                  declaration_sha256=hashlib.sha256((args.run_folder/'declaration.json').read_bytes()).hexdigest(),
                  passed=bool(results) and all(r['report']['status']=='passed' and r['controls']['passed'] for r in results),
                  cases=results, case_count=len(results),
                  rejected_controls=sum(r.get('controls', {}).get('rejected_count', 0) for r in results))
    text = json.dumps(result, indent=2)+'\n'
    if args.output:
        args.output.write_text(text)
    else:
        print(text, end='')
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
