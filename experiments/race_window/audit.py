# SPDX-License-Identifier: Apache-2.0
"""Independent public-wire observer for the frozen interrupt-race sweep.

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

from experiments.linux_integration.audit import frames, loader, require, interface, host_value
from experiments.linux_integration.provenance import cpio_files

VARIANTS = ('old', 'race_fix', 'complete_fix')
ROOT = Path(__file__).resolve().parents[2]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def canonical_sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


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
    evidence = []; clears = []; pending_by_time = []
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
                require(value == 1 and external == 0, 'input is not one persistent rise')
                require(regs[4] == 1 and regs[5] == 0 and regs[8] == regs[9] == 0,
                        'input without declared GPA0 change-interrupt configuration')
                require(regs[0] & 1, 'event pin configured as output')
                external = 1; pending = 1; capture = external ^ (regs[2] & 1)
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
    return dict(reads=reads, writes=writes, clears=clears, evidence=evidence,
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


def audit_observations(obs, variant, spec, console):
    require(obs['finished'] and obs['failure'] is None, 'incomplete RTL bridge')
    require(obs['condition'] == spec['condition'], 'condition mismatch')
    require(obs['core_period_ps'] == 50000 and obs['bus_half_period_clocks'] == 100 and obs['phase_ns'] == 0,
            'undeclared clock or phase')
    meta = obs['race_window']
    require(meta['case_id'] == spec['id'] and meta['delay_clocks'] == (spec.get('delay_clocks') or 0),
            'case timing metadata mismatch')
    require(meta['nominal_delay_ps'] == (spec.get('delay_us') or 0) * 1000000, 'nominal delay mismatch')
    require(meta['query_budget'] == 300 and meta['query_quantum_clocks'] == 100, 'query metadata mismatch')
    hardware = interface(obs); shift = hardware['shift']
    mapping=hardware['mapping']
    rows = obs['pin_rows']; require(len(rows) > 100, 'missing pin evidence')
    require(all(b['t_ps'] > a['t_ps'] for a, b in zip(rows, rows[1:])), 'nonmonotonic pin timestamps')
    for r in rows:
        require(r['sda'] == (r['uio_in'] >> mapping[0] & 1) and r['scl'] == (r['uio_in'] >> mapping[1] & 1), 'bus aliases disagree')
        require(r['gpa0'] == (r['uio_in'] >> mapping[2] & 1) and r['irq_n'] == (r['uio_in'] >> mapping[3] & 1), 'event/IRQ aliases disagree')
        require(r['event'] == r['gpa0'] and r['host'] == host_value(r, hardware), 'event/host aliases disagree')
        require(r['output_mask'] == sum(((r['uio_oe']>>pin)&1)<<logical for logical,pin in enumerate(mapping)) and r['output_value'] == sum(((r['uio_out']>>pin)&1)<<logical for logical,pin in enumerate(mapping)), 'output aliases disagree')
        require(not r['uio_oe'] & sum(1<<mapping[p] for p in (0,1,3)), 'ASIC drove bus or IRQ')
        require(r['scl'] == (r['controller_drive'] >> 1 & 1), 'clock altered by target')
        require(r['sda'] == (r['controller_drive'] & 1) & int(not r['peer_sda_low']), 'SDA resolution inconsistent')
        require(r['irq_n'] == int(not r['peer_irq_low']), 'IRQ resolution inconsistent')
        if r['uio_oe'] & (1<<mapping[2]): require(r['gpa0'] == (r['uio_out'] >> mapping[2] & 1), 'GPA0 was not actual RTL output')
        if r['armed']:
            require(r['rst_n'] == r['ena'] == 1 and not r['uo_out'] & hardware['error'], 'armed reset, disable, fault or error')
            require(r['uo_out'] & hardware['running'] and not r['uo_out'] & hardware['terminal'], 'armed engine stopped or paused')
            if hardware['name'] != 'legacy-v1':
                require((r['ui_in'] >> 3) & 1 == hardware['engine'], 'armed status selected wrong engine')
        if hardware['name'] != 'legacy-v1':
            allowed=sum(1<<physical for logical,physical in enumerate(mapping) if hardware['writable_mask']&(1<<logical)) if hardware['name']=='flex-v3' else 15<<shift
            require(not r['uio_oe'] & ~allowed, 'ASIC drove outside declared physical output ownership')
    image, last_ack = loader(rows, hardware['name'], hardware['engine'])
    require(image == obs['program_words'] and 1 <= len(image) <= hardware['words'], 'public loaded program mismatch')
    require(hashlib.sha256(b''.join(v.to_bytes(2, 'big') for v in image)).hexdigest() == obs['program_sha256'], 'firmware hash mismatch')
    require(last_ack <= obs['arm_completed_ps'], 'loader command after arming')
    require(len({(r['ui_in'], host_value(r, hardware)) for r in rows if r['t_ps'] >= obs['arm_completed_ps']}) == 1,
            'host interface changed during autonomous operation')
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
    require(len(queries) == 300 and all(b['t_ps'] - a['t_ps'] == 5000000 for a, b in queries), 'query horizon not exactly 300 x 5 us')
    begin = re.findall(r'^RW_CLOCK_BEGIN unmask_before=(\d+) first_completion=(\d+)$', console, re.M)
    baseline = re.findall(r'^RW_CLOCK_BASELINE unmask_before=(\d+)$', console, re.M)
    horizon = re.findall(r'^RW_CLOCK_HORIZON queries=(\d+) quantum_clocks=(\d+) unmask_before=(\d+) first_completion=(\d+) unmask_final=(\d+)$', console, re.M)
    require(len(begin) == len(baseline) == len(horizon) == 1, 'missing/duplicate guest clock instrumentation')
    b0, complete = map(int, begin[0]); qn, qc, hb, hc, hf = map(int, horizon[0])
    require(b0 == int(baseline[0]) == hb and complete == hc and complete > b0 and hf >= complete and qn == 300 and qc == 100,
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
    require(len(rises) == spec['expected_rising_edges'], 'wrong number of actual input rises')
    event = rises[0] if rises else None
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
    if spec['condition'] == 'late':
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
                    pending=summary['irq_level'], mutex_blocked=blocked)
    discrepancies = [dict(field=k, predicted=v, observed=observed[k]) for k, v in spec['expected'][variant].items() if observed[k] != v]
    if first_status['data'][0] != spec['expected_first_intfa']:
        discrepancies.append(dict(field='first_intfa', predicted=spec['expected_first_intfa'], observed=first_status['data'][0]))
    return dict(hardware_profile=hardware['name'], engine=hardware['engine'], variant=variant, case_id=spec['id'], condition=spec['condition'], delay_us=spec.get('delay_us'),
                qualification='passed', observed=observed, predicted=spec['expected'][variant], discrepancies=discrepancies,
                event_time_ps=event, anchor_time_ps=anchor, actual_delta_ps=None if event is None else event-anchor,
                first_intf_bytes=first_status['data'], boundaries_ps=boundaries,
                boundaries_relative_ps={k:v-anchor for k,v in boundaries.items()},
                parent_irqs=summary['parent_irqs'], actual_loaded_words=len(image), program_sha256=obs['program_sha256'],
                query_count=len(queries), query_time_ps=sum(b['t_ps']-a['t_ps'] for a,b in queries),
                observed_frames=len(decoded), public_pin_rows=len(rows),
                handler_reads=[{'pointer':r['pointer'], 'data':r['data']} for r in post_arm_reads if r['transfer']<=summary['fixture_xfers']],
                clear_events=contract['clears'])


def validate_inventory(plan, suite):
    expected = {(v, c['id']) for v in VARIANTS for c in plan['cases']}
    observed = [(x['variant'], x['case_id']) for x in suite['cases']]
    require(len(expected) == plan['declared_boot_count'] == 30 and len(plan['cases']) == 10, 'frozen matrix is not 30 cases')
    require(len(observed) == len(expected) and set(observed) == expected, '30-case inventory missing, duplicated or unexpected')
    require(suite['status'] == 'executed' and suite['sources_unchanged'], 'incomplete or mutated suite')


def audit(directory):
    directory = Path(directory); plan = read(directory/'plan.json'); freeze = read(directory/'plan-freeze.json')
    require(freeze.get('execution_authorized') is True and freeze['plan_sha256'] == sha(directory/'plan.json'), 'plan differs from pre-execution freeze')
    manifest = read(directory/'source-manifest.json')
    require(freeze.get('source_manifest') == manifest or freeze.get('source_manifest_sha256') in (sha(directory/'source-manifest.json'), canonical_sha(manifest)), 'sources not bound to pre-execution freeze')
    require(re.fullmatch(r'sha256:[0-9a-f]{64}', freeze.get('runtime_image', '')) is not None, 'runtime lacks immutable image identity')
    for name, digest in manifest.items():
        require(not Path(name).is_absolute() and '..' not in Path(name).parts, 'unsafe source path')
        require(sha(directory/'sources'/name) == digest, 'source snapshot drift: '+name)
    require('experiments/race_window/audit.py' in manifest, 'auditor absent from frozen sources')
    require(sha(Path(__file__)) == manifest['experiments/race_window/audit.py'], 'executed auditor differs from frozen auditor')
    for helper in ('experiments/linux_integration/audit.py', 'experiments/linux_integration/provenance.py'):
        require(sha(ROOT/helper) == manifest[helper], 'executed audit helper differs from frozen helper')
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
            require(interface(obs) == interface(execution) == interface(suite) == interface(freeze), 'hardware profile or engine receipt mismatch')
            rtl = ('src/flex_top.v','src/flex_loader.v','src/flex_core.v') if interface(obs)['name']=='flex-v3' else ('experiments/flexibility/rtl/flex_top.v','experiments/flexibility/rtl/flex_loader.v','experiments/flexibility/rtl/flex_core.v') if interface(obs)['name']=='flex-v2' else ('src/project.v','src/programmable_output.v')
            require(all(p in manifest for p in rtl), 'selected RTL absent from frozen sources')
            result = audit_observations(obs, execution['variant'], specs[execution['case_id']], (case/'console.log').read_text())
            result['evidence_sha256'] = {p:sha(case/p) for p in ('console.log','wire/observations.json','execution.json','commands.json','initramfs.cpio.gz')}
            results.append(result)
        except Exception as error:
            failures.append(dict(case=name, error=str(error)))
    discrepancies = [dict(case=r['variant']+'-'+r['case_id'], **d) for r in results for d in r['discrepancies']]
    return dict(schema='mcp23017-race-window-audit-v1', status='qualified' if not failures else 'qualification_failed',
                hardware_profile=interface(suite)['name'], engine=interface(suite)['engine'],
                cases=results, qualification_failures=failures, prediction_discrepancies=discrepancies,
                prediction_comparison='all_matched' if not failures and not discrepancies else 'discrepancies' if discrepancies else 'incomplete',
                plan_sha256=sha(directory/'plan.json'), source_manifest_sha256=sha(directory/'source-manifest.json'),
                runtime_image=freeze['runtime_image'], source_release_commit=plan['source_release_commit'],
                limits=plan['not_established'])


if __name__ == '__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('directory', type=Path); parser.add_argument('--output', type=Path, required=True)
    args=parser.parse_args(); require(not args.output.exists(), 'refusing existing audit report')
    try:
        report=audit(args.directory)
    except Exception as error:
        report=dict(schema='mcp23017-race-window-audit-v1', status='qualification_failed', error=str(error))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k in ('status','error','qualification_failures','prediction_discrepancies','prediction_comparison')}))
    if report['status'] != 'qualified': sys.exit(1)
