"""Independent public-pin observer; imports no sequence generator or ISA model."""
from pathlib import Path
import json
from experiments.max31855.audit import Trace, Checks, bit, decode_word


def audit(folder):
    folder = Path(folder)
    meta = json.loads((folder/'meta.json').read_text())
    schedule = json.loads((folder/'schedule.json').read_text())
    trace = Trace(folder/'trace.csv')
    c = Checks()
    timing = meta.get('timing')
    if timing is None:
        # Retained v1 20MHz captures predate explicit metadata.
        core, half, watchdog = 50, 64, 64
    else:
        expected = {'reply-sequence-20mhz-scaled-v1': (50,64,64,128),
                    'reply-sequence-40mhz-scaled-v1': (25,128,128,256)}
        values = expected.get(timing.get('profile'))
        c.check(values is not None, 'clock_profile_unknown')
        if values is None: return c.result({})
        core, half, watchdog, uart_clocks = values
        c.check((timing.get('clock_period_ns'),timing.get('spi_half_clocks'),
                 timing.get('watchdog_units'),timing.get('uart_period_clocks')) == values,
                'clock_profile_values')
        c.check(meta.get('clock_period_ns') == core, 'actual_fixture_clock')
        clock_path=folder/'clock-edges.csv'
        if clock_path.exists():
            clock_ps=[int(v) for v in clock_path.read_text().splitlines()[1:]]
            c.check(len(clock_ps)==16 and all(b-a == core*1000 for a,b in zip(clock_ps,clock_ps[1:])),
                    'observed_core_period')
        else: c.check(False, 'clock_trace_missing')
        c.check(schedule.get('timing') == timing, 'schedule_profile_binding')
    release_ns = 16*core
    gap_ns = half*core
    watchdog_ns = watchdog*256*core
    so, clock, cs, _ = meta['mapping']
    uart = meta['uart_pin']
    epoch = meta['stimulus_epoch_ns']
    end = epoch + schedule['duration_ns']
    rows = trace.physical_interval(epoch, end)
    c.check(meta['host_writes_during_stimulus'] == 0 and
            len({r['ui'] for r in rows}) == 1, 'host_intervention')
    c.check(trace.times[-1] == end + 2 == meta['trace_end_ns'], 'capture_duration')
    actual_events = []
    prev = trace.at(epoch, before=True)['ext']
    for row in trace.between(epoch, end + 1):
        if row['ext'] != prev:
            actual_events.append((row['time_ns'] - epoch - 1, row['ext']))
            prev = row['ext']
    previous = trace.at(epoch, before=True)['ext']
    expected_events = []
    for t, v in schedule['events']:
        if v != previous:
            expected_events.append((t, v))
            previous = v
    c.check(actual_events == expected_events, 'stimulus_binding')
    for row in rows:
        c.check(not row['oe'] & ~((1 << so) | (1 << uart)), 'pin_ownership')
        c.check(row['inputs'] == ((row['pins'] & row['oe']) |
                                  (row['ext'] & ~row['oe'] & 255)), 'pin_resolution')
    index, transaction, faulted = 0, None, False
    transactions, watchdogs, releases = [], [], []
    prev = trace.at(epoch)
    startup_end = None
    for row in rows:
        t = row['time_ns'] - 1
        if row['status'] & 0x80 and not faulted:
            c.check(transaction is not None, 'unexpected_idle_fault')
            faulted = True
            if transaction:
                elapsed = t - transaction['start']
                c.check(watchdog_ns <= elapsed <= watchdog_ns + release_ns + 1, 'watchdog_deadline', elapsed=elapsed)
                watchdogs.append(elapsed)
        if faulted:
            c.check(not bit(row, 'oe', so), 'fault_output_release')
        if not bit(prev, 'ext', cs) and bit(row, 'ext', cs):
            if startup_end is None:
                startup_end = t
            elif transaction is not None:
                transaction['end'] = t
                n = len(transaction['samples'])
                transaction.update(bits=n, index=index, word=meta['frames'][index], faulted=faulted)
                transactions.append(transaction)
                if not faulted and n == 32:
                    index = ((index + 1) % len(meta['frames']) if meta['policy'] == 'cycle'
                             else min(index + 1, len(meta['frames']) - 1))
                interval = trace.physical_interval(t, min(t + gap_ns, end))
                off = next((r['time_ns'] - 1 for r in interval if not bit(r, 'oe', so)), None)
                c.check(off is not None and off-t <= release_ns, 'deselection_release', elapsed=None if off is None else off-t)
                releases.append(None if off is None else off-t)
                c.check(all(not bit(r, 'oe', so) for r in trace.physical_interval(t+release_ns+1, min(t+gap_ns-1, end))),
                        'deselected_drive')
                transaction = None
        if bit(prev, 'ext', cs) and not bit(row, 'ext', cs):
            c.check(startup_end is not None, 'startup_deselection_missing')
            transaction = dict(start=t, samples=[])
        if (not bit(prev, 'ext', clock) and bit(row, 'ext', clock) and
                not bit(row, 'ext', cs)):
            c.check(transaction is not None, 'clock_without_selection')
            if transaction is not None:
                n = len(transaction['samples'])
                expected = (meta['frames'][index] >> (31 - min(n, 31))) & 1
                at = trace.at(t, before=True)
                if not faulted:
                    c.check(bit(at, 'oe', so) and bit(at, 'pins', so) == expected,
                            'reply_bit', index=index, bit=n, observed=bit(at,'pins',so), expected=expected)
                    c.check(all(bit(r,'oe',so) and bit(r,'pins',so) == expected
                                for r in trace.physical_interval(t-core,t+core)), 'sample_setup_hold', bit=n)
                else:
                    c.check(not bit(at,'oe',so), 'fault_automatic_restart')
                transaction['samples'].append(dict(time=t, observed=bit(at,'pins',so), driven=bit(at,'oe',so)))
        prev = row
    c.check(startup_end is not None and all(not bit(r,'oe',so) for r in
             trace.physical_interval(epoch,startup_end)), 'startup_selected_drive')
    if transaction:
        transaction.update(bits=len(transaction['samples']), index=index,
                           word=meta['frames'][index], faulted=faulted)
        transactions.append(transaction)
    # During SCLK high each observed bit must stay driven and stable, until CS
    # deselects or watchdog expiry. This checks more than sample centers.
    falls = trace.edges('ext', clock, False)
    for tx in transactions:
        for n, sample in enumerate(tx['samples']):
            if not sample['driven']: continue
            stop = min((edge-1 for edge in falls if edge-1 > sample['time']), default=end)
            stop = min(stop, tx.get('end',end))
            expected = (tx['word'] >> (31-min(n,31))) & 1
            active = [r for r in trace.physical_interval(sample['time'],stop) if not (r['status'] & 0x80)]
            c.check(all(bit(r,'oe',so) and bit(r,'pins',so)==expected for r in active),
                    'high_phase_stability', bit=n)
    c.check(len(transactions) == schedule['transactions'], 'transaction_inventory',
            expected=schedule['transactions'], actual=len(transactions))
    c.check(len(watchdogs) == schedule['watchdogs'], 'watchdog_inventory')
    c.check(meta['final_sensor_status'] == (4 if faulted else 0), 'final_status')
    for tx in transactions:
        if tx['bits'] >= 32 and not tx['faulted']:
            observed = 0
            for sample in tx['samples'][:32]: observed = observed * 2 + sample['observed']
            tx['observed_word'] = f'{observed:08x}'
            tx['decoded'] = decode_word(observed)
    return c.result(dict(transactions=transactions, watchdogs_ns=watchdogs,
                         maximum_release_ns=max((n for n in releases if n is not None), default=None),
                         sampled_bits=sum(len(tx['samples']) for tx in transactions)))
