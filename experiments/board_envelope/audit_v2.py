#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Revision 2 independent audit; imports no generator/compiler.

Changes from the frozen observer: concurrent command receipts are keyed by
identity, and malformed rejection-control evidence cannot satisfy the plan.

The electrical verdict means only compliance with the declared delay envelope.
Thresholds/propagation are assumptions, and GPIO/IRQ deadlines are projections.
"""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.robust_trigger.audit import decode
from experiments.repair_routed.audit import physical_binding

FIELDS = ('t_ps drive sda_asic scl_asic sda_mcp scl_mcp event gpio_recognized '
          'ui_in uio_in uo_out uio_out uio_oe rst_n ena host').split()
HISTORIES = ['target', 'wrong_address', 'wrong_pointer', 'pointer_nack',
             'short_read', 'short_then_target', 'other_then_target']
PHASES = [0, 25000, 37500]
PROFILES = ['short', 'nominal', 'loaded', 'sda_loaded', 'scl_loaded', 'over_capacitance']
PRESENT = {'target', 'short_then_target', 'other_then_target'}
PROGRAM_SHA256 = '2871ad9dde2a1f9d5f7771623e27d781a74b24905dd3aa0786b17ae79aeb0dd6'
PINNED = {
    'src/project.v': 'd761b29cf37bff2ba279a21dd6c356adc9a19d249278ea2dc0afb794e704904c',
    'src/programmable_output.v': 'c8301dd599873c0a52191b9777cffdf721e52d1c5760f30e5cb931a39f891f7a',
    'experiments/robust_trigger/audit.py': '76af838959280c82987e9ab11c2e5608d315600a65f241bc0c7e15ddfd103cba',
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def regular(directory, name):
    relative = Path(name)
    require(not relative.is_absolute() and '..' not in relative.parts, 'unsafe evidence path')
    path = directory / relative
    require(path.is_file() and not path.is_symlink() and
            path.resolve().is_relative_to(directory.resolve()), 'missing/escaping evidence: ' + str(name))
    return path


def expected_frames(history):
    def transfer(address=32, pointer=14, short=False):
        return [dict(bytes=[address*2, pointer], acks=[0, 0], terminated_by='restart'),
                dict(bytes=[address*2+1, 0] if short else [address*2+1, 0, 0],
                     acks=[0, 1] if short else [0, 0, 1], terminated_by='stop')]
    if history == 'target': return transfer()
    if history == 'wrong_address': return transfer(address=34)
    if history == 'wrong_pointer': return transfer(pointer=15)
    if history == 'pointer_nack': return [dict(bytes=[64, 14], acks=[0, 1], terminated_by='stop')]
    if history == 'short_read': return transfer(short=True)
    if history == 'short_then_target': return transfer(short=True) + transfer()
    if history == 'other_then_target': return transfer(address=34) + transfer()
    raise ValueError('unexpected history')


def signature(frame):
    return {name: frame[name] for name in ('bytes', 'acks', 'terminated_by')}


def transitions(rows, name):
    return [(b['t_ps'], b[name]) for a, b in zip(rows, rows[1:]) if a[name] != b[name]]


def line_delay(profile, pin, view, level):
    if not level:
        return profile['fall_ps'] + (profile['asic_input_ps'] if view == 'asic' else 0)
    fraction = profile['asic_threshold'] if view == 'asic' else .8
    rc = profile['resistance_ohm'] * profile[pin + '_pf']
    return math.ceil(math.log(1 / (1 - fraction)) * rc) + (
        profile['asic_input_ps'] if view == 'asic' else 0)


def electrical_profile(profile):
    """Calculate RC independently; 1 ohm*pF is 1 ps."""
    values = {}
    for pin in ('sda', 'scl'):
        rc = profile['resistance_ohm'] * profile[pin + '_pf']
        rise = rc * math.log(7 / 3)
        values[pin] = dict(rc_ps=rc, rise_30_70_ps=rise,
                           time_to_80_ps=rc*math.log(5),
                           rise_within_limit=rise <= 1_000_000,
                           capacitance_within_limit=profile[pin + '_pf'] <= 400)
    return dict(lines=values, selected_resistance_ohm=profile['resistance_ohm'],
                resistance_delta_fraction=profile['resistance_ohm']/4700 - 1,
                ideal_zero_volt_sink_current_ma=3300/profile['resistance_ohm'],
                assumed_fall_delay_ps=profile['fall_ps'],
                assumed_fall_delay_within_300ns=profile['fall_ps'] <= 300_000,
                rc_gate_passed=all(v['rise_within_limit'] and v['capacitance_within_limit']
                                   for v in values.values()) and profile['fall_ps'] <= 300_000)


def timing(rows, view):
    """Conservative digital-recognition intervals, not analog threshold metrology."""
    metrics = {name: [] for name in ('high', 'low', 'data_setup', 'start_setup',
                                     'start_hold', 'stop_setup', 'bus_free')}
    last_rise = last_data = 0
    last_fall = last_start = last_stop = None
    active = False
    for a, b in zip(rows, rows[1:]):
        t, sd0, sd1 = b['t_ps'], a['sda_' + view], b['sda_' + view]
        sc0, sc1 = a['scl_' + view], b['scl_' + view]
        if sc0 and sc1 and sd0 != sd1:
            if not sd1:
                metrics['start_setup'].append(t-last_rise)
                if last_stop is not None and not active:
                    metrics['bus_free'].append(t-last_stop)
                last_start, active = t, True
            else:
                metrics['stop_setup'].append(t-last_rise)
                last_stop, active = t, False
        if not sc0 and sc1:
            require(last_fall is not None, 'missing preceding SCL fall')
            metrics['low'].append(t-last_fall)
            metrics['data_setup'].append(t-last_data)
            last_rise = t
        elif sc0 and not sc1:
            metrics['high'].append(t-last_rise)
            last_fall = t
            if last_start is not None:
                metrics['start_hold'].append(t-last_start)
                last_start = None
        if sd0 != sd1:
            last_data = t
    require(not active and last_stop is not None, 'missing final STOP')
    metrics['bus_free'].append(rows[-1]['t_ps']-last_stop)
    limits = dict(high=4_000_000, low=4_700_000, data_setup=250_000,
                  start_setup=4_700_000, start_hold=4_000_000,
                  stop_setup=4_000_000, bus_free=4_700_000)
    result = {key: dict(min_ps=min(values) if values else None,
                        samples=len(values), required_min_ps=limits[key],
                        passed=bool(values) and min(values) >= limits[key])
              for key, values in metrics.items()}
    return dict(passed=all(v['passed'] for v in result.values()), intervals=result)


def _integrity(rows, spec, profile, plan):
    require(len(rows) > 2 and rows[0]['t_ps'] == 0, 'missing initial record')
    require(all(a['t_ps'] < b['t_ps'] for a, b in zip(rows, rows[1:])), 'unordered timestamps')
    require(rows[-1]['t_ps'] == spec['duration_ps'] + 2, 'missing final observation record')
    host = rows[0]['host'], rows[0]['ui_in']
    for row in rows:
        require(all(type(row[n]) is int and row[n] in (0, 1) for n in
                    ('sda_asic', 'scl_asic', 'sda_mcp', 'scl_mcp', 'event',
                     'gpio_recognized', 'rst_n', 'ena')), 'nonbinary public line')
        require(all(type(row[n]) is int and 0 <= row[n] <= 255 for n in
                    ('ui_in', 'uio_in', 'uo_out', 'uio_out', 'uio_oe')), 'invalid public port')
        require(row['rst_n'] == row['ena'] == 1, 'reset/enable changed after arming')
        require((row['host'], row['ui_in']) == host and 0 <= row['host'] < 8,
                'host changed after arming')
        require(row['drive'] in (8, 9, 10, 11), 'external drive encoding changed')
        require(row['uio_oe'] == 0x48, 'SDA/SCL/IRQ not passive or P2 ownership missing')
        require(row['event'] == (row['uio_out'] >> 6 & 1), 'event/public output mismatch')
        resolved = (0x80 | row['event'] << 6 | row['scl_asic'] << 5 |
                    row['sda_asic'] << 4 | row['host'])
        require(row['uio_in'] == resolved, 'input binding changed')
        require(row['uo_out'] & 0xf0 == 0x10, 'fault/pause/halt/loader error')
    require(rows[0]['drive'] == 11 and rows[0]['event'] == rows[0]['gpio_recognized'] == 0,
            'wrong initial driver/event state')
    require(all(rows[0][pin+'_'+view] == rows[-1][pin+'_'+view] == 1
                for pin in ('sda', 'scl') for view in ('asic', 'mcp')), 'bus not initially/finally idle')
    require(transitions(rows, 'drive') == [(t+1, value | 8) for t, value in spec['events'][1:]],
            'recorded driver intentions differ from saved stimulus')
    # Both observed receiver views must actually contain their declared delays.
    for pin, bit in (('sda', 0), ('scl', 1)):
        drive = [(b['t_ps'], b['drive'] >> bit & 1) for a, b in zip(rows, rows[1:])
                 if (a['drive'] ^ b['drive']) & (1 << bit)]
        for view in ('asic', 'mcp'):
            expected = [(t+line_delay(profile, pin, view, level), level) for t, level in drive]
            require(transitions(rows, pin+'_'+view) == expected,
                    'receiver transition/delay mismatch: '+pin+'_'+view)
    projected_delay = profile['output_ps'] + plan['mcp_gpio_delay_ps']
    require(transitions(rows, 'gpio_recognized') ==
            [(t+projected_delay, level) for t, level in transitions(rows, 'event')],
            'projected GPIO propagation mismatch')


class EvidenceError(ValueError):
    """Structural corruption, distinct from an unfavorable functional result."""


def audit_case(rows, spec, profile, plan):
    try:
        _integrity(rows, spec, profile, plan)
    except (ValueError, IndexError, KeyError) as error:
        raise EvidenceError(str(error)) from error
    frames, signatures, timings = {}, {}, {}
    for view in ('asic', 'mcp'):
        adapted = [dict(t_ps=r['t_ps'], sda=r['sda_'+view], scl=r['scl_'+view]) for r in rows]
        frames[view] = decode(adapted)
        signatures[view] = [signature(f) for f in frames[view]]
        require(signatures[view] == expected_frames(spec['history']), 'wrong decoded traffic: '+view)
        timings[view] = timing(rows, view)
    events = transitions(rows, 'event')
    present = spec['history'] in PRESENT
    require(len(events) == int(present) and (not events or events[0][1] == 1), 'wrong stimulus event count')
    require(rows[-1]['event'] == int(present), 'incorrect final event state')
    event_result = None
    if present:
        pulse = frames['mcp'][-1]['pulses']
        # Address+ACK (9), INTF A+ACK (9), then INTF B's third data fall.
        lower, upper = pulse[20]['fall_ps'], pulse[21]['rise_ps']
        gpio_time = transitions(rows, 'gpio_recognized')[0][0]
        require(lower < gpio_time < upper, 'target-register arrival outside selected data window')
        irq_deadline = events[0][0] + profile['output_ps'] + plan['mcp_irq_delay_ps']
        end_flag_byte = pulse[25]['fall_ps']
        require(irq_deadline < end_flag_byte, 'projected IRQ bound reaches beyond flag byte')
        event_result = dict(core_output_ps=events[0][0], projected_gpio_register_ps=gpio_time,
                            selected_window_ps=[lower, upper],
                            gpio_window_margin_ps=upper-gpio_time,
                            projected_irq_latest_ps=irq_deadline,
                            flag_byte_end_ps=end_flag_byte,
                            irq_margin_ps=end_flag_byte-irq_deadline)
    electrical = electrical_profile(profile)
    electrical_pass = electrical['rc_gate_passed'] and all(v['passed'] for v in timings.values())
    return dict(id=spec['id'], history=spec['history'], phase_ps=spec['phase_ps'],
                functional_status='passed', electrical_status='passed' if electrical_pass else 'rejected',
                profile=profile['id'], rows=len(rows), decoded_frames=signatures,
                timing=timings, rc=electrical, event_count=len(events), event=event_result)


def provenance(output):
    source = output/'source'
    manifest = read(regular(output, 'source-manifest.json'))
    require(isinstance(manifest, dict) and manifest, 'empty source manifest')
    needed = set(PINNED) | {'experiments/board_envelope/run.py',
                           'experiments/board_envelope/plan.json', 'experiments/board_envelope/plan-freeze.json',
                           'experiments/transaction_lifetime/program.py', 'tools/protocol_program.py',
                           'experiments/robust_trigger/run.py', 'experiments/repair_routed/audit.py'}
    require(needed <= set(manifest), 'missing required source snapshot')
    for name, digest in manifest.items():
        require(sha(regular(source, name)) == digest, 'source snapshot changed: '+name)
    for name, digest in PINNED.items():
        require(manifest[name] == digest, 'pinned source changed: '+name)
    own_path = 'experiments/board_envelope/' + Path(__file__).name
    if own_path in manifest:
        require(manifest[own_path] == sha(__file__), 'executing auditor not frozen')
    if 'experiments/board_envelope/audit.py' in manifest:
        require(manifest['experiments/board_envelope/audit.py'] == sha(ROOT/'experiments/board_envelope/audit.py'),
                'original frozen observer changed')
    plan = read(source/'experiments/board_envelope/plan.json')
    freeze = read(source/'experiments/board_envelope/plan-freeze.json')
    require(freeze['declared_before_execution'] is True and
            freeze['plan_sha256'] == sha(source/'experiments/board_envelope/plan.json'), 'plan freeze mismatch')
    require(plan['histories'] == HISTORIES and plan['phases_ps'] == PHASES and
            plan['implementations'] == ['rtl', 'routed'] and
            [p['id'] for p in plan['profiles']] == PROFILES, 'case inventory changed')
    require(plan['recipe'] == dict(id='user', address=32, pointer=14, data_byte=1,
                                  fall_in_byte=3, output_pin=2, output_level=1), 'recipe changed')
    require(plan['mcp_gpio_delay_ps'] == 450000 and plan['mcp_irq_delay_ps'] == 600000 and
            plan['mcp_high_threshold_fraction'] == .8 and plan['rise_time_limit_ps'] == 1000000,
            'peripheral bound changed')
    require(plan['bit_half_ps'] == 6000000 and plan['framing_guard_ps'] == 7000000 and
            plan['controller_data_delay_ps'] == 1000000 and plan['target_data_delay_ps'] == 3450000,
            'fixture timing contract changed')
    require([p['expected_electrical_pass'] for p in plan['profiles']] == [True]*5+[False],
            'acceptance expectation changed')
    binding = physical_binding(output/'physical', source)
    require(read(output/'physical-binding.json') == binding, 'physical binding mismatch')
    summary = read(regular(output, 'execution-summary.json'))
    require(summary == dict(status='executed', cases=252, sources_unchanged=True), 'incomplete execution')
    program = read(regular(output, 'program.json'))['words']
    require(len(program) == 64 and all(type(w) is int and 0 <= w <= 65535 for w in program), 'bad image words')
    digest = hashlib.sha256(json.dumps(dict(engines=[dict(words=program)], bits_per_word=16),
                                       sort_keys=True).encode()).hexdigest()
    require(digest == PROGRAM_SHA256, 'image is not the previously audited 64-word repair')
    return plan, manifest, binding, program


def audit(output):
    output = Path(output).resolve()
    plan, manifest, binding, words = provenance(output)
    specs = read(regular(output, 'stimuli.json'))
    expected_ids = [h+'-p'+str(p) for h in HISTORIES for p in PHASES]
    require([s['id'] for s in specs] == expected_ids and
            [(s['history'], s['phase_ps']) for s in specs] == [(h, p) for h in HISTORIES for p in PHASES],
            'stimulus matrix differs')
    receipts = read(regular(output, 'executions.json'))
    require(len(receipts) == 24, 'command receipt count differs')
    receipt_map = {}
    for receipt in receipts:
        key = (receipt['profile'], receipt['implementation'], tuple(receipt['command']))
        require(key not in receipt_map, 'duplicate command receipt')
        receipt_map[key] = receipt
    consumed = set()
    results, comparisons = [], []
    for profile in plan['profiles']:
        for implementation in ('rtl', 'routed'):
            name = profile['id']+'-'+implementation
            directory = output/name
            commands = read(regular(directory, 'commands.json'))
            require(len(commands) == 2 and len(commands[1]) == 2, 'bad command inventory')
            base = Path(commands[1][1]).parent
            require(base.name == name and base.parent.name == output.name, 'command directory identity differs')
            work = base.parent
            sources = ([work/'source/src/project.v', work/'source/src/programmable_output.v']
                       if implementation == 'rtl' else [work/'physical'/n for n in
                         ('sg13cmos5l_stdcell.v', 'sg13cmos5l_udp.v', 'sg13cmos5l_io.v', 'netlist.v')])
            flags = [] if implementation == 'rtl' else ['-DFUNCTIONAL', '-DSIM']
            require(commands == [['/opt/oss-cad-suite/bin/iverilog', '-g2012', *flags, '-s', 'bench', '-o',
                                  str(base/'sim.vvp'), str(base/'bench.v'), *map(str, sources)],
                                 ['/opt/oss-cad-suite/bin/vvp', str(base/'sim.vvp')]], 'compiled inputs differ')
            for command, leaf in zip(commands, ('compile.log', 'simulation.log')):
                key = (profile['id'], implementation, tuple(command))
                require(key in receipt_map, 'missing command receipt')
                receipt = receipt_map[key]; consumed.add(key)
                require(receipt['profile'] == profile['id'] and receipt['implementation'] == implementation and
                        receipt['command'] == command and receipt['returncode'] == 0 and
                        receipt['log_sha256'] == sha(regular(directory, leaf)), 'execution receipt differs')
            lines = (directory/'simulation.log').read_text().splitlines()
            require(lines.count('MATRIX_COMPLETE') == 1 and
                    [s.removeprefix('CASE_COMPLETE ') for s in lines if s.startswith('CASE_COMPLETE ')] == expected_ids,
                    'incomplete simulation markers')
            require({p.name for p in (directory/'raw').iterdir()} == {s+'.csv' for s in expected_ids}, 'raw inventory differs')
            require(regular(directory, 'programs/user-0.hex').read_text() == ''.join(f'{w:04x}\n' for w in words),
                    'loaded HEX differs')
            bench = regular(directory, 'bench.v').read_text()
            require(not re.search(r'\bdut\.', bench), 'bench accesses private DUT state')
            require(re.findall(r'\$readmemh\("([^"\n]+)",memory,0,(\d+)\);', bench) ==
                    [(str(base/'programs/user-0.hex'), '63')]*21, 'program not loaded for every case')
            require(bench.count('for(i=0;i<64;i=i+1)begin host(1,memory[i][7:0]);host(2,memory[i][15:8]);end') == 21
                    and bench.count('host(3,1);') == 21, 'public loader count differs')
            require('always #25000 clk=~clk;' in bench and 'tt_um_stephen_ebert_protocol dut(.*);' in bench,
                    'clock or DUT changed')
            for spec in specs:
                raw = regular(directory, 'raw/'+spec['id']+'.csv')
                rows = []
                with raw.open() as stream:
                    for fields in csv.reader(stream):
                        require(len(fields) == len(FIELDS), 'raw field count differs')
                        rows.append(dict(zip(FIELDS, map(int, fields))))
                try:
                    result = audit_case(rows, spec, profile, plan)
                except EvidenceError as error:
                    result = dict(id=spec['id'], profile=profile['id'], functional_status='not_accepted',
                                  electrical_status='not_accepted', evidence_status='invalid', error=str(error),
                                  rc=electrical_profile(profile))
                except (ValueError, IndexError, KeyError) as error:
                    result = dict(id=spec['id'], profile=profile['id'], functional_status='rejected',
                                  electrical_status='rejected', error=str(error), rc=electrical_profile(profile))
                result.setdefault('evidence_status', 'valid')
                result.update(implementation=implementation, raw_sha256=sha(raw))
                result['expectation_met'] = ((result['functional_status'] == 'passed' and
                                             result['electrical_status'] == 'passed')
                                            if profile['expected_electrical_pass'] else
                                            result['evidence_status'] == 'valid' and
                                            not result['rc']['rc_gate_passed'] and
                                            result['electrical_status'] == 'rejected')
                results.append(result)
        for spec in specs:
            a = output/(profile['id']+'-rtl')/'raw'/(spec['id']+'.csv')
            b = output/(profile['id']+'-routed')/'raw'/(spec['id']+'.csv')
            comparisons.append(dict(profile=profile['id'], id=spec['id'], byte_identical=a.read_bytes() == b.read_bytes(),
                                    rtl_sha256=sha(a), routed_sha256=sha(b)))
    require(consumed == set(receipt_map), 'unused command receipt')
    passing = all(r['expectation_met'] for r in results) and all(c['byte_identical'] for c in comparisons)
    margins = [r['event']['gpio_window_margin_ps'] for r in results
               if r.get('event') and r['electrical_status'] == 'passed']
    return dict(schema='board-delay-envelope-independent-audit-v2', status='passed' if passing else 'failed',
                cases_executed=len(results), positive_cases_accepted=sum(r['electrical_status'] == 'passed' for r in results),
                expected_rejection_cases=sum(r['profile'] == 'over_capacitance' and
                                             r['electrical_status'] == 'rejected' for r in results),
                rtl_routed_traces_identical=all(c['byte_identical'] for c in comparisons),
                minimum_projected_gpio_window_margin_ps=min(margins) if margins else None,
                program_sha256=PROGRAM_SHA256, physical_binding=binding, source_sha256=manifest,
                executing_auditor_sha256=sha(__file__),
                auditor_in_simulation_snapshot='experiments/board_envelope/'+Path(__file__).name in manifest,
                auditor_revision=dict(version=2, changed_after_simulation_launch=True,
                    original_observer_sha256=manifest.get('experiments/board_envelope/audit.py'),
                    changes=['Key concurrent receipts by unique command identity.',
                             'Malformed negative-control evidence fails the entire audit.'],
                    acceptance_plan_unchanged=True),
                cases=results, comparisons=comparisons, limits=plan['scope'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    require(not args.output.exists(), 'refusing to overwrite audit output')
    # The acceptance plan predates execution; an independently written auditor
    # may follow it. Preserve that chronology instead of altering run manifests.
    saved = args.output.with_name(args.output.stem+'-auditor-source')
    require(not saved.exists(), 'refusing to overwrite auditor provenance')
    saved.mkdir(parents=True)
    identities = {}
    for name in ('experiments/board_envelope/audit_v2.py', 'experiments/board_envelope/audit.py',
                 'experiments/robust_trigger/audit.py',
                 'experiments/repair_routed/audit.py', 'experiments/recipe_preflight/audit.py'):
        target = saved/name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT/name, target)
        identities[name] = sha(target)
    (saved/'manifest.json').write_text(json.dumps(dict(
        purpose='Independently preserved executing auditor and imported observers; does not amend simulation freeze.',
        sources=identities), indent=2, sort_keys=True)+'\n')
    result = audit(args.directory)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True)+'\n')
    print(json.dumps({key: result[key] for key in ('status', 'cases_executed', 'positive_cases_accepted',
                                                 'expected_rejection_cases', 'rtl_routed_traces_identical')}))
    return 0 if result['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
