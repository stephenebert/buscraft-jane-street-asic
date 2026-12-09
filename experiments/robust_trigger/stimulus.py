# SPDX-License-Identifier: Apache-2.0
"""Deterministic public-wire inputs, independent of either trigger program.

This qualification stage supplies resolved external bus levels. It does not
pretend to run a peripheral or driver. The later native gate must close that loop.
"""
import itertools


class Bus:
    def __init__(self, half, phase):
        self.half = half
        self.t = 20_000_000 + phase
        self.sda = self.scl = 1
        self.events = [[0, 11]]  # IRQ inactive; external event input ignored.

    def set(self, sda=None, scl=None):
        if sda is not None: self.sda = sda
        if scl is not None: self.scl = scl
        value = 8 | self.sda | (self.scl << 1)
        if self.events[-1][1] != value:
            if self.events[-1][0] == self.t:
                self.events[-1][1] = value
            else:
                self.events.append([self.t, value])

    def wait(self, amount=None):
        self.t += self.half if amount is None else amount

    def start(self):
        if self.scl == 0:
            self.wait(50_000)
            self.set(sda=1)
            self.wait(self.half - 50_000)
            self.set(scl=1)
            self.wait()
        else:
            assert self.sda == 1
        self.set(sda=0)
        self.wait()
        self.set(scl=0)

    def bit(self, value):
        assert self.scl == 0
        self.wait(50_000)
        self.set(sda=value)
        self.wait(self.half - 50_000)
        self.set(scl=1)
        self.wait()
        self.set(scl=0)

    def byte(self, value, ack=0):
        for shift in range(7, -1, -1):
            self.bit((value >> shift) & 1)
        self.bit(ack)

    def stop(self):
        assert self.scl == 0
        self.wait(50_000)
        self.set(sda=0)
        self.wait(self.half - 50_000)
        self.set(scl=1)
        self.wait()
        self.set(sda=1)
        self.wait()

    def read(self, address, pointer, data):
        self.start()
        self.byte(address << 1)
        self.byte(pointer)
        self.start()
        self.byte((address << 1) | 1)
        self.byte(data[0], 0)
        self.byte(data[1], 1)
        self.stop()


def cases(plan):
    for prefix, recipe, half, phase, present in itertools.product(
            plan['prefixes'], plan['recipes'], plan['controller_half_period_ps'],
            plan['source_phase_ps'], plan['target_present']):
        yield dict(id=f"{recipe['id']}-{prefix}-h{half}-p{phase}-target{int(present)}",
                   prefix=prefix, recipe=recipe['id'], half_period_ps=half,
                   phase_ps=phase, target_present=present)


def generate(spec, recipe):
    bus = Bus(spec['half_period_ps'], spec['phase_ps'])
    address, pointer = recipe['address'], recipe['pointer']
    # These bytes deliberately resemble target-header bytes in the wrong frame.
    data = [address << 1, pointer]
    prefix = spec['prefix']
    if prefix == 'other_address':
        bus.read(address ^ 2, pointer, data)
    elif prefix == 'other_register':
        bus.read(address, pointer ^ 1, data)
    elif prefix == 'address_nack':
        bus.start(); bus.byte(address << 1, 1); bus.stop()
    elif prefix == 'pointer_nack':
        bus.start(); bus.byte(address << 1); bus.byte(pointer, 1); bus.stop()
    elif prefix == 'partial_stop':
        bus.start(); bus.byte(address << 1); bus.stop()
    elif prefix == 'restart_other_address':
        bus.start(); bus.byte(address << 1); bus.byte(pointer)
        bus.start(); bus.byte(((address ^ 2) << 1) | 1)
        bus.byte(data[0], 0); bus.byte(data[1], 1); bus.stop()
    else:
        assert prefix == 'none'
    if spec['target_present']:
        bus.wait(4 * bus.half)
        bus.read(address, pointer, [0, 0])
    bus.wait(10 * bus.half)
    return dict(spec=spec, events=bus.events, duration_ps=bus.t)
