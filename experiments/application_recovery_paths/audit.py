# SPDX-License-Identifier: Apache-2.0
"""Independent public-wire and Linux-receipt observer for recovery.

The wire/transport decoders are shared with the retained independent RTL
observer, never with firmware or the I2C controller. Linux return values are
accepted only when the actual bus waveform has the corresponding result.
"""
import copy
import json
from pathlib import Path

from experiments.stalled_host.audit import (
    SDA, SCL, UART, _clip, _host_requests, _projection, _rows, _state,
    _uart, _wire, digest, require,
)


def _read(value):
    return json.loads(Path(value).read_text()) if isinstance(value, (str, Path)) else value


def _commands(rows, begin, end):
    """Decode complete flex commands from public nibble handshakes."""
    requests = _host_requests(rows, begin, end, False)
    result = []
    require(len(requests) % 3 == 0, 'incomplete three-frame host command')
    for offset in range(0, len(requests), 3):
        low, high, commit = requests[offset:offset+3]
        require([item['command'] for item in (low, high, commit)] == [0, 1, 2],
                'invalid host transport sequence')
        require(low['engine'] == high['engine'] == commit['engine'],
                'host command crosses engine selections')
        require(commit['nibble'] < 4, 'invalid host command opcode')
        for request in (low, high, commit):
            selected = _clip(rows, request['request_ps'], request['ack_ps'])
            require(all(row['ui_in'] == selected[0]['ui_in'] for row in selected),
                    'host payload changed before acknowledgement')
        result.append(dict(engine=low['engine'], command=commit['nibble'],
            value=low['nibble'] | (high['nibble'] << 4),
            begin_ps=low['request_ps'], request_ps=commit['request_ps'],
            ack_ps=commit['ack_ps']))
    return result


def _startup(observation):
    """Match programming, routes and readbacks to actual acknowledged pins."""
    rows = [dict(row) for row in observation['startup_rows']]
    origin = observation['zero_absolute_ps']
    rows += [dict(row, t_ps=row['t_ps']+origin) for row in observation['pin_rows']
             if row['t_ps'] <= 100_000_000]
    rows = _rows(rows)
    requests = _host_requests(rows, rows[0]['t_ps'], rows[-1]['t_ps'], False)
    expected, readbacks = [], []
    def frame(engine, transport, nibble):
        expected.append((engine, transport, nibble))
    def command(engine, opcode, value):
        frame(engine, 0, value & 15)
        frame(engine, 1, value >> 4)
        frame(engine, 2, opcode)
    def routes(engine, value):
        for logical in range(4):
            command(engine, 1, (value >> (logical*4)) & 15)
            command(engine, 3, 0x10+logical)
        command(engine, 3, 0x14)
        for logical in range(4):
            frame(engine, 3, logical+2)
            readbacks.append((len(expected)-1, (value >> (logical*4)) & 15))
    # These are physical route words, not imported implementation constants.
    require(observation['program']['routes'] == [0x520b, 0x20ce], 'declared physical routes differ')
    for engine in (0, 1):
        routes(engine, 0)
    for engine, value in enumerate((0x520b, 0x20ce)):
        routes(engine, value)
    images = [engine['words'] for engine in observation['program']['engines']]
    require([len(image) for image in images] == [11, 50], 'unexpected firmware dimensions')
    for engine, image in enumerate(images):
        for opcode, value in ((3, 0), (3, 2), (0, 0)):
            command(engine, opcode, value)
        for word in image:
            require(type(word) is int and 0 <= word < 65536, 'invalid declared firmware word')
            command(engine, 1, word & 255)
            command(engine, 2, word >> 8)
    command(1, 3, 1)
    command(0, 3, 1)
    require([(r['engine'], r['command'], r['nibble']) for r in requests] == expected,
            'public startup programming differs from declared images/routes')
    for request in requests:
        selected = _clip(rows, request['request_ps'], request['ack_ps'])
        require(all(row['ui_in'] == selected[0]['ui_in'] for row in selected),
                'startup fields changed before public acknowledgement')
        require(not _state(rows, request['ack_ps'])['uo_out'] & 128,
                'startup public loader error')
    for index, value in readbacks:
        require((_state(rows, requests[index]['ack_ps'])['uo_out'] >> 1) & 15 == value,
                'public route readback differs from requested route')
    require(abs(requests[-1]['request_ps']-origin) <= 1,
            'UART start epoch differs from its public request')
    return dict(requests=len(requests), readbacks=len(readbacks),
                programmed_words=[len(image) for image in images],
                absolute_uart_start_request_ps=requests[-1]['request_ps'],
                rows_sha256=digest(rows))


def audit(observations, reference, console, spec):
    report = dict(schema='application-recovery-paths-independent-audit-v1', status='failed', failures=[])
    try:
        obs, ref, spec = _read(observations), _read(reference), _read(spec)
        if isinstance(console, Path):
            console = console.read_text()
        require(obs['finished'] and obs['failure'] is None, 'unfinished Linux bridge')
        require(ref['finished'] and ref['failure'] is None, 'unfinished isolated reference')
        require(not obs['isolated'] and ref['isolated'], 'busy/reference identity differs')
        require(obs['case'] == spec and ref['case'] == spec, 'case identity differs')
        report['startup'] = _startup(obs)
        report['reference_startup'] = _startup(ref)
        require(obs['program'] == ref['program'], 'busy/reference firmware differs')
        rows, isolated = _rows(obs['pin_rows']), _rows(ref['pin_rows'])
        begin, end = 100_000_000, obs['end_ps']
        require(end == ref['end_ps'] == 50_000_000_000,
                'busy/reference intervals differ')
        require(rows[-1]['t_ps'] == isolated[-1]['t_ps'] == end, 'truncated pin capture')
        selected = _clip(rows, begin, end)
        require(all(row['rst_n'] == row['ena'] == 1 for row in selected),
                'reset or disable during session')
        require(all(not row['uio_oe'] & ~(SDA | SCL | UART) for row in selected),
                'undeclared driven pin')
        require(all(row['external'] & ~(SDA | SCL) == 255 & ~(SDA | SCL) for row in selected),
                'external source changed undeclared pin')
        require(all(row['rst_n'] == row['ena'] == 1 for row in _clip(isolated, begin, end)),
                'reset or disable during UART reference')
        require(all(not row['uio_oe'] & (SDA | SCL) for row in _clip(isolated, begin, end)),
                'isolated reference drove I2C')
        report['uart'] = _uart(rows, begin, end, 6_400_000)
        report['isolated_uart'] = _uart(isolated, begin, end, 6_400_000)
        require(_projection(rows, begin, end, UART) == _projection(isolated, begin, end, UART),
                'UART differs from isolated reference')

        events = obs['events']
        require(all(type(event.get('t_ps')) is int and isinstance(event.get('event'), str)
                    for event in events), 'invalid event record')
        require(all(b['t_ps'] >= a['t_ps'] for a, b in zip(events, events[1:])),
                'events are not monotonic')
        named = lambda name: [event for event in events if event['event'] == name]
        def one(name):
            found = named(name)
            require(len(found) == 1, 'expected one '+name)
            return found[0]['t_ps']

        frames = [frame for frame in _wire(rows) if begin <= frame['start_ps'] < end]
        require(len(frames) == 2, 'expected exactly initial and retry transfers')
        first, retry = frames
        contracts = {
            'healthy': ([0, 0, 0], [1000, 14500, 15000]),
            'lost-address': ([1], []),
            'lost-first-data': ([0, 1], [1000]),
            'lost-final-data': ([0, 0, 1], [1000, 14500]),
            'stale-payload-control': ([0, 0, 0], [1000, 14500, 15000]),
        }
        require(spec['id'] in contracts, 'unknown recovery case')
        expected_acks, response_us = contracts[spec['id']]
        failed = expected_acks[-1] == 1
        first_count = len(expected_acks)
        require(spec['first_errno'] == (5 if failed else 0) and
                spec['first_acks'] == expected_acks, 'contract outcome differs')
        require(first['bytes'] == [0x40, 0, 0x5a][:first_count],
                'initial wire payload/prefix differs')
        retry_fresh = retry['bytes'] == [0x40, 1, 0xa5]
        require(retry['bytes'] in ([0x40, 1, 0xa5], [0x40, 0, 0x5a]), 'unexpected retry payload')
        for frame in frames:
            require(frame['end_kind'] == 'stop', 'write did not complete STOP')
        require(first['acks'] == expected_acks, 'initial ACK/NACK result differs')
        require(retry['acks'] == [0, 0, 0], 'retry failed')
        for frame in frames:
            for ack, rise in zip(frame['acks'], frame['ack_rises_ps']):
                row = _state(rows, rise)
                require(bool(row['external'] & SDA), 'controller drove SDA during ACK')
                require(bool(row['uio_oe'] & SDA) == (ack == 0),
                        'ACK/NACK lacks matching target output ownership')
        holds = [row['t_ps'] for previous, row in zip(rows, rows[1:])
                 if begin <= row['t_ps'] < end and not previous['uio_oe'] & SCL
                 and row['uio_oe'] & SCL]
        require(len(holds) == first_count+3, 'hold count differs from completed bytes')
        first_hold = holds[0]
        require(abs(first_hold-one('first_hold')) <= 500_000, 'hold event differs from public OE')
        require(first['start_ps'] < first_hold < first['end_ps'] < retry['start_ps'],
                'hold/transfer order invalid')
        for hold in holds:
            release = next((row['t_ps'] for row in rows if row['t_ps'] > hold and
                            not row['uio_oe'] & SCL), None)
            require(release is not None, 'SCL hold never released')
            require(any(hold <= row['t_ps'] < release and row['external'] & SCL and
                        not row['uio_in'] & SCL for row in rows),
                    'hold never opposed released controller clock')
        release = next(row['t_ps'] for row in rows if row['t_ps'] > holds[first_count-1] and
                       not row['uio_oe'] & SCL)
        if failed:
            require(16_000_000_000 <= release-first_hold <= 16_100_000_000,
                    'failed operation missed fixed whole-operation deadline')
        else:
            require(first['end_ps'] < first_hold+16_000_000_000,
                    'healthy operation exceeded whole-operation deadline')
        stale_begin, stale_end = one('stale_begin'), one('stale_end')
        rearm_begin, rearm_end = one('rearm_begin'), one('rearm_end')
        require(abs(stale_begin-first_hold-34_000_000_000) <= 500_000,
                'stale approval not at declared 34 ms offset')
        require(stale_end-stale_begin >= 500_000_000, 'stale observation shorter than 500 us')
        require(abs(rearm_begin-first_hold-36_000_000_000) <= 500_000,
                'rearm not at declared 36 ms offset')
        require(first['end_ps'] < stale_begin < stale_end <= rearm_begin < rearm_end <= retry['start_ps'],
                'stale/rearm/retry order invalid')
        require(all(not row['uio_oe'] & (SDA | SCL)
                    for row in _clip(rows, first['end_ps'], rearm_begin)),
                'completed or expired operation revived before explicit rearm')
        if failed:
            require(all(not row['uio_oe'] & (SDA | SCL)
                        for row in _clip(rows, release, rearm_begin)),
                    'expired operation drove after release')

        commands = _commands(rows, begin, end)
        require(all(command['engine'] == 1 for command in commands),
                'host touched peer UART engine after observation began')
        require(all(command['command'] == 3 for command in commands),
                'firmware or routing changed during recovery')
        stale = [c for c in commands if stale_begin <= c['begin_ps'] and c['ack_ps'] <= stale_end]
        rearm = [c for c in commands if rearm_begin <= c['begin_ps'] and c['ack_ps'] <= rearm_end]
        require([c['value'] for c in stale] == [5], 'stale RESUME not publicly acknowledged')
        require([c['value'] for c in rearm] == [0, 1], 'rearm is not selected-engine STOP/START')
        initial = [c for c in commands if c['ack_ps'] < first['end_ps']]
        retries = [c for c in commands if retry['start_ps'] <= c['begin_ps'] < retry['end_ps']]
        require([c['value'] for c in initial] == [5]*len(response_us), 'initial approval commands differ')
        require([c['value'] for c in retries] == [5]*3, 'retry approvals differ')
        require(len(commands) == len(initial)+len(stale)+len(rearm)+len(retries),
                'unaccounted public command')
        for phase, frame, approvals in (('initial', first, initial), ('retry', retry, retries)):
            for stage, command in enumerate(approvals):
                require(command['request_ps'] <= frame['ack_rises_ps'][stage] and
                        command['ack_ps'] < frame['ack_falls_ps'][stage],
                        phase+' ACK preceded approval')
        schedule = [value*1_000_000 for value in response_us]
        require(spec['responses_us'] == [time//1_000_000 for time in schedule], 'declared schedule differs')
        for command, offset in zip(initial, schedule):
            require(abs(command['begin_ps']-first_hold-offset) <= 500_000,
                    'initial public approval schedule differs')
        for command, hold in zip(retries, holds[first_count:]):
            require(99_500_000 <= command['begin_ps']-hold <= 100_500_000,
                    'retry approval not 100 us after physical hold')

        # Each Linux request/reply is recorded in both the guest's serial log
        # and the independent simulator transport ledger. Require all of them.
        rpc = obs['rpc']
        require(len(rpc) == 8 and [item['direction'] for item in rpc] == ['request', 'response']*4,
                'expected two xfers, one recovery query and finish')
        requests, replies = rpc[::2], rpc[1::2]
        require([item['payload']['id'] for item in requests] == [1, 2, 3, 4] and
                [item['payload']['id'] for item in replies] == [1, 2, 3, 4], 'RPC ids differ')
        require([item['payload']['op'] for item in requests] == ['xfer', 'irq', 'xfer', 'finish'],
                'Linux operation order differs')
        serial_requests = [json.loads(line.split('LI_REQUEST ', 1)[1]) for line in console.splitlines()
                           if line.startswith('LI_REQUEST ')]
        serial_replies = [json.loads(line.split('LI_RESPONSE ', 1)[1]) for line in console.splitlines()
                          if line.startswith('LI_RESPONSE ')]
        require(serial_requests == [item['payload'] for item in requests] and
                serial_replies == [item['payload'] for item in replies], 'guest and bridge ledgers differ')
        xfers = [(requests[i], replies[i]) for i in (0, 2)]
        for index, ((request, reply), frame) in enumerate(zip(xfers, frames)):
            messages = request['payload']['msgs']
            require(len(messages) == 1 and messages[0]['addr'] == 0x20 and
                    messages[0]['flags'] & ~0x0200 == 0 and messages[0]['data'] == ([0, 0x5a] if index == 0 else retry['bytes'][1:]),
                    'unexpected Linux transfer request')
            require(request['t_ps'] <= frame['start_ps'] < frame['end_ps'] <= reply['t_ps'],
                    'wire transfer outside corresponding Linux RPC')
            expected_status = -5 if index == 0 and failed else 1
            require(reply['payload']['status'] == expected_status,
                    'Linux adapter return differs from physical ACK/NACK')
            require(reply['payload'].get('irq') == 0, 'unexpected IRQ assertion')
        require(requests[1]['t_ps'] >= first['end_ps'] and replies[1]['t_ps'] >= rearm_end and
                requests[2]['t_ps'] >= replies[1]['t_ps'], 'guest recovery query ordering differs')
        require(all(item['payload']['status'] == 0 for item in (replies[1], replies[3])),
                'control RPC failed')
        guest_results = [json.loads(line.split('SHR_RESULT ', 1)[1]) for line in console.splitlines()
                         if line.startswith('SHR_RESULT ')]
        expected_results = [dict(phase='initial', **{'return': -1 if failed else 1}, errno=5 if failed else 0),
                            dict(phase='retry', **{'return': 1}, errno=0)]
        require(guest_results == expected_results, 'actual userspace ioctl return/errno differs')
        sessions = [json.loads(line.split('SHR_SESSION ', 1)[1]) for line in console.splitlines()
                    if line.startswith('SHR_SESSION ')]
        require(len(sessions) == 2 and [item['phase'] for item in sessions] == ['initial', 'retry'],
                'missing application descriptor receipts')
        require(sessions[0]['pid'] == sessions[1]['pid'] and sessions[0]['pid'] > 0 and
                sessions[0]['fd'] == sessions[1]['fd'] and sessions[0]['fd'] >= 3,
                'retry did not use the same application process/descriptor')
        require([item['payload'] for item in sessions] == [[0, 0x5a], retry['bytes'][1:]],
                'application payload differs from actual wire')
        require(console.splitlines().count('SHR_COMPLETE') == 1, 'guest did not complete once')
        fixture_controls = [line for line in console.splitlines() if line.startswith('SHR_FIXTURE_CONTROL ')]
        require(fixture_controls == ['SHR_FIXTURE_CONTROL oversized_positive_status_rejected errno=71', 'SHR_FIXTURE_CONTROL wrong_response_id_rejected errno=71', 'SHR_FIXTURE_CONTROL partial_response_rejected errno=22'],
                'kernel fixture did not reject malformed/stale responses')
        require(console.index(fixture_controls[-1]) < console.index('SHR_RESULT '),
                'kernel error-path control did not precede initial ioctl result')
        require('LI_ERROR ' not in console and 'Kernel panic' not in console, 'guest/boot reported failure')

        channel_open = named('approval_channel_open')
        require(len(channel_open) == 1 and type(channel_open[0]['value']) is int and
                channel_open[0]['value'] > 0, 'missing separate approval-client process')
        channel_replies = named('approval_channel_reply')
        require([entry['payload'] for entry in channel_replies] ==
                [dict(stage=i+1, offset_us=time//1_000_000) for i, time in enumerate(schedule)],
                'approval channel replies differ')
        eof = named('approval_channel_eof')
        require([event['value'] for event in eof] == ([first_count] if failed else []),
                'approval channel did not end at declared stage')
        exit_events = named('approval_client_exit')
        require(len(exit_events) == 1 and exit_events[0]['value'] == 0 and
                not exit_events[0]['stdout'] and not exit_events[0]['stderr'], 'approval client failed')
        if failed:
            disconnected = one('disconnect_begin')
            require(abs(eof[0]['t_ps']-holds[first_count-1]) <= 500_000 and
                    eof[0]['t_ps'] == disconnected < release < stale_begin,
                    'client loss did not precede deadline release')
            quiet = _clip(rows, disconnected, one('disconnect_end'))
            require(all(row['ui_in'] == quiet[0]['ui_in'] for row in quiet),
                    'host interface changed while client disconnected')
        report.update(case_id=spec['id'], expected_initial_errno=5 if failed else 0,
            first_hold_ps=first_hold, final_release_ps=release, release_latency_ps=release-first_hold,
            frames=frames, public_commands=commands, rpc_count=len(requests), guest_results=guest_results,
            trace_sha256=digest(rows), reference_sha256=digest(isolated),
            observation_sha256=digest(obs), spec_sha256=digest(spec),
            same_descriptor=sessions[0]['fd'], application_pid=sessions[0]['pid'],
            fixture_controls=fixture_controls, retry_fresh=retry_fresh)
        # This check comes last so the actual stale-payload control must first
        # satisfy every wire, kernel, cleanup and UART requirement above.
        require(retry_fresh, 'retry payload is not fresh')
    except (ValueError, KeyError, TypeError, IndexError, StopIteration) as error:
        report['failures'].append(str(error))
    report['status'] = 'passed' if not report['failures'] else 'failed'
    return report


def controls(observations, reference, console, spec):
    """Deliberately corrupt copied observations; never execute or alter DUT."""
    obs, ref, spec = _read(observations), _read(reference), _read(spec)
    if isinstance(console, Path):
        console = console.read_text()
    baseline = audit(obs, ref, console, spec)
    require(baseline['status'] == 'passed', 'controls require qualifying original evidence')
    tests = []
    def trial(name, mutation):
        o, r, c, s = copy.deepcopy((obs, ref, console, spec))
        o, r, c, s = mutation(o, r, c, s)
        result = audit(o, r, c, s)
        tests.append(dict(name=name, rejected=result['status'] == 'failed', failures=result['failures']))
    def corrupt(name, mutate):
        def action(o, r, c, s):
            mutate(o, r, s)
            return o, r, c, s
        trial(name, action)
    corrupt('truncated_uart_reference', lambda o, r, s: r['pin_rows'].pop())
    corrupt('invented_adapter_status', lambda o, r, s: o['rpc'][1]['payload'].update(status=123))
    corrupt('different_guest_request', lambda o, r, s: o['rpc'][0]['payload']['msgs'][0].update(data=[0, 0x5b]))
    corrupt('invalid_pin_resolution', lambda o, r, s: o['pin_rows'][len(o['pin_rows'])//2].update(uio_in=0))
    corrupt('moved_rearm_schedule', lambda o, r, s: next(e for e in o['events'] if e['event']=='rearm_begin').update(t_ps=baseline['first_hold_ps']+35_000_000_000))
    def app_result(o, r, c, s):
        lines = c.splitlines()
        index = next(i for i, line in enumerate(lines) if line.startswith('SHR_RESULT '))
        value = json.loads(lines[index].split('SHR_RESULT ', 1)[1])
        value.update(errno=123)
        lines[index] = 'SHR_RESULT '+json.dumps(value)
        return o, r, '\n'.join(lines), s
    trial('invented_userspace_errno', app_result)
    trial('invented_fixture_guard_success', lambda o, r, c, s:
          (o, r, c.replace('oversized_positive_status_rejected errno=71',
                          'oversized_positive_status_rejected errno=0'), s))
    def channel_reply(o, r, s):
        event = next((event for event in o['events'] if event['event']=='approval_channel_reply'), None)
        if event is not None: event['payload']['stage'] = 99
        else: next(event for event in o['events'] if event['event']=='approval_channel_eof')['value'] = 99
    corrupt('approval_channel_receipt_corrupted', channel_reply)
    def client_exit(o, r, s):
        next(event for event in o['events'] if event['event']=='approval_client_exit')['value'] = 1
    corrupt('approval_client_crash_hidden', client_exit)
    def peer_reset(o, r, s):
        next(row for row in o['pin_rows'] if row['t_ps'] > 100_000_000)['rst_n'] = 0
    corrupt('reset_hidden_during_recovery', peer_reset)
    def uart_edge(o, r, s):
        row = next(row for row in o['pin_rows'] if row['t_ps'] > 101_000_000)
        row['uio_out'] ^= UART
        row['uio_in'] = row['external'] & (255 ^ row['uio_oe'] | row['uio_out'])
    corrupt('corrupted_uart_edge', uart_edge)
    return dict(schema='application-recovery-paths-observer-controls-v1', passed=all(t['rejected'] for t in tests),
                rejected_count=sum(t['rejected'] for t in tests), tests=tests,
                baseline_audit_sha256=digest(baseline), executed_simulations=0)
