# SPDX-License-Identifier: Apache-2.0
"""Prospective SPI requests. All event times are absolute fixture nanoseconds."""
import json
from pathlib import Path

MAPS = {0: [2, 5, 0, 7], 1: [6, 1, 4, 3]}
UART_PINS = {0: 1, 1: 7}
HALF_NS = 1600
CS_HIGH_NS = 1600
CS_SETUP_NS = 1600
BOUNDARY_OFFSETS_NS = (25, 75, 125, 225, 425, 825)
SHORT_WIDTHS_NS = (50, 100, 200, 400, 800, 1600)
RESTART_WINDOW_NS = 16000


def payload(seed, length):
    return [((seed * 73 + i * 29) ^ (i >> 1)) & 255 for i in range(length)]


class Stimulus:
    def __init__(self, engine, length, algorithm, watchdog_ns):
        self.mapping = MAPS[engine]
        self.engine, self.length, self.algorithm = engine, length, algorithm
        self.watchdog_ns = watchdog_ns
        self.time = 0
        self.ext = 255 & ~(1 << self.mapping[2]) & ~(1 << self.mapping[3])
        self.events = [[0, 0, self.ext]]
        self.cases, self.host_actions = [], []

    def set(self, delay=0, **pins):
        self.time += delay
        for name, value in pins.items():
            bit = self.mapping[{'mosi': 0, 'sclk': 2, 'cs': 3}[name]]
            self.ext = (self.ext & ~(1 << bit)) | (value << bit)
        # Keep even unchanged events: they bind the requested observation tail.
        if self.events and self.events[-1][:2] == [self.time, 0]:
            self.events[-1][2] = self.ext
        else:
            self.events.append([self.time, 0, self.ext])

    def row(self, name, kind, start, **fields):
        self.cases.append(dict(name=name, kind=kind, start_ns=start, end_ns=self.time,
                               algorithm=self.algorithm, length=self.length,
                               **fields))

    def startup(self):
        self.set(3200)
        start = 0
        self.set(cs=1)
        rise = self.time
        self.set(CS_HIGH_NS)
        self.row('startup-selected', 'startup_selected', start, cs_rise_ns=rise,
                 payload=[], sample_ns=[], check_reply=False)

    def transfer(self, data, name, abort_index=None, abort_side=None, abort_offset=800,
                 extra_bits=0, stall_index=None, stall_side=None):
        assert len(data) == self.length
        self.set(cs=0, sclk=0, mosi=(data[0] >> 7) & 1)
        start, samples = self.time, []
        total = 8 * (self.length + 1)
        for index in range(total + extra_bits):
            low_wait = CS_SETUP_NS if index == 0 else HALF_NS
            if index == abort_index and abort_side == 'before':
                self.set(low_wait // 2, cs=1)
                break
            if index == stall_index and stall_side == 'before':
                self.set(max(0, start + self.watchdog_ns + 3200 - self.time))
                self.row(name, 'watchdog', start, payload=data, sample_ns=samples,
                         check_reply=False, stall_index=index, stall_side=stall_side)
                return
            self.set(low_wait, sclk=1)
            samples.append(self.time)
            if index == abort_index and abort_side == 'after':
                self.set(abort_offset, cs=1)
                break
            if index == stall_index and stall_side == 'after':
                self.set(max(0, start + self.watchdog_ns + 3200 - self.time))
                self.row(name, 'watchdog', start, payload=data, sample_ns=samples,
                         check_reply=False, stall_index=index, stall_side=stall_side)
                return
            self.set(HALF_NS, sclk=0)
            if index + 1 < 8 * self.length:
                bit = index + 1
                self.set(mosi=(data[bit // 8] >> (7 - bit % 8)) & 1)
        else:
            self.set(CS_HIGH_NS, cs=1)
        rise = self.time
        self.set(CS_HIGH_NS)
        self.row(name, 'valid' if abort_index is None else 'abort', start,
                 cs_rise_ns=rise, payload=data, sample_ns=samples,
                 check_reply=abort_index is None, abort_index=abort_index,
                 abort_side=abort_side, abort_offset_ns=abort_offset if abort_side == 'after' else None,
                 extra_bits=extra_bits)

    def short(self, width):
        self.set(cs=0, sclk=0)
        start = self.time
        self.set(width, cs=1)
        rise = self.time
        self.set(CS_HIGH_NS)
        self.row('short-%d' % width, 'abort', start, cs_rise_ns=rise,
                 payload=payload(width, self.length), sample_ns=[], check_reply=False)

    def restart(self, name):
        self.set(CS_HIGH_NS, cs=1, sclk=0)
        start = self.time
        self.events.append([start, 1, self.ext])
        self.host_actions.append(dict(name=name, time_ns=start, engine=self.engine,
                                      operation='stop-start', window_ns=RESTART_WINDOW_NS))
        self.set(RESTART_WINDOW_NS)
        self.row(name, 'restart', start, payload=[], sample_ns=[], check_reply=False)

    def near_before(self):
        self.set(cs=0, sclk=0)
        start = self.time
        self.set(self.watchdog_ns - 3200, cs=1)
        rise = self.time
        self.set(CS_HIGH_NS)
        self.row('near-timeout-before', 'abort', start, cs_rise_ns=rise,
                 payload=payload(149, self.length), sample_ns=[], check_reply=False)

    def idle(self):
        start = self.time
        self.set(self.watchdog_ns + 3200, cs=1, sclk=0)
        self.row('deselected-idle', 'idle', start, payload=[], sample_ns=[], check_reply=False)

    def write(self, folder, suite):
        folder = Path(folder)
        (folder/'stimulus.dat').write_text(''.join('%d %d %02x\n' % tuple(e) for e in self.events))
        data = dict(schema='checksum-recovery-schedule-v1', suite=suite,
                    duration_ns=self.time, length=self.length, algorithm=self.algorithm,
                    cases=self.cases,
                    external_events=[dict(time_ns=t, ext=value) for t, op, value in self.events if op == 0],
                    host_actions=self.host_actions)
        (folder/'schedule.json').write_text(json.dumps(data, indent=2)+'\n')
        return data


def schedule(engine, length, algorithm, watchdog_ns, suite='full'):
    s = Stimulus(engine, length, algorithm, watchdog_ns)
    s.startup()
    if suite == 'values':
        assert length == 1
        for value in range(256): s.transfer([value], 'value-%03d' % value)
    elif suite == 'boundary':
        if length == 9:
            s.transfer(list(b'123456789'), 'known-123456789')
        s.transfer([0] * length, 'valid-zero')
        s.transfer([255] * length, 'valid-ones')
        s.transfer(payload(17, length), 'valid-mixed')
    elif suite in ('abort-control', 'reset-control', 'crc-control'):
        s.transfer(payload(29, length), 'control-first')
        if suite == 'abort-control':
            s.transfer(payload(31, length), 'control-abort', 0, 'before')
        s.transfer(payload(47, length), 'control-second')
    elif suite in ('full', 'quick'):
        s.transfer([0] * length, 'valid-zero')
        s.transfer([255] * length, 'valid-ones')
        s.transfer([1 << (i % 8) for i in range(length)], 'valid-walk')
        s.transfer(payload(17, length), 'valid-mixed')
        indices = range(8 * (length + 1)) if suite == 'full' else (0, 7, 8 * length - 1, 8 * length, 8 * length + 7)
        for index in indices:
            for side in ('before', 'after'):
                s.transfer(payload(index + 3, length), 'abort-%03d-%s' % (index, side), index, side)
                s.transfer(payload(index + 91, length), 'retry-%03d-%s' % (index, side))
        if suite == 'full':
            for byte in range(length):
                for offset in BOUNDARY_OFFSETS_NS:
                    s.transfer(payload(byte + offset, length), 'boundary-%d-%d' % (byte, offset),
                               byte * 8 + 7, 'after', offset)
                    s.transfer(payload(byte + offset + 1, length), 'boundary-retry-%d-%d' % (byte, offset))
            for width in SHORT_WIDTHS_NS:
                s.short(width)
                s.transfer(payload(width + 1, length), 'short-retry-%d' % width)
        s.transfer(payload(121, length), 'extra-clocks', extra_bits=16)
        s.transfer(payload(122, length), 'after-extra-clocks')
        s.idle()
        s.transfer(payload(131, length), 'after-idle')
        s.near_before()
        s.transfer(payload(151, length), 'after-near-before')
        stalls = ((0, 'before'), (0, 'after'), (8 * length, 'before'), (8 * length, 'after'))
        if suite == 'quick': stalls = stalls[:1]
        for index, side in stalls:
            name = 'stall-%03d-%s' % (index, side)
            s.transfer(payload(index + 163, length), name, stall_index=index, stall_side=side)
            s.restart('restart-'+name)
            s.transfer(payload(index + 179, length), 'retry-'+name)
    else:
        raise ValueError('unknown schedule suite')
    s.set(6400, cs=1, sclk=0)
    return s
