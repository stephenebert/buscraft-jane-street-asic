# SPDX-License-Identifier: Apache-2.0
"""Reconstruct accepted upload frames, elapsed time and UART from public traces."""
import argparse
import bisect
from collections import Counter
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET

if not __debug__:
    raise SystemExit('This evidence audit requires Python assertions; do not use -O.')

RTL_HASHES = {
    'src/flex_core.v': '8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4',
    'src/flex_loader.v': '0b34b801d3210a68643392accc79639e2faf9344462176c67f2308faefbd8325',
    'src/flex_top.v': '6906ac6fb0fbe0c8b65195696c17b34e1466e9298a302970d2ad0766a8258c46',
}
REVIEWED_VM = '289fea435e23c025598b4983ea19d2962a0cdab916d853b8ddeb1cf0c03dd9d8'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def frames_between(acks, lo, hi):
    frames = [row for row in acks if lo < row['t_ps'] <= hi and row['rst_n']]
    for row in frames:
        assert row['clk'] == 1
        assert row['uo_out'] & 1 == row['ui_in'] & 1
        assert not row['uo_out'] & 128
    return frames


def decode_commands(frames):
    pending = {}
    result = []
    for row in frames:
        fields = row['ui_in']
        engine, transport, nibble = fields >> 3 & 1, fields >> 1 & 3, fields >> 4
        if transport == 0:
            assert engine not in pending
            pending[engine] = [nibble, None]
        elif transport == 1:
            assert engine in pending and pending[engine][1] is None
            pending[engine][1] = nibble
        elif transport == 2:
            low, high = pending.pop(engine)
            assert high is not None
            result.append((engine, nibble, low | high << 4))
        else:
            assert nibble in range(6)
    assert not pending
    return result


def upload_commands(engine, words):
    result = [(engine, 3, 0), (engine, 3, 2), (engine, 0, 0)]
    for word in words:
        result.extend([(engine, 1, word & 255), (engine, 2, word >> 8)])
    return result


def decode_uart(outputs, lo, hi):
    """Decode 8-N-1 at bit centers and check the full stable bit interiors."""
    times = [row['t_ps'] for row in outputs]

    def row_at(t):
        index = bisect.bisect_right(times, t)-1
        assert index >= 0
        return outputs[index]

    def value(t):
        row = row_at(t)
        assert row['uio_oe'] & 16
        return row['uio_out'] >> 4 & 1

    period = 6_400_000
    decoded = []
    next_start = lo
    for before, after in zip(outputs, outputs[1:]):
        start = after['t_ps']
        if (start < next_start or start+10*period > hi or not after['uio_oe'] & 16
                or not (before['uio_out'] & 16 and not after['uio_out'] & 16)):
            continue
        assert value(start+period/2) == 0
        byte = sum(value(start+(bit+1.5)*period) << bit for bit in range(8))
        assert value(start+9.5*period) == 1
        for bit in range(10):
            expected = value(start+(bit+.5)*period)
            left, right = start+bit*period+1000, start+(bit+1)*period-1000
            interior = [row_at(left)] + outputs[
                bisect.bisect_left(times, left):bisect.bisect_right(times, right)]
            assert all(row['uio_oe'] & 16 and (row['uio_out'] >> 4 & 1) == expected
                       for row in interior)
        decoded.append(dict(start_ps=start, byte=byte))
        next_start = start+9.5*period
    assert len(decoded) >= 2
    assert [row['byte'] for row in decoded] == [66 if i % 2 == 0 else 67 for i in range(len(decoded))]
    return decoded


def audit(folder):
    load = lambda name: json.loads((folder/(name+'.json')).read_text())
    execution, payload = load('execution'), load('payload')
    assert execution['status'] == 'passed' and execution['exit'] == 0
    assert execution['sources_unchanged']
    settings = {key: value for key, value in payload.items() if key not in ('cases', 'uart_words')}
    assert execution['settings'] == settings
    tests = list(ET.parse(folder/'results.xml').iter('testcase'))
    assert len(tests) == 1 and all(tests[0].find(k) is None for k in ('failure', 'error', 'skipped'))
    sources = load('sources')
    assert all(sha(folder/'source'/name) == digest for name, digest in sources.items())
    assert all(sources[name] == digest for name, digest in RTL_HASHES.items())
    result = load('result')
    assert result['status'] == 'passed'
    if result['report']['implementation'] == 'micropython':
        assert execution['runtime_sha256'] == REVIEWED_VM
        assert execution['heap'] == '128K'
    calls, marks, pins = load('rpc'), load('marks'), load('pins')
    acks, outputs, bus = load('acks'), load('outputs'), load('bus')
    assert len(calls) == len(pins)
    api_ps = payload['api_cost_ns']*1000
    previous_id = 0
    for call, row in zip(calls, pins):
        request = call['request']
        assert request['id'] == previous_id+1 == call['response']['id']
        previous_id = request['id']
        assert row['t_ps'] == call['end_ps']
        assert not row['pico_oe'] & row['uio_oe']
        wait_ps = (request.get('ms', 0)*1_000_000_000 if request['op'] == 'wait' else
                   request.get('us', 0)*1_000_000 if request['op'] == 'wait_us' else 0)
        expected_ps = 0 if request['op'] in ('mark', 'finish') else api_ps+wait_ps
        assert call['end_ps']-call['start_ps'] == expected_ps
    for before, after in zip(pins, pins[1:]):
        if before['pwm'] == after['pwm'] == 1:
            assert abs(after['edges']-before['edges']-(after['t_ps']-before['t_ps'])/50_000) <= 1
    records = {entry['name']: entry for entry in result['report']['cases']}
    assert len(records) == len(payload['cases']) == len(result['report']['cases'])
    reports = []
    for case in payload['cases']:
        name = case['name']
        selected = [mark for mark in marks if mark['case'] == name]
        stages = {mark['stage']: mark for mark in selected}
        assert len(stages) == len(selected)
        assert {mark['stage']: mark['pins'] for mark in selected} == records[name]['checkpoints']

        def interval(first, last):
            a, b = stages[first], stages[last]
            chunk = calls[a['rpc_index']+1:b['rpc_index']]
            ops = [call for call in chunk if call['request']['op'] not in ('mark', 'finish')]
            count = Counter(call['request']['op']+(':'+call['request']['name']
                            if 'name' in call['request'] else '') for call in ops)
            wait = sum(call['request'].get('us', 0)*1000 for call in ops if call['request']['op'] == 'wait_us')
            wait += sum(call['request'].get('ms', 0)*1_000_000 for call in ops if call['request']['op'] == 'wait')
            measured = (b['pins']['t_ps']-a['pins']['t_ps'])//1000
            assert measured == len(ops)*payload['api_cost_ns']+wait
            frames = frames_between(acks, a['pins']['t_ps'], b['pins']['t_ps'])
            return dict(modeled_ns=measured, explicit_wait_ns=wait,
                        api_cost_ns=len(ops)*payload['api_cost_ns'], rpc_count=len(ops),
                        rpc_breakdown=dict(sorted(count.items())), frames=len(frames),
                        wall_ns=b['wall_ns']-a['wall_ns'])

        upload_lo, upload_hi = stages['peer']['pins']['t_ps'], stages['upload']['pins']['t_ps']
        upload = frames_between(acks, upload_lo, upload_hi)
        assert len(upload) == 6*len(case['words'])+13
        assert decode_commands(upload) == upload_commands(0, case['words'])
        route_reads = [row for row in upload if row['ui_in'] >> 1 & 3 == 3]
        assert [row['ui_in'] >> 4 for row in route_reads] == [2, 3, 4, 5]
        assert [(row['uo_out'] >> 1) & 15 for row in route_reads] == [0, 1, 10, 3]
        assert records[name]['loaded']['program_word_count'] == len(case['words'])
        expected_hash = hashlib.sha256(bytes(byte for word in case['words']
                    for byte in (word >> 8, word & 255))).hexdigest()
        assert records[name]['loaded']['program_sha256'] == expected_hash
        peer_frames = frames_between(acks, stages['routes']['pins']['t_ps'], stages['peer']['pins']['t_ps'])
        peer_commands = decode_commands(peer_frames)
        expected_peer = upload_commands(1, payload['uart_words'])
        assert peer_commands[:len(expected_peer)] == expected_peer
        peer_starts = [row for row in peer_frames if row['ui_in'] >> 3 & 1 == 1
                       and row['ui_in'] >> 1 & 3 == 2 and row['ui_in'] >> 4 == 3]
        assert peer_commands[-1] == (1, 3, 1)
        # The final command frame above is START; select exact corresponding ACK.
        uart_start = peer_starts[-1]['t_ps']
        last_stage = 'event' if case['arm'] else 'peer_observed'
        uart_hi = stages[last_stage]['pins']['t_ps']
        decoded = decode_uart(outputs, uart_start, uart_hi)
        live = [row for row in pins if upload_lo <= row['t_ps'] <= uart_hi]
        assert live and all(row['rst_n'] == row['pwm'] == 1 and row['uio_oe'] & 16 for row in live)
        item = dict(name=name, words=len(case['words']),
                    interpretation=case['interpretation'],
                    startup=interval('begin', 'startup'), routes=interval('startup', 'routes'),
                    peer_setup=interval('routes', 'peer'), upload=interval('peer', 'upload'),
                    uart_decoded_frames=len(decoded), uart_first_bytes=[row['byte'] for row in decoded[:6]])
        if case['arm']:
            armed = stages['armed']['pins']
            assert armed['uo_out'] & 224 == 32 and not armed['uio_out'] & 4
            assert records[name]['arm']['state'] == 'armed'
            arm_frames = frames_between(acks, stages['host_ready']['pins']['t_ps'], armed['t_ps'])
            assert len(arm_frames) == 7 and decode_commands(arm_frames) == [(0, 3, 1)]
            event = stages['event']['pins']
            rises = [after for before, after in zip(outputs, outputs[1:])
                     if armed['t_ps'] < after['t_ps'] <= event['t_ps'] and
                     not before['uio_out'] & 4 and after['uio_out'] & 4]
            assert len(rises) == 1 and rises[0]['uio_oe'] & 4
            target = [row for row in bus if row['label'] == 'data one fall 3']
            assert len(target) == 1 and target[0]['t_ps'] < rises[0]['t_ps']
            next_input = next(row for row in bus if row['t_ps'] > target[0]['t_ps'])
            assert rises[0]['t_ps'] < next_input['t_ps']
            assert records[name]['event']['event_seen'] and records[name]['finish']['stimulus_valid']
            item.update(arm=interval('host_ready', 'armed'),
                        host_wait=interval('upload', 'host_ready'),
                        cold_to_armed=interval('begin', 'armed'),
                        event_rise_ps=rises[0]['t_ps'],
                        event_after_input_ps=rises[0]['t_ps']-target[0]['t_ps'],
                        selected_input_fall_ps=target[0]['t_ps'])
        reports.append(item)
    return dict(passed=True, runtime=result['report']['implementation'],
                auditor_sha256=sha(Path(__file__)),
                runtime_sha256=execution['runtime_sha256'], settings=execution['settings'],
                cases=reports, source_files=len(sources), frozen_rtl_hashes=RTL_HASHES,
                source_capture_sha256=sha(folder/'sources.json'),
                memory_after_gc=result['report']['memory_after_gc'],
                note='Modeled latency and socket/simulator wall time are distinct; neither measures board SDK or USB latency.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    args = parser.parse_args()
    try:
        report = audit(args.folder)
    except Exception as error:
        report = dict(passed=False, error=repr(error))
        (args.folder/'audit.json').write_text(json.dumps(report, indent=2)+'\n')
        raise
    (args.folder/'audit.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report))


if __name__ == '__main__':
    main()
