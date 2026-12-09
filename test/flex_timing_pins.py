"""Independent public-port timing fixture for the explicit flex-v2 and flex-v3 profiles.

No ISA interpreter or production host adapter is used. One selected engine is
observed; the peer stays reset/undriven. Complete byte commands take three REQ
handshakes. status-select is set before START, so final fault/paused bits can
be observed without advancing the clock beyond the timing window.
"""
import json
import os
import cocotb
from cocotb.triggers import Timer


class FlexPins:
    def __init__(self, dut, engine=0, profile="flex-v2", pin_mapping=None, writable_mask=15):
        if type(engine) is not int or engine not in (0, 1):
            raise ValueError('invalid engine')
        if profile not in ("flex-v2", "flex-v3"):
            raise ValueError('invalid flex profile')
        self.profile = profile
        self.mapping = tuple(range(4 * engine, 4 * engine + 4)) if pin_mapping is None else tuple(pin_mapping)
        if (len(self.mapping) != 4 or len(set(self.mapping)) != 4 or
                any(type(pin) is not int or not 0 <= pin <= 7 for pin in self.mapping)):
            raise ValueError('timing fixture needs four distinct physical pins')
        if type(writable_mask) is not int or not 0 <= writable_mask <= 15:
            raise ValueError('invalid writable mask')
        if profile == 'flex-v2' and (self.mapping != tuple(range(4 * engine, 4 * engine + 4)) or writable_mask != 15):
            raise ValueError('flex-v2 has fixed pin banks and output permissions')
        self.writable_mask = writable_mask
        self.dut, self.engine, self.request = dut, engine, 0
        self.transport = self.nibble = 0
        self.external_value, self.external_mask = 15, 0
        self.status_selected = False
        dut.clk.value = 0
        dut.rst_n.value = 0
        dut.ena.value = 1
        dut.ui_in.value = engine << 3
        dut.uio_in.value = 255

    @staticmethod
    def _value(signal):
        if not signal.value.is_resolvable and cocotb.utils.get_sim_time(unit='step') == 0:
            return 0
        return int(signal.value)

    @property
    def protocol_output(self):
        return self._logical(self._value(self.dut.uio_out))

    @property
    def direction(self):
        physical = self._value(self.dut.uio_oe)
        assert physical & ~self._physical(self.writable_mask) == 0, 'unreserved physical pad unexpectedly driven'
        return self._logical(physical)

    def _logical(self, physical):
        return sum(((physical >> pin) & 1) << logical for logical, pin in enumerate(self.mapping))

    def _physical(self, logical):
        return sum(((logical >> bit) & 1) << pin for bit, pin in enumerate(self.mapping))

    def set_external(self, value, mask=15):
        assert 0 <= value <= 15 and 0 <= mask <= 15
        self.external_value, self.external_mask = value, mask

    def resolved_pins(self):
        return self._logical(self.resolved_physical())

    def resolved_physical(self):
        external_low = self._physical(self.external_mask & ~self.external_value)
        driven_low = self._value(self.dut.uio_oe) & ~self._value(self.dut.uio_out)
        return ~(external_low | driven_low) & 255

    def _drive_inputs(self):
        self.dut.ui_in.value = self.request | self.transport << 1 | self.engine << 3 | self.nibble << 4
        self.dut.uio_in.value = self.resolved_physical()

    def status(self):
        value = self._value(self.dut.uo_out)
        running, event, nibble = (value >> 5) & 1, (value >> 6) & 1, (value >> 1) & 15
        return dict(ack=value & 1, running=running, event=event,
                    paused=running & event, done=(1-running) & event,
                    fault=(nibble >> 2) & 1 if self.status_selected else 0,
                    error=(nibble >> 3) & 1 if self.status_selected else (value >> 7) & 1,
                    nibble=nibble)

    async def cycle(self, cycles=1):
        for _ in range(cycles):
            self.dut.clk.value = 0
            self._drive_inputs()
            await Timer(25, unit='ns')
            self.dut.clk.value = 1
            await Timer(25, unit='ns')
            assert self._value(self.dut.uio_oe) & ~self._physical(self.writable_mask) == 0, 'unreserved physical pad unexpectedly driven'
            self._drive_inputs()

    async def reset(self):
        self.request = self.transport = self.nibble = 0
        self.status_selected = False
        self.dut.rst_n.value = 0
        await self.cycle(2)
        self.dut.rst_n.value = 1
        await self.cycle(3)
        assert self._value(self.dut.uo_out) == 0
        assert self._value(self.dut.uio_oe) == 0

    async def exchange(self, transport, nibble):
        self.transport, self.nibble = transport, nibble
        await self.cycle()
        self.request ^= 1
        for _ in range(8):
            await self.cycle()
            if self.status()['ack'] == self.request:
                if transport == 3:
                    self.status_selected = bool(nibble)
                return
        raise AssertionError('candidate loader ACK timeout')

    async def command(self, command, data):
        await self.exchange(0, data & 15)
        await self.exchange(1, data >> 4)
        await self.exchange(2, command)

    async def load(self, program):
        assert 1 <= len(program) <= 128
        if self.profile == 'flex-v3':
            # Serialize through the one REQ state. Release the idle peer's reset
            # reservations, then stage/commit/read back the selected descriptor.
            selected = self.engine
            self.engine = 1 - selected
            await self.command(3, 0)
            await self.configure_pins(tuple(range(4 * self.engine, 4 * self.engine + 4)), 0)
            self.engine = selected
            await self.command(3, 0)
            await self.configure_pins(self.mapping, self.writable_mask)
        await self.command(3, 2)
        await self.command(0, 0)
        for word in program:
            await self.command(1, word & 255)
            await self.command(2, word >> 8)
        assert not self.status()['error']

    async def configure_pins(self, mapping, writable_mask):
        for logical, physical in enumerate(mapping):
            await self.command(1, physical | (((writable_mask >> logical) & 1) << 3))
            await self.command(3, 0x10 + logical)
        await self.command(3, 0x14)
        assert not self.status()['error'], 'route commit rejected'
        for logical, physical in enumerate(mapping):
            await self.exchange(3, logical + 2)
            assert self.status()['nibble'] == physical | (((writable_mask >> logical) & 1) << 3)
        await self.exchange(3, 0)

    async def start(self, program=None, model=False):
        assert not model, 'timing fixture has no instruction model'
        await self.exchange(3, 1)
        await self.command(3, 1)
        assert self.status()['running'] and not self.status()['event']
        assert self.direction == 0 and self.protocol_output == (1 & self.writable_mask)

    async def read_rx(self):
        await self.exchange(3, 0)
        await self.command(3, 3)
        low = self.status()['nibble']
        await self.command(3, 4)
        result = low | self.status()['nibble'] << 4
        await self.exchange(3, 1)
        assert not self.status()['error']
        return result


def timing_pins(dut):
    name = os.environ.get('TIMING_HARDWARE_PROFILE', 'legacy-v1')
    engine = int(os.environ.get('TIMING_ENGINE', '0'))
    if name in ('flex-v2', 'flex-v3'):
        mapping = json.loads(os.environ['TIMING_PIN_MAPPING']) if 'TIMING_PIN_MAPPING' in os.environ else None
        return FlexPins(dut, engine, name, mapping, int(os.environ.get('TIMING_WRITABLE_MASK', '15')))
    if name != 'legacy-v1' or engine != 0:
        raise ValueError('unsupported timing hardware profile/engine')
    from test_programmable_output import Pins
    return Pins(dut)


def program_capacity():
    name = os.environ.get('TIMING_HARDWARE_PROFILE', 'legacy-v1')
    if name not in ('legacy-v1', 'flex-v2', 'flex-v3'):
        raise ValueError('unknown timing hardware profile')
    return 64 if name == 'legacy-v1' else 128
