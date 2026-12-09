# SPDX-License-Identifier: Apache-2.0
"""Synthetic controls for the observer, never counted as DUT measurements."""
import copy
import unittest

from experiments.short_pulse_comparison.audit import (
    ALLOWANCE_PS, PAYLOAD, UART_PERIOD_PS, audit, digest, external_projection,
    input_projection, projection, read,
)


def resolve(row):
    row['uio_in'] = (row['uio_out'] & row['uio_oe']) | (row['external'] & ~row['uio_oe'])
    row['sda'] = (row['uio_in'] >> 6) & 1
    row['scl'] = (row['uio_in'] >> 4) & 1
    row['event'] = (row['uio_in'] >> 1) & 1
    row['uart'] = (row['uio_in'] >> 3) & 1


def controls(trace, isolated, contract):
    """Repeat deterministic corruptions of actual passing observations.

    Nothing is written or simulated.  The untouched evidence is re-audited
    first.  Every corruption changes copied evidence, never baseline files.
    These controls are observer checks, not additional successful DUT cases.
    """
    trace, isolated, contract = read(trace), read(isolated), read(contract)
    if 'input_sha256' not in contract or 'external_sha256' not in contract:
        raise ValueError('controls require independently bound bus and external input projections')
    baseline = audit(trace, isolated, contract)
    if baseline['status'] != 'passed':
        raise ValueError('controls need a passing public-wire audit')
    results = []
    arm = trace['metadata']['armed_ps']

    def negative(name, mutate):
        candidate, reference, declaration = copy.deepcopy((trace, isolated, contract))
        mutate(candidate, reference, declaration)
        try:
            audit(candidate, reference, declaration)
        except ValueError as error:
            results.append(dict(name=name, rejected=True, reason=str(error)))
        else:
            results.append(dict(name=name, rejected=False, reason=None))

    def index(value):
        limit = value['metadata']['armed_ps']+10*UART_PERIOD_PS
        return next(i for i, row in enumerate(value['rows']) if row['t_ps'] > limit)

    def event_omission(value, _reference, _contract):
        for row in value['rows']:
            row['uio_out'] &= ~2
            resolve(row)

    def event_move(value, _reference, _contract, edge):
        if edge == 'rise':
            begin = baseline['event_rise_ps']
            end = begin+ALLOWANCE_PS+value['metadata']['period_ps']
            for row in value['rows']:
                if begin <= row['t_ps'] < end:
                    row['uio_out'] &= ~2
                    resolve(row)
        else:
            begin = baseline['event_fall_ps']
            end = begin+ALLOWANCE_PS+value['metadata']['period_ps']
            for row in value['rows']:
                if begin <= row['t_ps'] < end:
                    row['uio_out'] |= 2
                    resolve(row)

    def false_event(value, _reference, _contract):
        chosen = index(value)
        value['rows'][chosen]['uio_out'] ^= 2
        value['rows'][chosen]['uio_oe'] |= 2
        resolve(value['rows'][chosen])

    if trace['metadata']['expect_target']:
        negative('missing_event_pulse', event_omission)
        negative('event_rise_outside_window', lambda *args: event_move(*args, 'rise'))
        negative('event_fall_wrong_width', lambda *args: event_move(*args, 'fall'))
    negative('additional_event_transition', false_event)

    def field_change(value, field, mask, update_resolution=False):
        row = value['rows'][index(value)]
        row[field] ^= mask
        if update_resolution:
            resolve(row)

    negative('host_command_after_arm', lambda a, b, c: field_change(a, 'ui_in', 1))
    negative('fault_after_arm', lambda a, b, c: field_change(a, 'uo_out', 128))
    negative('illegal_output_enable', lambda a, b, c: field_change(a, 'uio_oe', 1, True))
    negative('event_output_enable_drop', lambda a, b, c: field_change(a, 'uio_oe', 2, True))
    negative('normalized_sda_alias', lambda a, b, c: field_change(a, 'sda', 1))
    negative('changed_sda_input', lambda a, b, c: field_change(a, 'external', 64, True))
    negative('changed_irq_input', lambda a, b, c: field_change(a, 'external', 128, True))
    negative('changed_uart_busy_only', lambda a, b, c: field_change(a, 'uio_out', 8, True))

    def both_changed(value, reference, _contract, field, mask):
        # Isolated and busy captures have different redundant sampling rows.
        # Mutate the same physical instant by inserting explicit rows, then
        # preserve every other pin; projection equality remains intact.
        relative = baseline['uart']['first_start_ps']+UART_PERIOD_PS//2
        for capture in (value, reference):
            when = capture['metadata']['armed_ps']+relative
            finish = when+UART_PERIOD_PS//4
            previous = [row for row in capture['rows'] if row['t_ps'] <= when][-1]
            after = [row for row in capture['rows'] if row['t_ps'] <= finish][-1]
            changed, restored = dict(previous, t_ps=when), dict(after, t_ps=finish)
            capture['rows'] = [row for row in capture['rows'] if row['t_ps'] not in (when, finish)]+[changed, restored]
            for row in capture['rows']:
                if when <= row['t_ps'] < finish:
                    row[field] ^= mask
                    resolve(row)
            capture['rows'].sort(key=lambda row:row['t_ps'])

    negative('corrupt_uart_and_reference', lambda *args: both_changed(*args, 'uio_out', 8))
    negative('uart_enable_drop_and_reference', lambda *args: both_changed(*args, 'uio_oe', 8))

    def late_start(value, reference, _contract):
        for capture in (value, reference):
            until = capture['metadata']['armed_ps']+3*UART_PERIOD_PS
            for row in capture['rows']:
                if row['t_ps'] < until:
                    row['uio_out'] |= 8
                    resolve(row)
    negative('delayed_uart_first_frame', late_start)

    def stopped(value, reference, _contract):
        projected = projection(value['rows'], value['metadata']['armed_ps'], value['metadata']['end_ps'])
        falling = [row[0] for previous, row in zip(projected, projected[1:])
                   if previous[3] == 1 and row[3] == 0]
        start = falling[0]
        for _ in range(len(PAYLOAD)-1):
            start = next(t for t in falling if t >= start+10*UART_PERIOD_PS)
        stopping_at = start+10*UART_PERIOD_PS
        for capture in (value, reference):
            for row in capture['rows']:
                if row['t_ps'] >= capture['metadata']['armed_ps']+stopping_at:
                    row['uio_out'] |= 8
                    resolve(row)
    negative('uart_stopped_after_one_payload', stopped)

    negative('missing_observation_endpoint', lambda a, b, c: a['rows'].pop())
    def shorten_reference(value, reference, _contract):
        reference['metadata']['end_ps'] -= 1
        reference['rows'][-1]['t_ps'] -= 1
    negative('shortened_reference_interval', shorten_reference)

    return dict(schema='short-pulse-comparison-observer-controls-v1',
                passed=all(result['rejected'] for result in results),
                baseline_audit_sha256=digest(baseline), tests=results,
                rejected_count=sum(result['rejected'] for result in results),
                executed_simulations=0)


def example(target=True, width=1_500_000_000):
    arm = 1_000_000
    end = arm+3_000_000_000
    updates = {0: {}, arm: {'ui_in': 1}, arm+50_000: {'event_oe': 1},
               arm+100_000: {'uart_oe': 1, 'uart_latch': 1}, end: {}}
    def put(when, **values):
        updates.setdefault(when, {}).update(values)
    # Complete 8N1 frames, no additional inter-frame idle.  Only the final
    # frame may be partial; every generated bit is independent of the auditor.
    frame = 0
    start = arm+500_000
    while start < end:
        byte = PAYLOAD[frame % len(PAYLOAD)]
        bits = [0]+[(byte >> bit) & 1 for bit in range(8)]+[1]
        for bit, level in enumerate(bits):
            when = start+bit*UART_PERIOD_PS
            if when < end:
                put(when, uart_latch=level)
        start += 10*UART_PERIOD_PS
        frame += 1
    # A conventional bit-banged public trace, generated without using any
    # production peer, program, decoder, or timing-report helper.
    moment = arm+5_000_000
    half = 5_000_000
    put(moment, sda=0)
    moment += half
    put(moment, scl=0)
    def byte(value, ack=0):
        nonlocal moment
        for level in [(value >> bit) & 1 for bit in range(7, -1, -1)]+[ack]:
            moment += half
            put(moment, sda=level)
            moment += half
            put(moment, scl=1)
            moment += half
            put(moment, scl=0)
        return moment
    byte(0x40)
    byte(0x0e if target else 0x0f)
    moment += half
    put(moment, sda=1)
    moment += half
    put(moment, scl=1)
    moment += half
    put(moment, sda=0)
    moment += half
    put(moment, scl=0)
    anchor = byte(0x41)
    byte(0x00, ack=1)
    moment += half
    put(moment, sda=0)
    moment += half
    put(moment, scl=1)
    moment += half
    put(moment, sda=1)
    if target:
        put(anchor+10_000_000+250_000, event_latch=1)
        put(anchor+10_000_000+250_000+width, event_latch=0)
    initial = dict(sda=1, scl=1, ui_in=0, event_oe=0, uart_oe=0,
                   event_latch=0, uart_latch=1)
    def materialize(isolated):
        state = dict(initial)
        rows = []
        for when, change in sorted(updates.items()):
            state.update(change)
            rows.append(dict(t_ps=when,
                sda=1 if isolated else state['sda'], scl=1 if isolated else state['scl'],
                event=0 if isolated else state['event_latch']*state['event_oe'],
                uart=state['uart_latch'] if state['uart_oe'] else 1,
                uio_out=(0 if isolated else state['event_latch']*2)+state['uart_latch']*8,
                uio_oe=state['event_oe']*2+state['uart_oe']*8,
                ui_in=state['ui_in'], rst_n=1, ena=1, uo_out=0))
            rows[-1]['external'] = 0x88 | rows[-1]['sda']*64 | rows[-1]['scl']*16
            resolve(rows[-1])
        return dict(metadata=dict(armed_ps=arm, end_ps=end, period_ps=50_000,
            delay_ps=10_000_000, width_ps=width, bit_period_ps=UART_PERIOD_PS,
            payload_hex=PAYLOAD.hex(), expect_target=target and not isolated), rows=rows)
    trace, reference = materialize(False), materialize(True)
    contract = {key:trace['metadata'][key] for key in
                ('delay_ps', 'width_ps', 'bit_period_ps', 'payload_hex', 'expect_target')}
    contract['input_sha256'] = digest(input_projection(trace['rows'], arm, end))
    contract['external_sha256'] = digest(external_projection(trace['rows'], arm, end))
    return trace, reference, contract


class ObserverControls(unittest.TestCase):
    def setUp(self):
        self.trace, self.reference, self.contract = example()

    def check(self, trace=None, reference=None, contract=None):
        return audit(self.trace if trace is None else trace,
                     self.reference if reference is None else reference,
                     self.contract if contract is None else contract)

    def test_valid_pulse(self):
        report = self.check()
        self.assertEqual(report['status'], 'passed')
        self.assertEqual(report['actual_width_ps'], 1_500_000_000)
        self.assertTrue(report['input_contract_checked'])
        self.assertGreaterEqual(report['uart']['complete_frames'], len(PAYLOAD))

    def test_valid_other_width(self):
        self.assertEqual(audit(*example(width=1_800_000_000))['status'], 'passed')

    def test_valid_no_target(self):
        report = audit(*example(target=False))
        self.assertEqual(report['target_reads'], 0)
        self.assertIsNone(report['event_rise_ps'])

    def test_metadata_does_not_supply_anchor(self):
        trace = copy.deepcopy(self.trace)
        trace['metadata']['claimed_anchor_ps'] = 42
        self.assertNotEqual(self.check(trace=trace)['anchor_ps'], 42)

    def test_missing_pulse(self):
        trace = copy.deepcopy(self.trace)
        for row in trace['rows']:
            row['event'] = 0
            row['uio_out'] &= ~2
            resolve(row)
        with self.assertRaisesRegex(ValueError, 'event pulse'):
            self.check(trace=trace)

    def test_wrong_width(self):
        contract = dict(self.contract, width_ps=1_500_000_001)
        trace = copy.deepcopy(self.trace)
        trace['metadata']['width_ps'] = contract['width_ps']
        reference = copy.deepcopy(self.reference)
        reference['metadata']['width_ps'] = contract['width_ps']
        with self.assertRaisesRegex(ValueError, 'duration differs'):
            self.check(trace, reference, contract)

    def test_wrong_onset(self):
        contract = dict(self.contract, delay_ps=20_000_000)
        trace = copy.deepcopy(self.trace)
        trace['metadata']['delay_ps'] = contract['delay_ps']
        reference = copy.deepcopy(self.reference)
        reference['metadata']['delay_ps'] = contract['delay_ps']
        with self.assertRaisesRegex(ValueError, 'onset outside'):
            self.check(trace, reference, contract)

    def test_uart_corruption(self):
        trace = copy.deepcopy(self.trace)
        row = next(row for row in trace['rows'] if row['t_ps'] > 50_000_000)
        row['uart'] ^= 1
        row['uio_out'] ^= 8
        resolve(row)
        with self.assertRaisesRegex(ValueError, 'busy/isolated UART'):
            self.check(trace=trace)

    def test_identically_wrong_uart_is_still_rejected(self):
        trace, reference = copy.deepcopy(self.trace), copy.deepcopy(self.reference)
        for value in (trace, reference):
            row = next(row for row in value['rows'] if row['t_ps'] > 50_000_000)
            row['uart'] ^= 1
            row['uio_out'] ^= 8
            resolve(row)
        with self.assertRaisesRegex(ValueError, 'UART'):
            self.check(trace, reference)

    def test_host_change(self):
        trace = copy.deepcopy(self.trace)
        trace['rows'][-2]['ui_in'] ^= 1
        with self.assertRaisesRegex(ValueError, 'host changed'):
            self.check(trace=trace)

    def test_illegal_ownership(self):
        trace = copy.deepcopy(self.trace)
        trace['rows'][-2]['uio_oe'] |= 1
        resolve(trace['rows'][-2])
        with self.assertRaisesRegex(ValueError, 'outside event/UART'):
            self.check(trace=trace)

    def test_event_enable_drop(self):
        trace = copy.deepcopy(self.trace)
        trace['rows'][-2]['uio_oe'] &= ~2
        resolve(trace['rows'][-2])
        with self.assertRaisesRegex(ValueError, 'event output enable dropped'):
            self.check(trace=trace)

    def test_uart_enable_drop(self):
        trace, reference = copy.deepcopy(self.trace), copy.deepcopy(self.reference)
        for value in (trace, reference):
            value['rows'][-2]['uio_oe'] &= ~8
            value['rows'][-2]['uart'] = 1
            resolve(value['rows'][-2])
        with self.assertRaisesRegex(ValueError, 'UART output enable dropped'):
            self.check(trace, reference)

    def test_altered_bus_stimulus(self):
        trace = copy.deepcopy(self.trace)
        row = next(row for row in trace['rows'] if row['t_ps'] > 20_000_000 and row['scl'] == 0)
        row['external'] ^= 64
        resolve(row)
        with self.assertRaisesRegex(ValueError, 'frozen stimulus'):
            self.check(trace=trace)

    def test_shortened_capture(self):
        trace = copy.deepcopy(self.trace)
        trace['rows'].pop()
        with self.assertRaisesRegex(ValueError, 'arm/end outside'):
            self.check(trace=trace)

    def test_duration_reference_cannot_be_shortened(self):
        reference = copy.deepcopy(self.reference)
        reference['metadata']['end_ps'] -= 1
        reference['rows'][-1]['t_ps'] -= 1
        with self.assertRaisesRegex(ValueError, 'duration differs'):
            self.check(reference=reference)

    def test_uart_stops_after_first_payload(self):
        trace, reference = copy.deepcopy(self.trace), copy.deepcopy(self.reference)
        for value in (trace, reference):
            for row in value['rows']:
                if row['t_ps'] >= 1_500_000+len(PAYLOAD)*10*UART_PERIOD_PS:
                    row['uart'] = 1
                    row['uio_out'] |= 8
                    resolve(row)
        with self.assertRaisesRegex(ValueError, 'UART stopped'):
            self.check(trace, reference)

    def test_late_uart_start(self):
        trace, reference = copy.deepcopy(self.trace), copy.deepcopy(self.reference)
        # Both arms share this corruption, so reference equality alone cannot
        # reject a transmitter that waits until the pulse has ended.
        for value in (trace, reference):
            for row in value['rows']:
                if row['t_ps'] < 50_000_000:
                    row['uart'] = 1
                    row['uio_out'] |= 8
                    resolve(row)
        with self.assertRaisesRegex(ValueError, 'within one bit of enable'):
            self.check(trace, reference)

    def test_normalized_bus_alias(self):
        trace = copy.deepcopy(self.trace)
        trace['rows'][-2]['sda'] ^= 1
        with self.assertRaisesRegex(ValueError, 'normalized pin alias'):
            self.check(trace=trace)

    def test_changed_irq_input(self):
        trace = copy.deepcopy(self.trace)
        trace['rows'][-2]['external'] ^= 128
        resolve(trace['rows'][-2])
        with self.assertRaisesRegex(ValueError, 'external inputs differ'):
            self.check(trace=trace)

    def test_copied_evidence_controls(self):
        result = controls(self.trace, self.reference, self.contract)
        self.assertTrue(result['passed'], result)
        self.assertEqual(result['rejected_count'], len(result['tests']))
        checks = {entry['name']:entry for entry in result['tests']}
        self.assertNotIn('busy/isolated', checks['corrupt_uart_and_reference']['reason'])
        self.assertEqual(checks['uart_enable_drop_and_reference']['reason'], 'UART output enable dropped')

    def test_no_target_copied_evidence_controls(self):
        result = controls(*example(target=False))
        self.assertTrue(result['passed'], result)


if __name__ == '__main__':
    unittest.main()
