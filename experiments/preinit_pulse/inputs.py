# SPDX-License-Identifier: Apache-2.0
"""Recorded startup + declared background + recorded target/idle suffix.

Only external SDA/SCL/IRQ are extracted. No recorded DUT output is replayed.
"""
from experiments.short_pulse_comparison import run as previous
from experiments.robust_trigger.stimulus import generate
from experiments.short_pulse_comparison.audit import decode_i2c, find_anchors

PREFIXES = ('none', 'other_address', 'other_register', 'address_nack',
            'pointer_nack', 'partial_stop', 'restart_other_address')
RECORD_ID = 'complete_fix-required-1800us'
RECORD_SHA = '91425b0c2060cb7255997b0763966a114bd2e98a78df5f6004e13795dbdb2954'


def segment(record, begin, end):
    rows = record['pin_rows']
    first = [r for r in rows if r['t_ps'] <= begin][-1]
    events = [[0, previous.external(first)]]
    for row in rows:
        if begin < row['t_ps'] <= end:
            value = previous.external(row)
            if value != events[-1][1]:
                events.append([row['t_ps'] - begin, value])
    assert events[0][1] == events[-1][1] == 0xd8
    return dict(events=events, duration_ps=end-begin,
                source_begin_ps=begin, source_end_ps=end)


def frames_of(events, duration):
    rows = [dict(t_ps=t, sda=(value >> 6) & 1, scl=(value >> 4) & 1)
            for t, value in events]
    rows.append(dict(rows[-1], t_ps=duration))
    return decode_i2c(rows)


def make(record, prefix, present):
    assert prefix in PREFIXES and type(present) is bool
    transfers = [t for t in record['transfers'] if not t['armed']]
    assert len(transfers) == 11
    startup = segment(record, transfers[0]['begin_ps']-5_000_000,
                      record['arm_completed_ps'])
    startup_frames = frames_of(startup['events'], startup['duration_ps'])
    assert len(startup_frames) == 11 and not find_anchors(startup_frames)
    expected = [[0x40, *pair] for pair in ([10,8,8], [0,127,255],
        [0,127,127], [0,127,127], [2,0,0], [4,1,0], [6,0,0],
        [8,0,0], [10,8,8], [12,0,0], [20,0,0])]
    assert [f['bytes'] for f in startup_frames] == expected
    assert all(f['acks'] == [0]*4 and f['end_kind'] == 'stop' for f in startup_frames)
    background = generate(dict(prefix=prefix, half_period_ps=5_000_000,
                               phase_ps=0, target_present=False),
                          dict(address=32, pointer=14))
    bg_events = [[t, ((v & 1)<<6) | (((v>>1)&1)<<4) | (((v>>3)&1)<<7) | 8]
                 for t, v in background['events']]
    suffix = previous.extract(record)
    pieces = [('recorded_configuration', startup['events'], startup['duration_ps']),
              ('generated_background', bg_events, background['duration_ps']),
              ('recorded_target_suffix' if present else 'idle_control_suffix',
               suffix['events'] if present else [[0, 0xd8]], suffix['duration_ps'])]
    events, segments, offset = [[0,0xd8]], [], 0
    for name, local, duration in pieces:
        assert local[0][1] == 0xd8
        for t, value in local:
            if value != events[-1][1]:
                events.append([offset+t, value])
        segments.append(dict(kind=name, begin_ps=offset, end_ps=offset+duration,
                             decoded_frames=frames_of(local, duration)))
        offset += duration
    frames = frames_of(events, offset)
    assert bool(find_anchors(frames)) == present
    return dict(schema='preinit-pulse-input-v1', prefix=prefix, target_present=present,
                events=events, duration_ps=offset, segments=segments,
                startup_source_begin_ps=startup['source_begin_ps'],
                startup_source_end_ps=startup['source_end_ps'],
                source_sha256=RECORD_SHA, configuration_writes=11,
                rule='external SDA/SCL/IRQ only; no recorded event or UART output')
