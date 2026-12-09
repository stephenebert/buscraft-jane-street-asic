# SPDX-License-Identifier: Apache-2.0
"""Independent public-wire observer for the frozen short-pulse Linux experiment.

Imports only the older wire/loader decoders and a non-executing cpio reader.
Does not import a peripheral, controller, stimulus compiler, or DUT runner.
Qualification failures and valid disagreements with predictions are separate.
This validates recorded evidence, not malicious-host-proof attestation.
"""
import argparse
import bisect
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

from experiments.linux_integration.audit import frames, require, interface, host_value
from experiments.linux_integration.provenance import cpio_files

VARIANTS = ('old', 'complete_fix')
ROOT = Path(__file__).resolve().parents[2]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def canonical_sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def image_sha(words):
    return hashlib.sha256(b''.join(word.to_bytes(2, 'big') for word in words)).hexdigest()


def validate_rows(rows, end_ps):
    require(len(rows) > 100, 'missing pin evidence')
    require(type(end_ps) is int and rows[-1]['t_ps'] == end_ps, 'trace endpoint not recorded')
    require(all(type(r['t_ps']) is int and r['t_ps'] >= 0 for r in rows), 'invalid timestamp')
    require(all(b['t_ps'] > a['t_ps'] for a, b in zip(rows, rows[1:])), 'nonmonotonic pin timestamps')
    for row in rows:
        for field in ('ui_in', 'uio_in', 'uio_out', 'uio_oe', 'uo_out'):
            require(type(row[field]) is int and 0 <= row[field] <= 255, 'unknown or invalid public byte: '+field)
        for field in ('rst_n', 'ena'):
            require(type(row[field]) is int and row[field] in (0, 1), 'unknown or invalid public bit: '+field)


def dual_loader(rows, obs, isolated=False):
    """Decode both program images/routes from the shared public transport.

    No assembler, host implementation, hardware table or internal DUT signal
    supplies an instruction or readback. Byte assembly is shared; instruction
    pointers and memories are per engine. Commands after either final START
    cannot silently replace that engine's firmware.
    """
    require(obs['hardware_profile'] == 'flex-v3' and obs['engine'] == 1,
            'experiment requires flex-v3 trigger engine 1')
    meta = obs['short_pulse']
    require(meta['uart_engine'] == 0 and meta['uart_mapping'] == [3, 0, 2, 5]
            and meta['uart_writable_mask'] == 1, 'incorrect peer UART routes')
    request = 0; pending = None; previous_fields = None; fields_since = 0
    low = high = low_engine = None
    memory = [{}, {}]; address = [0, 0]; low_word = [None, None]
    commands = [[], []]; readbacks = []; starts = {}; last_ack = None
    for row in rows:
        fields = row['ui_in'] & 254
        if fields != previous_fields:
            previous_fields = fields; fields_since = row['t_ps']
        if not row['rst_n']:
            require(not starts and pending is None, 'reset after programming/START')
            request = row['ui_in'] & 1
            require(request == 0, 'loader REQ nonzero during reset')
            continue
        req = row['ui_in'] & 1
        if pending is not None:
            require(fields == pending[1], 'loader fields changed before ACK')
        if req != request:
            require(pending is None, 'loader request before previous ACK')
            require(row['t_ps'] - fields_since >= 50000, 'loader setup shorter than one clock')
            pending = (req, fields, row['t_ps']); request = req
        if pending is None or row['uo_out'] & 1 != pending[0]:
            continue
        require(not row['uo_out'] & 128, 'loader error at ACK')
        _, fields, begin = pending
        engine = (fields >> 3) & 1; transport = (fields >> 1) & 3; nibble = fields >> 4
        require(engine not in starts, 'host operation after engine START')
        last_ack = row['t_ps']
        if transport == 0:
            require(low is high is None, 'unconsumed loader byte')
            low = nibble; low_engine = engine
        elif transport == 1:
            require(low is not None and high is None and low_engine == engine, 'unpaired loader high nibble')
            high = nibble
        elif transport == 2:
            require(low is not None and high is not None and low_engine == engine and nibble < 4,
                    'incomplete or wrong-engine command byte')
            value = low | high << 4; low = high = None
            commands[engine].append((nibble, value, begin, row['t_ps']))
            if nibble == 0:
                require(0 <= value < 128, 'invalid instruction address')
                address[engine] = value
            elif nibble == 1:
                low_word[engine] = value
            elif nibble == 2:
                require(low_word[engine] is not None and 0 <= address[engine] < 128,
                        'invalid program word')
                require(address[engine] not in memory[engine], 'program word overwritten')
                memory[engine][address[engine]] = low_word[engine] | value << 8
                address[engine] += 1; low_word[engine] = None
            elif value == 2:
                require(not memory[engine], 'CLEAR after program loading')
                address[engine] = 0; low_word[engine] = None
            elif value == 1:
                require(low_word[engine] is None and memory[engine], 'START with incomplete program')
                starts[engine] = dict(request_ps=begin, ack_ps=row['t_ps'])
        else:
            require(low is high is None and nibble in range(2, 6), 'invalid route readback')
            readbacks.append((engine, nibble, (row['uo_out'] >> 1) & 15))
        pending = None
    require(pending is None and low is high is None, 'incomplete loader capture')
    require(set(starts) == ({0} if isolated else {0, 1}), 'wrong set of started engines')
    if not isolated:
        require(starts[0]['ack_ps'] < starts[1]['request_ps'], 'engines started out of order')
    expected_readbacks = [(engine, logical + 2, physical | (8 if mask & (1 << logical) else 0))
                          for engine, mapping, mask in ((0, [3, 0, 2, 5], 0), (1, [6, 4, 1, 7], 0),
                                                        (0, [3, 0, 2, 5], 1), (1, [6, 4, 1, 7], 4))
                          for logical, physical in enumerate(mapping)]
    programs = []
    for engine, mapping, mask in ((0, [3, 0, 2, 5], 1), (1, [6, 4, 1, 7], 4)):
        nibbles = [physical | (8 if mask & (1 << logical) else 0)
                   for logical, physical in enumerate(mapping)]
        prefix = [(3, 0)]
        for logical, physical in enumerate(mapping):
            prefix.extend([(1, physical), (3, 0x10 + logical)])
        prefix.append((3, 0x14))
        for logical, value in enumerate(nibbles):
            prefix.extend([(1, value), (3, 0x10 + logical)])
        prefix.append((3, 0x14))
        command_values = [c[:2] for c in commands[engine]]
        require(command_values[:len(prefix)] == prefix, 'route programming differs from declaration')
        require(sorted(memory[engine]) == list(range(len(memory[engine]))), 'noncontiguous program image')
        words = [memory[engine][i] for i in range(len(memory[engine]))]
        expected_tail = [] if isolated and engine == 1 else [(3, 2), (0, 0)]
        for word in words:
            expected_tail.extend([(1, word & 255), (2, word >> 8)])
        if not isolated or engine == 0:
            expected_tail.append((3, 1))
        require(command_values[len(prefix):] == expected_tail, 'unexpected program-load/control command')
        programs.append(words)
    require(readbacks == expected_readbacks, 'route readbacks missing or different')
    require(programs[0] == meta['uart_program_words'] and image_sha(programs[0]) == meta['uart_program_sha256'],
            'UART firmware differs from actual public-loader image')
    require(meta['uart_bit_period_clocks'] == 128 and meta['uart_payload_hex'] == b'IRQ READY\r\n'.hex(),
            'UART format differs from declared fixture')
    return dict(programs=programs, starts=starts, last_ack_ps=last_ack)


def uart_projection(rows, origin, end):
    """Canonicalize only redundant same-value rows; never shift an edge."""
    require(type(origin) is int and type(end) is int and rows[0]['t_ps'] <= origin < end <= rows[-1]['t_ps'],
            'UART capture interval outside recorded trace')
    times = [row['t_ps'] for row in rows]
    first = rows[bisect.bisect_right(times, origin) - 1]
    previous = ((first['uio_out'] >> 3) & 1, (first['uio_oe'] >> 3) & 1)
    result = [(0, *previous)]
    for row in rows[bisect.bisect_right(times, origin):bisect.bisect_right(times, end)]:
        value = ((row['uio_out'] >> 3) & 1, (row['uio_oe'] >> 3) & 1)
        if value != previous:
            result.append((row['t_ps'] - origin, *value)); previous = value
    result.append((end - origin, *previous))
    return result


def uart_decode(projection):
    """Check continuous 8N1 bytes and every pin/OE edge, including tail.

    Complete frames must match the repeating declared text. An incomplete
    final frame is identified and checked up to the exact trace endpoint.
    This decoder is independent of the program generator; equality to the
    stopped-trigger reference is a separate, stricter timing comparison.
    """
    period = 128 * 50000; payload = b'IRQ READY\r\n'
    times = [row[0] for row in projection]
    def at(t): return projection[bisect.bisect_right(times, t) - 1][1:]
    enabling = next((row[0] for a, row in zip(projection, projection[1:]) if not a[2] and row[2]), None)
    require(enabling is not None, 'UART output was never enabled')
    require(all(row[2] == 1 for row in projection if row[0] >= enabling), 'UART output enable dropped')
    edges = [row[0] for a, row in zip(projection, projection[1:]) if a[1] == 1 and row[1] == 0 and row[2]]
    require(edges, 'UART emitted no start edge')
    end = projection[-1][0]; start = edges[0]; frames = []; all_bits = []
    while start < end:
        byte = payload[len(frames) % len(payload)]
        bits = [0] + [(byte >> bit) & 1 for bit in range(8)] + [1]
        available_end = min(start + 10 * period, end)
        for bit, value in enumerate(bits):
            lo = start + bit * period; hi = min(lo + period, end)
            if lo >= end: break
            require(at(lo) == (value, 1), 'UART bit boundary/value mismatch')
            require(all(row[1:] == (value, 1) for row in projection
                        if lo < row[0] < hi), 'UART output glitches within bit')
            all_bits.append((lo, hi, value))
        if start + 10 * period > end:
            require(frames, 'UART observation contains no complete frame')
            return dict(complete_frames=len(frames), decoded_hex=bytes(frames).hex(),
                        partial_final_frame=True, first_start_ps=edges[0], end_ps=end)
        frames.append(byte)
        next_start = next((t for t in edges if t >= start + 10 * period), None)
        if next_start is None:
            require(all(row[1:] == (1, 1) for row in projection if row[0] >= available_end), 'UART tail is not idle')
            break
        require(all(row[1:] == (1, 1) for row in projection if available_end <= row[0] < next_start),
                'UART inter-frame idle glitch')
        start = next_start
    require(frames, 'no complete UART frame')
    return dict(complete_frames=len(frames), decoded_hex=bytes(frames).hex(),
                partial_final_frame=False, first_start_ps=edges[0], end_ps=end)


def compare_uart(obs, isolated):
    meta = obs['short_pulse']
    validate_rows(isolated['pin_rows'], isolated['end_ps'])
    require(isolated['finished'] and isolated['failure'] is None, 'isolated UART incomplete')
    require(isolated['program_words'] == meta['uart_program_words']
            and isolated['program_sha256'] == meta['uart_program_sha256'], 'isolated UART image mismatch')
    busy_loader = dual_loader(obs['pin_rows'], obs)
    reference_loader = dual_loader(isolated['pin_rows'], dict(hardware_profile='flex-v3', engine=1,
                                                            short_pulse=meta), isolated=True)
    require(all(not r['uio_oe'] & ~(1 << 3) for r in isolated['pin_rows']), 'isolated reference drove another pin')
    for row in isolated['pin_rows']:
        if row['t_ps'] >= reference_loader['starts'][0]['ack_ps']:
            require(row['rst_n'] == row['ena'] == 1 and row['uo_out'] & 0xe0 == 0x20,
                    'isolated UART stopped, faulted, reset or disabled')
    origin = meta['uart_observation_origin_ps']; end = meta['uart_observation_end_ps']
    require(end == obs['end_ps'], 'busy UART observation truncated before case end')
    require({k:v-origin for k,v in busy_loader['starts'][0].items()} ==
            {k:v-isolated['origin_ps'] for k,v in reference_loader['starts'][0].items()},
            'UART normalization epochs not aligned to actual public-loader START')
    require(origin < busy_loader['starts'][0]['request_ps'] and isolated['origin_ps'] < reference_loader['starts'][0]['request_ps'],
            'UART capture begins after START; initialization omitted')
    a = uart_projection(obs['pin_rows'], origin, end)
    b = uart_projection(isolated['pin_rows'], isolated['origin_ps'], isolated['end_ps'])
    require(a == b, 'UART busy/isolated public value, OE, edge timing or duration differs')
    decoded = uart_decode(a)
    return dict(status='passed', duration_ps=end-origin, normalized_transition_rows=len(a),
                actual_program_words=len(meta['uart_program_words']), program_sha256=meta['uart_program_sha256'],
                **decoded)


def device_contract(rows, decoded):
    """Decode byte snapshots and bank clears from actual ACK/data falling edges.

    Snapshot at the preceding ACK fall is an explicit fixture assumption,
    not a claim about a physical MCP23017 input sampling aperture. Register
    writes commit on the final data rise; reads clear on the final data fall.
    No answer is obtained from the peer's event ledger or final state.
    """
    actions = []; pointer = None; reads = []; writes = []
    for frame in decoded:
        require(frame['bytes'][0] in (0x40, 0x41), 'unexpected device address')
        if not frame['bytes'][0] & 1:
            require(len(frame['bytes']) >= 2, 'missing register pointer')
            pointer = frame['bytes'][1]
            for i, value in enumerate(frame['bytes'][2:]):
                address = (pointer + i) % 22
                t = frame['pulses'][(i + 2) * 9 + 7]['rise']
                actions.append((t, 0, 'write', address, value))
                writes.append(dict(t_ps=t, register=address, value=value))
        else:
            require(pointer is not None, 'read without register pointer')
            for i, value in enumerate(frame['bytes'][1:]):
                address = (pointer + i) % 22
                snapshot = frame['pulses'][(i + 1) * 9 - 1]['fall']
                terminal = frame['pulses'][(i + 1) * 9 + 7]['fall']
                actions.append((snapshot, 2, 'read', address, value))
                if address in (16, 17, 18, 19):
                    actions.append((terminal, 3, 'clear', address, 0))
                reads.append(dict(register=address, value=value, snapshot_ps=snapshot,
                                  terminal_fall_ps=terminal, frame_begin_ps=frame['begin'],
                                  frame_end_ps=frame['end']))
    for a, b in zip(rows, rows[1:]):
        if a['gpa0'] != b['gpa0']:
            actions.append((b['t_ps'], 1, 'input', 0, b['gpa0']))
    actions.sort()
    regs = [0] * 22; regs[0] = regs[1] = 255
    external = pending = capture = baseline = 0; cursor = 0
    evidence = []; clears = []; captures = []; pending_by_time = []
    for row in rows:
        while cursor < len(actions) and actions[cursor][0] <= row['t_ps']:
            t, _, kind, address, value = actions[cursor]; cursor += 1
            if kind == 'write':
                require(0 <= address < 22, 'unsupported register write')
                if address in (10, 11):
                    require(not value & 0xa2, 'unsupported configuration mode')
                    regs[10] = regs[11] = value & 0xfe
                elif address in (18, 19):
                    regs[address + 2] = value
                elif address not in (14, 15, 16, 17):
                    regs[address] = value
            elif kind == 'input':
                require(value in (0, 1) and value != external, 'invalid repeated input transition')
                require(regs[4] == 1 and regs[5] == 0 and regs[8] == regs[9] == 0,
                        'input without declared GPA0 change-interrupt configuration')
                require(regs[0] & 1, 'event pin configured as output')
                external = value
                if external != baseline and not pending:
                    pending = 1; capture = external ^ (regs[2] & 1)
                    captures.append(dict(t_ps=t, value=capture))
                evidence.append(dict(kind='input', t_ps=t, value=value))
            elif kind == 'read':
                if address == 14: expected = pending
                elif address == 15: expected = 0
                elif address == 16: expected = capture
                elif address == 17: expected = 0
                elif address == 18: expected = external ^ (regs[2] & 1)
                elif address == 19: expected = 0
                else: expected = regs[address]
                require(value == expected,
                        'wire reply violates independent byte-snapshot contract at register ' + hex(address))
                evidence.append(dict(kind='read', t_ps=t, register=address, value=value))
            elif kind == 'clear':
                before = pending if address in (16, 18) else 0
                if address in (16, 18): pending = 0; baseline = external
                clears.append(dict(register=address, t_ps=t, before=before, after=0))
                evidence.append(dict(kind='clear', t_ps=t, register=address, before=before))
        require(row['irq_n'] == int(not pending), 'wire IRQ violates independently reconstructed read-clear contract')
        pending_by_time.append((row['t_ps'], pending))
    require(cursor == len(actions), 'unconsumed device actions')
    return dict(reads=reads, writes=writes, clears=clears, captures=captures, evidence=evidence,
                final=dict(registers=regs, external=external, pending=[pending, 0],
                           capture=[capture, 0], baseline=baseline), pending_by_time=pending_by_time)


def peer_crosscheck(obs, contract):
    """Redundant peer diagnostics must agree; they never supply the oracle."""
    for key in ('registers', 'external', 'pending', 'capture', 'baseline'):
        require(obs['model_final'][key] == contract['final'][key], 'peer final state disagrees: ' + key)
    # Pin recorder captures after its 2 ps settle interval; peer ledger records
    # the transition before that interval. Match this declared recording offset.
    actual = []
    for item in obs['peer_events']:
        if item['kind'] == 'input': actual.append(('input', item['t_ps'], 0, item['gpa0']))
        elif item['kind'] == 'read_byte': actual.append(('read', item['t_ps'], item['register'], item['value']))
        elif item['kind'] == 'clear': actual.append(('clear', item['t_ps'], item['register'], item['before']))
    expected = [(e['kind'], e['t_ps'], e.get('register', 0), e.get('value', e.get('before')))
                for e in contract['evidence']]
    require(len(actual) == len(expected), 'peer diagnostic event count differs from wire reconstruction')
    for a, b in zip(actual, expected):
        require(a[0] == b[0] and a[2:] == b[2:] and 0 <= b[1] - a[1] <= 2,
                'peer diagnostic ledger differs from independent wire reconstruction')


def audit_observations(obs, variant, spec, console, isolated):
    require(obs['finished'] and obs['failure'] is None, 'incomplete RTL bridge')
    require(obs['condition'] == spec['condition'], 'condition mismatch')
    require(obs['core_period_ps'] == 50000 and obs['bus_half_period_clocks'] == 100 and obs['phase_ns'] == 0,
            'undeclared clock or phase')
    meta = obs['short_pulse']
    require(meta['case_id'] == spec['id'] and meta['delay_clocks'] == (spec.get('delay_clocks') or 0),
            'case timing metadata mismatch')
    require(meta['output_mode'] == spec['output_mode'] and meta['pulse_width_clocks'] == spec['pulse_width_clocks'], 'output recipe metadata mismatch')
    require(meta['position'] == spec['position'] and meta['trigger_engine'] == 1 and
            meta['trigger_mapping'] == [6, 4, 1, 7] and meta['trigger_writable_mask'] == 4,
            'trigger route/position metadata mismatch')
    query_budget = meta['guest_query_count']
    require(type(query_budget) is int and query_budget == 1000 and meta['query_quantum_clocks'] == 100, 'query metadata mismatch')
    hardware = interface(obs); shift = hardware['shift']
    mapping=hardware['mapping']
    require(hardware['name'] == 'flex-v3' and hardware['engine'] == 1, 'wrong hardware profile/engine')
    rows = obs['pin_rows']; validate_rows(rows, obs['end_ps'])
    require(rows[0]['rst_n'] == 0 and rows[0]['gpa0'] == 0, 'missing reset/low-input initial state')
    require(obs['model_initial']['external'] == 0 and obs['model_initial']['baseline'] == 0
            and obs['model_initial']['pending'] == [0, 0] and obs['model_initial']['capture'] == [0, 0],
            'peer did not start from reset event state')
    for r in rows:
        require(r['sda'] == (r['uio_in'] >> mapping[0] & 1) and r['scl'] == (r['uio_in'] >> mapping[1] & 1), 'bus aliases disagree')
        require(r['gpa0'] == (r['uio_in'] >> mapping[2] & 1) and r['irq_n'] == (r['uio_in'] >> mapping[3] & 1), 'event/IRQ aliases disagree')
        require(r['event'] == r['gpa0'] and r['host'] == host_value(r, hardware), 'event/host aliases disagree')
        require(r['output_mask'] == sum(((r['uio_oe']>>pin)&1)<<logical for logical,pin in enumerate(mapping)) and r['output_value'] == sum(((r['uio_out']>>pin)&1)<<logical for logical,pin in enumerate(mapping)), 'output aliases disagree')
        require(not r['uio_oe'] & sum(1<<mapping[p] for p in (0,1,3)), 'ASIC drove bus or IRQ')
        require(r['scl'] == (r['controller_drive'] >> 1 & 1), 'clock altered by target')
        require(r['sda'] == (r['controller_drive'] & 1) & int(not r['peer_sda_low']), 'SDA resolution inconsistent')
        require(r['irq_n'] == int(not r['peer_irq_low']), 'IRQ resolution inconsistent')
        require((r['uio_in'] >> 3 & 1) == ((r['uio_out'] >> 3 & 1) if r['uio_oe'] & 8 else 1),
                'UART resolved pin disagrees with public output/enable')
        if r['uio_oe'] & (1<<mapping[2]): require(r['gpa0'] == (r['uio_out'] >> mapping[2] & 1), 'GPA0 was not actual RTL output')
        if r['armed']:
            require(r['rst_n'] == r['ena'] == 1 and not r['uo_out'] & hardware['error'], 'armed reset, disable, fault or error')
            require(r['uo_out'] & hardware['running'] and not r['uo_out'] & hardware['terminal'], 'armed engine stopped or paused')
            if hardware['name'] != 'legacy-v1':
                require((r['ui_in'] >> 3) & 1 == hardware['engine'], 'armed status selected wrong engine')
        if hardware['name'] != 'legacy-v1':
            allowed=(1<<mapping[2]) | (1<<3)
            require(not r['uio_oe'] & ~allowed, 'ASIC drove outside declared physical output ownership')
    loaded = dual_loader(rows, obs)
    image = loaded['programs'][hardware['engine']]
    last_ack = loaded['last_ack_ps']
    require(image == obs['program_words'] and 1 <= len(image) <= hardware['words'], 'public loaded program mismatch')
    require(hashlib.sha256(b''.join(v.to_bytes(2, 'big') for v in image)).hexdigest() == obs['program_sha256'], 'firmware hash mismatch')
    require(last_ack <= obs['arm_completed_ps'], 'loader command after arming')
    require(len({(r['ui_in'], host_value(r, hardware)) for r in rows if r['t_ps'] >= obs['arm_completed_ps']}) == 1,
            'host interface changed during autonomous operation')
    uart = compare_uart(obs, isolated)
    decoded = frames(rows)
    require(all(p['fall'] - p['rise'] == 5000000 for f in decoded for p in f['pulses']), 'bus high period differs from declaration')
    contract = device_contract(rows, decoded)
    peer_crosscheck(obs, contract)
    rpc = obs['rpc']; requests = rpc[::2]; replies = rpc[1::2]
    require(len(rpc) % 2 == 0 and all(x['direction'] == 'request' for x in requests) and
            all(x['direction'] == 'reply' for x in replies), 'RPC directions not paired')
    req = [x['payload'] for x in requests]; rep = [x['payload'] for x in replies]
    require([x['id'] for x in req] == list(range(1, len(req) + 1)) == [x['id'] for x in rep], 'RPC sequence mismatch')
    require(all(b['t_ps'] >= a['t_ps'] for a, b in zip(rpc, rpc[1:])), 'nonmonotonic RPC time')
    serial_req = [json.loads(x.split('LI_REQUEST ', 1)[1]) for x in console.splitlines() if x.startswith('LI_REQUEST ')]
    serial_rep = [json.loads(x.split('LI_RESPONSE ', 1)[1]) for x in console.splitlines() if x.startswith('LI_RESPONSE ')]
    require(serial_req == req and serial_rep == rep, 'guest and host RPC ledgers disagree')
    require(sum(x['op'] == 'arm' for x in req) == 1 and req[-1]['op'] == 'finish', 'arm/finish ordering invalid')
    arm_index = next(i for i, r in enumerate(req) if r['op'] == 'arm')
    require(req[arm_index]['condition'] == spec['condition'], 'actual arm condition differs')
    queries = [(a, b) for a, b in zip(requests, replies) if a['payload']['op'] == 'irq']
    require(len(queries) == query_budget and all(b['t_ps'] - a['t_ps'] == 5000000 for a, b in queries), 'query horizon differs from declared 5 us quanta')
    begin = re.findall(r'^RW_CLOCK_BEGIN unmask_before=(\d+) first_completion=(\d+)$', console, re.M)
    baseline = re.findall(r'^RW_CLOCK_BASELINE unmask_before=(\d+)$', console, re.M)
    horizon = re.findall(r'^RW_CLOCK_HORIZON queries=(\d+) quantum_clocks=(\d+) unmask_before=(\d+) first_completion=(\d+) unmask_final=(\d+)$', console, re.M)
    require(len(begin) == len(baseline) == len(horizon) == 1, 'missing/duplicate guest clock instrumentation')
    b0, complete = map(int, begin[0]); qn, qc, hb, hc, hf = map(int, horizon[0])
    require(b0 == int(baseline[0]) == hb and complete == hc and complete > b0 and hf >= complete and qn == query_budget and qc == 100,
            'query clock horizon or post-ARM IRQ completion is not evidenced')
    first_query_text = next(x for x in console.splitlines() if x.startswith('LI_REQUEST ') and json.loads(x.split('LI_REQUEST ', 1)[1])['op'] == 'irq')
    require(console.index('RW_CLOCK_BEGIN ') < console.index(first_query_text), 'query before first completed IRQ')
    require(console.index('RW_CLOCK_BASELINE ') < console.index(next(x for x in console.splitlines() if x.startswith('LI_REQUEST ') and json.loads(x.split('LI_REQUEST ', 1)[1])['op'] == 'arm')), 'baseline was not before arm')
    # Match every Linux byte to a decoded wire frame, with complete ACK/STOP.
    xfers = [(a, b) for a, b in zip(req, rep) if a['op'] == 'xfer']
    require(len(xfers) == len(obs['transfers']), 'transfer count mismatch')
    f_index = 0; read_transfers = []; configured = {}
    arm_xfers = sum(r['op'] == 'xfer' for r in req[:arm_index])
    for i, ((request, reply), transfer) in enumerate(zip(xfers, obs['transfers']), 1):
        require(request['msgs'] == transfer['messages'], 'transfer messages mutated')
        require(reply['status'] == len(request['msgs']) and reply['data'] == transfer['sampled_bytes'], 'I2C response mismatch')
        pointer = None
        for j, msg in enumerate(request['msgs']):
            require(f_index < len(decoded), 'missing wire frame')
            f = decoded[f_index]; f_index += 1
            require(transfer['begin_ps'] <= f['begin'] < f['end'] <= transfer['end_ps'], 'frame outside transfer')
            reading = bool(msg['flags'] & 1); payload = reply['data'][j] if reading else msg['data']
            require(f['bytes'] == [(msg['addr'] << 1) | int(reading)] + payload, 'wire bytes differ from Linux transfer')
            require(f['acks'] == ([0] + [0] * (len(payload) - 1) + [1] if reading else [0] * (len(payload) + 1)), 'wrong ACK/NACK')
            require(f['end_kind'] == ('stop' if j == len(request['msgs']) - 1 else 'restart'), 'wrong transfer termination')
            if not reading:
                pointer = payload[0]
                if i <= arm_xfers:
                    for offset, value in enumerate(payload[1:]): configured[pointer + offset] = value
            else:
                require(pointer is not None, 'read lacks pointer in same transaction')
                read_transfers.append(dict(pointer=pointer, data=payload, frame=f, transfer=i,
                                           end_ps=transfer['end_ps']))
    require(f_index == len(decoded), 'unrequested wire frames')
    require(configured.get(4) == 1 and configured.get(5) == 0 and configured.get(8) == 0 and configured.get(9) == 0,
            'Linux did not configure declared interrupt')
    require(configured.get(0) == 127 and configured.get(1) == 127, 'current output-only GPA7/GPB7 not reserved output')
    require('PHYSICAL_PROFILE GPIO7=output-low GPIO15=output-low fd=' in console, 'missing physical pin-profile reservation')
    require(contract['final']['registers'][20:22] == [0, 0], 'output-only pins not held low')
    post_arm_reads = [r for r in read_transfers if r['transfer'] > arm_xfers]
    first_status = next((r for r in post_arm_reads if r['pointer'] == 14), None)
    require(first_status is not None and len(first_status['data']) == 2, 'no two-byte initial INTF read')
    anchor = first_status['frame']['pulses'][8]['fall']
    rises = [b['t_ps'] for a, b in zip(rows, rows[1:]) if not a['gpa0'] and b['gpa0']]
    falls = [b['t_ps'] for a, b in zip(rows, rows[1:]) if a['gpa0'] and not b['gpa0']]
    require(len(rises) == spec['expected_rising_edges'], 'wrong number of actual input rises')
    require(len(falls) == spec['expected_falling_edges'], 'wrong number of actual input falls')
    event = rises[0] if rises else None
    fall = falls[0] if falls else None
    if spec['output_mode'] == 'pulse':
        require(event is not None and fall is not None and fall - event == spec['pulse_width_clocks'] * 50000,
                'actual pulse width differs from frozen recipe')
        require(rows[-1]['gpa0'] == 0, 'finite pulse did not return low')
    elif spec['output_mode'] == 'persistent':
        require(event is not None and not falls and rows[-1]['gpa0'] == 1, 'persistent input did not remain high')
    else:
        require(spec['output_mode'] == 'none' and not rises and not falls and rows[-1]['gpa0'] == 0,
                'no-event control generated a transition')
    require(all(r['uio_oe'] & (1 << mapping[2]) for r in rows if r['armed']),
            'armed event output released; falling edge must be actively driven')
    boundaries = {'first_intfa_snapshot': anchor,
                  'first_intfa_terminal_fall': first_status['frame']['pulses'][16]['fall'],
                  'first_intfb_snapshot': first_status['frame']['pulses'][17]['fall'],
                  'first_intfb_terminal_fall': first_status['frame']['pulses'][25]['fall'],
                  'first_intf_transfer_end': first_status['end_ps']}
    for ptr, bank_a, bank_b in ((16, 'intcapa', 'intcapb'), (18, 'gpioa', 'gpiob')):
        first = next((r for r in post_arm_reads if r['pointer'] == ptr and r['frame']['begin'] < queries[0][0]['t_ps']), None)
        if first:
            for offset, label in enumerate((bank_a, bank_b)):
                boundaries['first_' + label + '_snapshot'] = first['frame']['pulses'][(offset + 1) * 9 - 1]['fall']
                boundaries['first_' + label + '_clear'] = first['frame']['pulses'][(offset + 1) * 9 + 7]['fall']
            boundaries['first_' + ('intcap' if ptr == 16 else 'gpio') + '_transfer_end'] = first['end_ps']
    if spec['condition'] == 'before': require(event < anchor, 'early event was not before initial INTFA snapshot')
    if event is not None and spec['condition'] == 'late':
        p = spec['all_driver_placement_constraints']; delta = event - anchor
        require(p['minimum_delta_ps'] <= delta <= p['maximum_delta_ps'], 'actual P2 delay outside frozen interval')
        if variant == 'old':
            p = spec['old_placement_constraints']
            if p.get('strictly_after'): require(p['strictly_after'] in boundaries and event > boundaries[p['strictly_after']], 'actual event not after declared old-driver boundary')
            if p.get('strictly_before'): require(p['strictly_before'] in boundaries and event < boundaries[p['strictly_before']], 'actual event not before declared old-driver boundary')
    summary = obs['guest_summary']
    serial = [json.loads(line.split('LI_SUMMARY ', 1)[1]) for line in console.splitlines() if line.startswith('LI_SUMMARY ')]
    require(serial == [summary] == [req[-1]['summary']], 'userspace/finish summary mismatch')
    require('LI_COMPLETE' in console and 'reboot: Power down' in console and 'LI_ERROR' not in console, 'guest did not finish cleanly')
    require(summary['probe_ok'] == 1 and summary['protocol_errors'] == 0 and summary['shared_services'] == 1 and summary['parent_irqs'] >= 1, 'probe/shared IRQ/transport failed')
    events = re.findall(r'^LI_EVENT id=(\d+) timestamp=(\d+)$', console, re.M)
    require(len(events) == summary['notifications'], 'notification count differs from actual userspace events')
    event_mask = 0
    for edge, _ in events: require(int(edge) == 1, 'not requested rising edge'); event_mask |= 1 << int(edge)
    require(event_mask == summary['event_ids'], 'userspace edge mask differs')
    blocked = not bool(summary['post_read_done'])
    if blocked:
        require('LI_POST_READ_BLOCKED' in console and 'mcp23s08_get+0x28/0x80' in console and 'State:\tD (disk sleep)' in console,
                'bounded block lacks actual driver mutex stack')
        require(len(xfers) == summary['fixture_xfers'], 'blocked post-read reached transport')
    else: require('LI_POST_READ result=0' in console and len(xfers) > summary['fixture_xfers'], 'post-read lacks successful actual GPIO transfer')
    # The last query occurs before summary and before post-read side effects.
    require(rep[[r['op'] for r in req].index('finish')]['status'] == 0, 'finish rejected')
    primary_end = obs['transfers'][summary['fixture_xfers'] - 1]['end_ps']
    observation_time = max(primary_end, queries[-1][1]['t_ps'])
    times = [r['t_ps'] for r in rows]
    state_row = rows[bisect.bisect_right(times, observation_time) - 1]
    require(summary['irq_level'] == int(not state_row['irq_n']), 'summary pending IRQ differs from observed wire before post-read')
    for a, b in zip(requests, replies):
        r = rows[bisect.bisect_right(times, b['t_ps']) - 1]
        require(b['payload']['irq'] == int(not r['irq_n']), 'RPC IRQ differs from physical wire')
    observed = dict(notifications=summary['notifications'], post_read_done=bool(summary['post_read_done']),
                    pending=summary['irq_level'], mutex_blocked=blocked,
                    event_ids=summary['event_ids'],
                    capture_sequence=[e['value'] for e in contract['captures']],
                    final_capture=contract['final']['capture'][0],
                    final_gpio=contract['final']['external'])
    discrepancies = [dict(field=k, predicted=v, observed=observed[k]) for k, v in spec['expected'][variant].items() if observed[k] != v]
    if first_status['data'][0] != spec['expected_first_intfa']:
        discrepancies.append(dict(field='first_intfa', predicted=spec['expected_first_intfa'], observed=first_status['data'][0]))
    return dict(hardware_profile=hardware['name'], engine=hardware['engine'], variant=variant, case_id=spec['id'], condition=spec['condition'], delay_us=spec.get('delay_us'),
                qualification='passed', observed=observed, predicted=spec['expected'][variant], discrepancies=discrepancies,
                event_time_ps=event, falling_time_ps=fall,
                actual_pulse_width_ps=None if fall is None else fall-event,
                anchor_time_ps=anchor, actual_delta_ps=None if event is None else event-anchor,
                first_intf_bytes=first_status['data'], boundaries_ps=boundaries,
                boundaries_relative_ps={k:v-anchor for k,v in boundaries.items()},
                parent_irqs=summary['parent_irqs'], actual_loaded_words=len(image), program_sha256=obs['program_sha256'],
                query_count=len(queries), query_time_ps=sum(b['t_ps']-a['t_ps'] for a,b in queries),
                observed_frames=len(decoded), public_pin_rows=len(rows),
                handler_reads=[{'pointer':r['pointer'], 'data':r['data']} for r in post_arm_reads if r['transfer']<=summary['fixture_xfers']],
                clear_events=contract['clears'], captures=contract['captures'], uart=uart)


def validate_inventory(plan, suite):
    expected = {(v, c['id']) for v in VARIANTS for c in plan['cases']}
    observed = [(x['variant'], x['case_id']) for x in suite['cases']]
    require(len(expected) == plan['declared_boot_count'] == 20 and len(plan['cases']) == 10, 'frozen matrix is not 20 cases')
    require(len(observed) == len(expected) and set(observed) == expected, '20-case inventory missing, duplicated or unexpected')
    require(suite['status'] == 'executed' and suite['sources_unchanged'] and suite['binaries_unchanged'],
            'incomplete or mutated source/binary suite')
    require(suite['expected_case_count'] == 20 and suite['errors'] == [], 'suite contains execution errors')
    require({(c['delay_clocks'], c['output_mode'], c['pulse_width_clocks']) for c in plan['cases']} ==
            {(delay, mode, width) for delay in (200, 26000)
             for mode, width in (('pulse', 1000), ('pulse', 24000), ('pulse', 40000),
                                 ('persistent', None), ('none', None))}, 'declared recipe matrix changed')
    require(plan['measurement_fixture']['idle_query_count'] == 1000 and
            plan['measurement_fixture']['idle_query_core_cycles'] == 100, 'declared clock horizon changed')


def audit(directory):
    directory = Path(directory); plan = read(directory/'plan.json'); freeze = read(directory/'plan-freeze.json')
    require(freeze.get('execution_authorized') is True and freeze['plan_sha256'] == sha(directory/'plan.json'), 'plan differs from pre-execution freeze')
    manifest = read(directory/'source-manifest.json')
    require(freeze.get('source_manifest') == manifest or freeze.get('source_manifest_sha256') in (sha(directory/'source-manifest.json'), canonical_sha(manifest)), 'sources not bound to pre-execution freeze')
    require(re.fullmatch(r'sha256:[0-9a-f]{64}', freeze.get('runtime_image', '')) is not None, 'runtime lacks immutable image identity')
    for name, digest in manifest.items():
        require(not Path(name).is_absolute() and '..' not in Path(name).parts, 'unsafe source path')
        require(sha(directory/'sources'/name) == digest, 'source snapshot drift: '+name)
    require('experiments/short_pulse_linux/audit.py' in manifest, 'auditor absent from frozen sources')
    require(sha(Path(__file__)) == manifest['experiments/short_pulse_linux/audit.py'], 'executed auditor differs from frozen auditor')
    for helper in ('experiments/linux_integration/audit.py', 'experiments/linux_integration/provenance.py'):
        require(sha(ROOT/helper) == manifest[helper], 'executed audit helper differs from frozen helper')
    required_sources = ('experiments/short_pulse_linux/'+name for name in
                        ('audit.py', 'test_audit.py', 'program.py', 'bench.py', 'run.py',
                         'guest.c', 'plan.json', 'prediction-notes.md'))
    require(all(name in manifest for name in required_sources), 'new experiment source omitted from freeze')
    require(manifest['experiments/short_pulse_linux/plan.json'] == sha(directory/'plan.json'),
            'executed plan differs from frozen source plan')
    programs = read(directory/'programs.json')
    require(freeze['programs_sha256'] == sha(directory/'programs.json'), 'firmware catalog differs from pre-execution freeze')
    require(set(programs['cases']) == {case['id'] for case in plan['cases']}, 'firmware catalog does not cover exact recipe matrix')
    for record in [programs['uart'], *programs['cases'].values()]:
        require(isinstance(record['words'], list) and 1 <= len(record['words']) <= 128 and
                all(type(word) is int and 0 <= word <= 65535 for word in record['words']), 'invalid frozen instruction image')
        require(image_sha(record['words']) == record['sha256'], 'frozen instruction image hash mismatch')
    require(len(programs['uart']['words']) == 101, 'UART program capacity changed')
    inputs = read(directory/'input-binaries.json')
    if 'input_binaries' in freeze:
        require({k:v for k,v in inputs.items() if k!='artifact_directory'} == {k:v for k,v in freeze['input_binaries'].items() if k!='artifact_directory'}, 'binary inputs differ from frozen identities')
    else:
        require(freeze.get('input_binaries_sha256') in (sha(directory/'input-binaries.json'), canonical_sha(inputs)), 'binary identities absent from pre-execution freeze')
    suite = read(directory/'execution-summary.json'); validate_inventory(plan, suite)
    specs = {c['id']:c for c in plan['cases']}; results = []; failures = []
    for execution in suite['cases']:
        name = execution['variant']+'-'+execution['case_id']; case = directory/name
        try:
            require(read(case/'execution.json') == execution, 'suite/case receipt mismatch')
            require(execution['simulator_passed'] and execution['qemu_exit'] == execution['simulator_exit'] == 0 and not execution['infrastructure_error'], 'execution failed')
            for key in ('kernel_sha256','fixture_sha256','guest_sha256'):
                require(execution[key] == inputs[key], 'case binary differs from frozen input: '+key)
            require(sha(case/'initramfs.cpio.gz') == execution['initramfs_sha256'], 'initramfs identity mismatch')
            archive = cpio_files(gzip.decompress((case/'initramfs.cpio.gz').read_bytes()))
            expected_files = {'kernel_fixture.ko':inputs['fixture_sha256'], 'guest':inputs['guest_sha256'],
                              'regmap-i2c.ko':inputs['regmap_sha256'], **inputs['driver_modules'][execution['variant']]}
            for fname, digest in expected_files.items():
                require(sha(case/'rootfs'/fname) == digest and hashlib.sha256(archive[fname]).hexdigest() == digest, 'rootfs/archive binary mismatch: '+fname)
            require(('/guest '+specs[execution['case_id']]['condition']).encode() in archive['init'], 'wrong guest condition in initramfs')
            obs = read(case/'wire/observations.json')
            frozen_program = programs['cases'][execution['case_id']]
            require(obs['program_words'] == frozen_program['words'] and obs['program_sha256'] == frozen_program['sha256'],
                    'observed trigger firmware differs from pre-execution catalog')
            require(obs['short_pulse']['uart_program_words'] == programs['uart']['words'] and
                    obs['short_pulse']['uart_program_sha256'] == programs['uart']['sha256'],
                    'observed UART firmware differs from pre-execution catalog')
            require(interface(obs) == interface(execution) == interface(suite) == interface(freeze), 'hardware profile or engine receipt mismatch')
            rtl = ('src/flex_top.v','src/flex_loader.v','src/flex_core.v') if interface(obs)['name']=='flex-v3' else ('experiments/flexibility/rtl/flex_top.v','experiments/flexibility/rtl/flex_loader.v','experiments/flexibility/rtl/flex_core.v') if interface(obs)['name']=='flex-v2' else ('src/project.v','src/programmable_output.v')
            require(all(p in manifest for p in rtl), 'selected RTL absent from frozen sources')
            isolated = read(case/'wire/uart-isolated.json')
            result = audit_observations(obs, execution['variant'], specs[execution['case_id']], (case/'console.log').read_text(), isolated)
            result['evidence_sha256'] = {p:sha(case/p) for p in ('console.log','wire/observations.json','wire/uart-isolated.json','execution.json','commands.json','initramfs.cpio.gz')}
            results.append(result)
        except Exception as error:
            failures.append(dict(case=name, error=str(error)))
    discrepancies = [dict(case=r['variant']+'-'+r['case_id'], **d) for r in results for d in r['discrepancies']]
    return dict(schema='mcp23017-short-pulse-linux-audit-v1', status='qualified' if not failures else 'qualification_failed',
                hardware_profile=interface(suite)['name'], engine=interface(suite)['engine'],
                cases=results, qualification_failures=failures, prediction_discrepancies=discrepancies,
                prediction_comparison='all_matched' if not failures and not discrepancies else 'discrepancies' if discrepancies else 'incomplete',
                plan_sha256=sha(directory/'plan.json'), source_manifest_sha256=sha(directory/'source-manifest.json'),
                programs_sha256=sha(directory/'programs.json'),
                qualified_cases=len(results), uart_comparisons=len(results),
                complete_uart_frames=sum(result['uart']['complete_frames'] for result in results),
                runtime_image=freeze['runtime_image'], source_release_commit=plan['source_release_commit'],
                limits=plan['not_established'])


if __name__ == '__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('directory', type=Path); parser.add_argument('--output', type=Path, required=True)
    args=parser.parse_args(); require(not args.output.exists(), 'refusing existing audit report')
    try:
        report=audit(args.directory)
    except Exception as error:
        report=dict(schema='mcp23017-short-pulse-linux-audit-v1', status='qualification_failed', error=str(error))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k in ('status','error','qualification_failures','prediction_discrepancies','prediction_comparison')}))
    if report['status'] != 'qualified': sys.exit(1)
