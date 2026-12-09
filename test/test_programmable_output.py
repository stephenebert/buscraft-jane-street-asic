"""Independent pin-only checks for docs/programmable-io.md.

Reference interprets the written ISA; Pins models resolved external pads and
host transactions. Neither reads internal RTL signals. Protocol suites may use
Pins with model=False and attach an independent peer callback.
"""

import random

import cocotb
from cocotb.triggers import Timer

from tools.uart_program import uart_program


def reverse8(value):
    return int(f"{value:08b}"[::-1], 2)


class Reference:
    """Executable ISA contract, including watchdog priority and paused clocks."""

    def __init__(self, program):
        self.program = dict(enumerate(program)) if isinstance(program, list) else dict(program)
        self.reset()
        self.running = 1

    def reset(self):
        self.pc = self.tx = self.rx = self.count = self.wait = self.limit = 0
        self.output, self.direction = 1, 0
        self.running = self.paused = self.done = self.fault = 0

    def fail(self):
        self.direction = 0
        self.running = self.paused = self.done = self.limit = self.wait = 0
        self.fault = 1

    def step(self, inputs=15, host=None):
        if host in ("stop", "clear"):
            previous_output = self.output
            self.reset()
            if host == "stop":
                self.output = previous_output
            return
        if not self.running:
            return
        if self.limit == 1:
            self.fail()
            return
        if self.limit:
            self.limit -= 1
        if host == "resume":
            self.paused = 0
            return
        if isinstance(host, tuple):
            name, value = host
            setattr(self, name, value)
            return
        if self.paused:
            return
        if self.wait:
            self.wait -= 1
            return
        if not 0 <= self.pc < 64 or self.pc not in self.program:
            self.fail()
            return
        word = self.program[self.pc]
        op, arg = word >> 12, word & 0xFFF
        masks = (0, 15, 4095, 63, None, 15, 255, 63,
                 7, 7, 255, 15, 511, 0, 4095, 15)
        if op == 4:
            valid = arg <= 255 or arg in (0x100, 0x300)
        else:
            valid = not arg & ~masks[op]
        if not valid:
            self.fail()
            return
        next_pc = self.pc + 1
        if op == 0:
            self.running, self.done, self.direction, self.limit = 0, 1, 0, 0
        elif op == 1:
            self.output = arg
        elif op == 2:
            self.wait = arg
        elif op == 3:
            next_pc = arg
        elif op == 4:
            self.tx = self.rx if arg == 0x100 else reverse8(self.rx) if arg == 0x300 else arg
        elif op == 5:
            pin = arg & 3
            value = (self.tx & 1) ^ ((arg >> 3) & 1)
            name = "direction" if arg & 4 else "output"
            old = getattr(self, name)
            setattr(self, name, (old & ~(1 << pin)) | (value << pin))
            self.tx >>= 1
        elif op == 6:
            if not arg:
                self.fail()
                return
            self.count = arg
        elif op == 7:
            if not self.count:
                self.fail()
                return
            self.count -= 1
            if self.count:
                next_pc = arg
        elif op == 8:
            if ((inputs >> (arg & 3)) & 1) != ((arg >> 2) & 1):
                next_pc = self.pc
        elif op == 9:
            bit = (inputs >> (arg & 3)) & 1
            self.rx = ((self.rx >> 1) | (bit << 7)) if arg & 4 else ((self.rx << 1) | bit) & 255
        elif op == 10:
            if self.rx != arg:
                next_pc += 1
        elif op == 11:
            self.direction = arg
        elif op == 12:
            if ((inputs >> ((arg >> 6) & 3)) & 1) == ((arg >> 8) & 1):
                next_pc = arg & 63
        elif op == 13:
            self.paused = 1
        elif op == 14:
            self.limit = arg * 256
        else:
            pin, value = arg & 3, (arg >> 2) & 1
            name = "direction" if arg & 8 else "output"
            old = getattr(self, name)
            setattr(self, name, (old & ~(1 << pin)) | (value << pin))
        self.pc = next_pc


class Pins:
    """Reusable pin driver with optional independent external protocol peer.

    peer(pins) runs after every rising-edge result settles, including loader
    clocks; before_cycle(pins) runs before the next input sample. set_external
    drives selected pads. Undriven pads pull high; a low wins competing drives.
    input_override bypasses pad resolution for directed digital input tests.
    """

    def __init__(self, dut):
        self.dut, self.request, self.cycles = dut, 0, 0
        self.command_code = self.data = 0
        self.model = self.peer = self.before_cycle = None
        self.external_value, self.external_mask = 15, 0
        self.input_override = None
        self.input_pipe = [15, 15]
        self.sampled_pads = 15
        self.address, self.staged, self.expected_error = 0, None, 0
        self.snapshot, self.snapshot_valid, self.readback = 0, False, 0
        self.memory = {}
        self.reset_release_edges = 0
        dut.clk.value = 0
        dut.ui_in.value = 0
        dut.uio_in.value = 0xF0
        dut.rst_n.value = 0
        dut.ena.value = 1

    @staticmethod
    def _value(signal):
        value = signal.value
        if not value.is_resolvable:
            # Reset/output logic may be unset at simulation time zero only.
            if cocotb.utils.get_sim_time(unit="step") == 0:
                return 0
            raise AssertionError(f"Unknown value on {signal._name}: {value}")
        return int(value)

    @property
    def protocol_output(self):
        return (self._value(self.dut.uio_out) >> 4) & 15

    @property
    def direction(self):
        return (self._value(self.dut.uio_oe) >> 4) & 15

    def set_external(self, value, mask=15):
        assert 0 <= value < 16 and 0 <= mask < 16
        self.external_value, self.external_mask = value, mask

    def resolved_pins(self):
        if self.input_override is not None:
            return self.input_override & 15
        external_low = self.external_mask & ~self.external_value
        dut_low = self.direction & ~self.protocol_output
        return (~(external_low | dut_low)) & 15

    def _drive_inputs(self):
        self.dut.ui_in.value = self.data
        self.dut.uio_in.value = ((self.resolved_pins() << 4)
                                  | (self.command_code << 1) | self.request)

    def status(self):
        value = self._value(self.dut.uo_out)
        running, event = (value >> 4) & 1, (value >> 5) & 1
        return dict(ack=(self._value(self.dut.uio_out) >> 3) & 1,
                    running=running, event=event, paused=running & event,
                    done=(1 - running) & event, fault=(value >> 6) & 1,
                    error=(value >> 7) & 1, nibble=value & 15)

    def _clear_snapshot(self):
        self.snapshot, self.snapshot_valid, self.readback = 0, False, 0

    def _host_effect(self, old):
        """Predict host effects from pre-edge state, never from RTL internals."""
        command, data = self.command_code, self.data
        active = old["running"] and not old["paused"]
        effect = None
        reject = False
        if command == 0:
            reject = old["running"] or data >= 64
            if not reject:
                self.address, self.staged = data, None
        elif command == 1:
            reject = active
            if not reject:
                self.staged = data
        elif command == 2:
            reject = old["running"] or self.staged is None or self.address >= 64
            if not reject:
                self.memory[self.address] = (data << 8) | self.staged
                self.address, self.staged = self.address + 1, None
        elif data == 0:
            self.expected_error = 0
            self._clear_snapshot()
            effect = "stop"
        elif data == 1:
            reject = old["running"] or self.expected_error
            if not reject:
                self._clear_snapshot()
        elif data == 2:
            reject = old["running"]
            if not reject:
                self.memory.clear()
                self.address, self.staged, self.expected_error = 0, None, 0
                self._clear_snapshot()
                effect = "clear"
        elif data == 3:
            reject = active
            if not reject:
                self.snapshot = self.model.rx if self.model is not None else None
                self.snapshot_valid = True
                self.readback = None if self.snapshot is None else self.snapshot & 15
        elif data == 4:
            reject = active or not self.snapshot_valid
            if not reject:
                self.readback = None if self.snapshot is None else self.snapshot >> 4
        elif data == 5:
            reject = not old["paused"] or self.expected_error
            if not reject:
                self._clear_snapshot()
                effect = "resume"
        elif data in (6, 7, 8):
            reject = not old["paused"] or self.expected_error or self.staged is None
            if not reject:
                reject = (data == 7 and self.staged >= 64) or (data == 8 and self.staged == 0)
            if not reject:
                effect = ({6: "tx", 7: "pc", 8: "count"}[data], self.staged)
                self.staged = None
        else:
            reject = True
        if reject:
            self.expected_error = 1
        return effect

    def check_model(self):
        status = self.status()
        if self.model is not None:
            assert self.protocol_output == self.model.output, (
                self.cycles, self.model.pc, self.protocol_output, self.model.output)
            assert self.direction == self.model.direction, (
                self.cycles, self.model.pc, self.direction, self.model.direction)
            for field in ("running", "done", "paused", "fault"):
                assert status[field] == getattr(self.model, field), (self.cycles, field, status, vars(self.model))
        assert status["error"] == self.expected_error, (self.cycles, status, self.expected_error)
        if self.readback is not None:
            assert status["nibble"] == self.readback, (self.cycles, status, self.readback)

    async def cycle(self, count=1):
        for _ in range(count):
            if self.before_cycle is not None:
                self.before_cycle(self)
            self.dut.clk.value = 0
            self._drive_inputs()
            await Timer(25, unit="ns")
            old = self.status()
            self.sampled_pads = self.resolved_pins()
            synchronized = self.input_pipe[-1]
            raw_reset = not self._value(self.dut.rst_n)
            # Public contract: core is reset on the first two release edges.
            reset = raw_reset or self.reset_release_edges < 2
            self.reset_release_edges = (0 if raw_reset else
                                        min(2, self.reset_release_edges + 1))
            output_masked = (raw_reset or self.reset_release_edges < 2
                             or not self._value(self.dut.ena))
            enabled = self._value(self.dut.ena) and not reset
            self.input_pipe = [15, 15] if reset else [self.sampled_pads, self.input_pipe[0]]
            self.dut.clk.value = 1
            await Timer(25, unit="ns")
            self.cycles += 1
            if not enabled:
                if reset:
                    self.memory.clear()
                self.address, self.staged, self.expected_error = 0, None, 0
                self._clear_snapshot()
                if self.model is not None:
                    self.model.reset()
                if output_masked:
                    assert self._value(self.dut.uio_oe) == 0
                    assert self._value(self.dut.uio_out) == self._value(self.dut.uo_out) == 0
                else:
                    # At edge two, outputs expose the freshly reset idle state.
                    assert self._value(self.dut.uio_oe) == 8
                    assert self._value(self.dut.uio_out) == 0x10
                    assert self._value(self.dut.uo_out) == 0
            else:
                assert self._value(self.dut.uio_oe) & 15 == 8
                assert self._value(self.dut.uio_out) & 7 == 0
                effect = None
                if self.status()["ack"] != old["ack"]:
                    assert self.status()["ack"] == self.request
                    effect = self._host_effect(old)
                if self.model is not None:
                    self.model.step(synchronized, effect)
                self.check_model()
            if self.peer is not None:
                self.peer(self)
            self._drive_inputs()

    async def reset(self):
        self.model = self.peer = self.before_cycle = None
        self.request = self.command_code = self.data = 0
        self.dut.rst_n.value = 0
        self.dut.ena.value = 1
        await self.cycle(2)
        self.dut.rst_n.value = 1
        await self.cycle(3)
        assert self.status() == dict(ack=0, running=0, event=0, paused=0, done=0, fault=0, error=0, nibble=0)
        assert self.direction == 0 and self.protocol_output == 1

    async def command(self, command, data):
        assert 0 <= command < 4 and 0 <= data < 256
        self.command_code, self.data = command, data
        await self.cycle()  # Bundled data stable before toggling request.
        self.request ^= 1
        for edge in range(1, 9):
            await self.cycle()
            if self.status()["ack"] == self.request:
                return edge
        raise AssertionError("loader did not acknowledge a held request")

    async def load(self, program):
        if isinstance(program, list):
            await self.command(0, 0)
            for word in program:
                await self.command(1, word & 255)
                await self.command(2, word >> 8)
        else:
            for address, word in sorted(program.items()):
                await self.command(0, address)
                await self.command(1, word & 255)
                await self.command(2, word >> 8)
        assert not self.status()["error"]

    async def start(self, program=None, model=True):
        self.model = None
        await self.command(3, 1)
        assert self.status()["running"] == 1
        assert not any(self.status()[x] for x in ("done", "paused", "fault", "error"))
        assert self.protocol_output == 1 and self.direction == 0
        if model:
            self.model = Reference(self.memory if program is None else program)

    async def advance_to_pause(self, limit=10000):
        for _ in range(limit):
            if self.status()["paused"]:
                return
            assert self.status()["running"], self.status()
            await self.cycle()
        raise AssertionError("program did not pause")

    async def wait_event(self, limit=100000):
        for _ in range(limit):
            if self.status()["event"] or self.status()["fault"]:
                return self.status()
            await self.cycle()
        raise AssertionError("program did not produce an event")

    async def read_rx(self):
        await self.command(3, 3)
        low = self.status()["nibble"]
        await self.command(3, 4)
        assert not self.status()["error"]
        return low | (self.status()["nibble"] << 4)

    async def finish(self, limit=100000):
        waveform = []
        for _ in range(limit):
            await self.cycle()
            waveform.append(self.resolved_pins() & 1)
            if not self.status()["running"]:
                await self.cycle(3)
                self.model = None
                return waveform
        raise AssertionError("program did not terminate within the test bound")

    async def execute(self, program, limit=100000):
        await self.reset()
        await self.load(program)
        await self.start(program)
        return await self.finish(limit)


def check_uart(waveform, payload, period):
    """Expected wire levels from UART framing, independent of instruction ISA."""
    last_start = 4 + (len(payload) - 1) * (10 * period + 2)
    assert len(waveform) == last_start + 10 * period
    for tick, actual in enumerate(waveform, 1):
        expected = 1
        for index, byte in enumerate(payload):
            start = 4 + index * (10 * period + 2)
            if start <= tick < start + 9 * period:
                bit = (tick - start) // period
                expected = 0 if bit == 0 else (byte >> (bit - 1)) & 1
                break
        assert actual == expected, (payload, period, tick, actual, expected)


@cocotb.test()
async def uart_bytes_and_exact_spacing(dut):
    pins = Pins(dut)
    for byte in range(256):
        check_uart(await pins.execute(uart_program([byte], 3)), [byte], 3)
    for payload, period in [([0x55], 4097), ([0xA5], 174),
                            ([0, 255, 0xA5, 0x5A, 0x81, 0x42], 3),
                            ([0x12, 0x34, 0x56], 17)]:
        check_uart(await pins.execute(uart_program(payload, period)), payload, period)
    assert pins.direction == 0  # HALT releases the pin; pull-up keeps idle high.


@cocotb.test()
async def general_instructions_and_fetch_boundaries(dut):
    pins = Pins(dut)
    for mode in range(4):
        for target in range(4):
            # Nine shifts check zero fill, inversion and preservation of peers.
            operand = target | (4 if mode & 1 else 0) | (8 if mode & 2 else 0)
            await pins.execute([0x100A, 0xB005, 0x4096, 0x6009,
                                0x5000 | operand, 0x2000, 0x7004, 0])
    for operand in range(16):
        await pins.execute([0x1005, 0xB00A, 0xF000 | operand, 0])
    for count in (1, 2, 255):
        await pins.execute([0x100F, 0x6000 | count, 0x1000, 0x2001, 0x7002, 0])
    await pins.execute([0x1000, 0x2FFF, 0x100F, 0])
    boundary_programs = [
        {0: 0x303F, 63: 0}, {0: 0x303F, 63: 0x100A},
        {0: 0x303F, 63: 0x2007}, {0: 0x303F, 63: 0x3001, 1: 0},
        {0: 0x6002, 1: 0x303F, 63: 0x7002, 2: 0},
        {0: 0x6001, 1: 0x303F, 63: 0x7002, 2: 0},
        {0: 0x303F, 63: 0xA001}, {0: 0x303E, 62: 0xA001},
        {0: 0x303F, 63: 0xC100, 1: 0},
        {0: 0x303F, 63: 0x8004},
        {0: 0x3002, 2: 0x1000}, {0: 0x3002},
    ]
    # JPIN at 63 jumps back to word zero; use a destination HALT instead.
    boundary_programs[8] = {0: 0x303F, 63: 0xC101, 1: 0}
    for program in boundary_programs:
        await pins.execute(program)
    malformed = [0x0001, 0x1010, 0x3040, 0x4101, 0x4200, 0x4301,
                 0x4400, 0x5010, 0x6100, 0x7040, 0x8008, 0x9008,
                 0xA100, 0xB010, 0xC200, 0xD001, 0xF010, 0x6000, 0x7000]
    for word in malformed:
        await pins.execute([0x1000, 0xB00F, word, 0])
        assert pins.status()["fault"] and pins.direction == 0 and pins.protocol_output == 0


@cocotb.test()
async def input_pipeline_receive_branches_and_copy(dut):
    pins = Pins(dut)
    for pin in range(4):
        for level in (0, 1):
            pins.input_override = 15 ^ (level << pin)
            program = [0x8000 | pin | (level << 2), 0x100A, 0]
            await pins.reset()
            await pins.load(program)
            await pins.start(program)
            await pins.cycle(6)
            assert pins.model.pc == 0 and pins.protocol_output == 1
            pins.input_override = (pins.input_override & ~(1 << pin)) | (level << pin)
            await pins.cycle(2)
            assert pins.model.pc == 0  # Old stage two is still the prior level.
            await pins.cycle()
            assert pins.model.pc == 1
            await pins.finish()
    rng = random.Random(0xA11CE)
    for right in (0, 1):
        for pin in range(4):
            byte = rng.randrange(256)
            program = [0xD000] + [0x9000 | pin | (right << 2), 0xD000] * 8 + [
                0x4100, 0xB001, 0x6008, 0x5000, 0x7014,
                0x4300, 0x6008, 0x5000, 0x7018, 0]
            await pins.reset()
            await pins.load(program)
            await pins.start(program)
            order = [(byte >> i) & 1 for i in (range(8) if right else range(7, -1, -1))]
            await pins.advance_to_pause()
            for bit in order:
                pins.input_override = (bit << pin) | (15 & ~(1 << pin))
                await pins.cycle(3)
                await pins.command(3, 5)
                await pins.advance_to_pause()
            assert await pins.read_rx() == byte
            # Copy directions are checked by Reference on every emitted output.
            await pins.command(3, 5)
            await pins.finish()
    # Compare and JPIN outcomes with RX reset to zero; traps make wrong paths visible.
    for equal in (True, False):
        program = [0xA000 if equal else 0xA001, 0x3003, 0x3004,
                   0x1003, 0x100C, 0]
        await pins.execute(program)
    for pin in range(4):
        for level in (0, 1):
            pins.input_override = level << pin
            await pins.execute([0xC000 | (pin << 6) | (level << 8) | 3,
                                0x0001, 0x0001, 0])
            await pins.execute([0xC000 | (pin << 6) | ((1 - level) << 8) | 3,
                                0, 0x0001, 0x0001])
    # PAUSE at final word retires, then faults only after explicit resume.
    await pins.reset()
    await pins.load({0: 0x303F, 63: 0xD000})
    await pins.start()
    await pins.advance_to_pause()
    await pins.cycle(4)
    assert pins.status()["paused"] and not pins.status()["fault"]
    await pins.command(3, 5)
    await pins.finish()
    assert pins.status()["fault"]


@cocotb.test()
async def pause_snapshot_host_registers_and_pin_isolation(dut):
    pins = Pins(dut)
    pins.input_override = 15
    program = [0x1000, 0xB00F, 0x9000, 0x9004, 0xD000, 0x0001,
               0x5002, 0x7006, 0xD000, 0]
    await pins.reset()
    await pins.load(program)
    await pins.start(program)
    await pins.advance_to_pause()
    initial = (pins.protocol_output, pins.direction)
    assert await pins.read_rx() == 0x80
    await pins.command(3, 3)
    assert pins.status()["nibble"] == 0
    for command, value in ((6, 0xA5), (7, 6), (8, 8)):
        await pins.command(1, value)
        await pins.command(3, command)
        assert pins.status()["paused"]
        assert (pins.protocol_output, pins.direction) == initial
        assert not pins.status()["error"]
    await pins.command(3, 4)
    assert pins.status()["nibble"] == 8  # Register writes preserve the snapshot.
    await pins.command(3, 5)
    assert pins.status()["nibble"] == 0
    await pins.advance_to_pause()
    assert pins.model.count == 0 and pins.model.tx == 0
    await pins.command(3, 5)
    await pins.finish()
    assert pins.direction == 0
    # START clears the previous captured value and snapshot without disturbing pads.
    await pins.start(program)
    await pins.command(3, 0)
    assert pins.status()["nibble"] == 0 and pins.direction == 0


@cocotb.test()
async def watchdog_wait_pause_refresh_disarm_and_priority(dut):
    pins = Pins(dut)
    pins.input_override = 0
    for blocked in (0x2FFF, 0x8004, 0xD000, 0x3003):
        program = [0x1000, 0xE001, 0xB00F, blocked, 0x3003]
        await pins.reset()
        await pins.load(program)
        await pins.start(program)
        await pins.cycle(2)  # LIMIT now loaded, no elapsed watchdog clocks yet.
        assert pins.model.limit == 256
        await pins.cycle(255)
        assert pins.status()["running"] and pins.direction == 15
        await pins.cycle()
        assert pins.status()["fault"] and pins.direction == 0
        assert pins.protocol_output == 0  # Expiry releases enables without changing data.
    # A disarm and replacement take effect only if they retire before expiration.
    await pins.execute([0xE001, 0x200A, 0xE000, 0x2200, 0])
    assert pins.status()["done"]
    await pins.execute([0xE001, 0x20F0, 0xE001, 0x20F0, 0])
    assert pins.status()["done"]
    await pins.reset()
    await pins.load([0xEFFF, 0xD000, 0])
    await pins.start()
    await pins.advance_to_pause()
    assert pins.model.limit == 4095 * 256 - 1
    await pins.command(3, 0)
    # Align accepted RESUME with expiry. Watchdog wins and output stays released.
    await pins.reset()
    latency = await pins.command(3, 0)
    await pins.load([0xE001, 0x1000, 0xB00F, 0xD000, 0])
    await pins.start()
    await pins.advance_to_pause()
    await pins.cycle(pins.model.limit - (latency + 1))
    await pins.command(3, 5)
    assert pins.status()["fault"] and not pins.status()["running"] and pins.direction == 0
    # At the same boundary STOP clears status and wins over watchdog fault.
    await pins.reset()
    await pins.load([0xE001, 0x1000, 0xB00F, 0xD000, 0])
    await pins.start()
    await pins.advance_to_pause()
    await pins.cycle(pins.model.limit - (latency + 1))
    await pins.command(3, 0)
    assert not pins.status()["fault"] and pins.direction == 0
    # Host staging and paused register writes consume watchdog time, not refresh it.
    await pins.reset()
    await pins.load([0xE001, 0xD000, 0])
    await pins.start()
    await pins.advance_to_pause()
    before = pins.model.limit
    cycles = pins.cycles
    await pins.command(1, 0x5A)
    await pins.command(3, 6)
    assert pins.model.limit == before - (pins.cycles - cycles)
    await pins.cycle(pins.model.limit)
    assert pins.status()["fault"]


@cocotb.test()
async def loader_rejections_staging_and_memory_integrity(dut):
    pins = Pins(dut)
    program = [0x1005, 0x2002, 0x100A, 0x3000]
    await pins.reset()
    await pins.load(program)
    await pins.command(0, 20)
    await pins.command(1, 0)
    await pins.start(program)
    for command, data in [(0, 30), (1, 255), (2, 255), (3, 2),
                          (3, 1), (3, 3), (3, 4), (3, 5), (3, 6), (3, 7), (3, 8)]:
        await pins.command(command, data)
        assert pins.status()["error"] and pins.status()["running"]
    await pins.command(3, 0)
    # Rejected commands neither consumed staging nor changed the address.
    await pins.command(2, 0x10)
    await pins.command(1, 0)
    await pins.command(2, 0)
    await pins.command(0, 0)
    await pins.command(1, 20)
    await pins.command(2, 0x30)
    await pins.start({0: 0x3014, 20: 0x1000, 21: 0})
    await pins.finish()
    assert pins.protocol_output == 0
    for command, data in [(0, 64), (0, 255), (2, 0), (3, 4),
                          (3, 5), (3, 6), (3, 7), (3, 8), (3, 255)]:
        await pins.reset()
        await pins.load([0x100A, 0])
        await pins.command(command, data)
        assert pins.status()["error"]
        await pins.command(3, 1)
        assert not pins.status()["running"]
        await pins.command(3, 0)
        await pins.start()
        await pins.finish()
    # While paused: memory/address/CLEAR still reject; staging and snapshots work.
    for command, data in [(0, 12), (2, 0), (3, 2), (3, 1), (3, 6), (3, 7), (3, 8)]:
        await pins.reset()
        await pins.load([0x1000, 0xB00F, 0xD000, 0])
        await pins.start()
        await pins.advance_to_pause()
        await pins.command(command, data)
        assert pins.status()["error"] and pins.status()["paused"] and pins.direction == 15
        await pins.command(3, 5)
        assert pins.status()["paused"]  # Sticky loader error blocks resume.
        await pins.command(3, 0)
        assert pins.direction == 0 and not pins.status()["error"]
    for control, invalid in ((7, 64), (7, 255), (8, 0)):
        await pins.reset()
        await pins.load([0xD000, 0])
        await pins.start()
        await pins.advance_to_pause()
        await pins.command(1, invalid)
        await pins.command(3, control)
        assert pins.status()["error"] and pins.staged == invalid
        await pins.command(3, 0)
    await pins.reset()
    await pins.load({0: 0x303F, 63: 0})
    await pins.command(1, 5)
    await pins.command(2, 0x10)
    assert pins.status()["error"]
    await pins.command(3, 0)
    await pins.start({0: 0x303F, 63: 0})
    await pins.finish()
    assert pins.status()["done"]
    await pins.command(0, 1)
    await pins.command(1, 10)
    await pins.command(0, 2)
    await pins.command(2, 0x10)
    assert pins.status()["error"]  # Address change discarded staged byte.


@cocotb.test()
async def reset_disable_clear_stop_and_pending_priority(dut):
    pins = Pins(dut)
    # Active open-drain STOP releases through OE only. Trap faults do the same.
    for stopped_by_host in (True, False):
        program = [0x1000, 0xB003, 0x3002 if stopped_by_host else 0x0001]
        await pins.reset()
        await pins.load(program)
        await pins.start(program)
        await pins.cycle(2)
        assert pins.protocol_output == 0 and pins.direction == 3
        assert pins.resolved_pins() == 12
        if stopped_by_host:
            await pins.command(3, 0)
        else:
            await pins.finish()
        assert pins.direction == 0 and pins.protocol_output == 0
        assert pins.resolved_pins() == 15
        assert pins.status()["fault"] == (not stopped_by_host)
    await pins.reset()
    await pins.start({})
    await pins.finish()
    assert pins.status()["fault"]
    await pins.load([0x1002, 0])
    await pins.start()
    await pins.finish()
    assert pins.status()["done"]
    pins.request = 0
    dut.ena.value = 0
    await pins.cycle(3)
    dut.ena.value = 1
    await pins.cycle(3)
    await pins.start([0x1002, 0])
    await pins.finish()
    await pins.command(3, 2)
    await pins.start({})
    await pins.finish()
    assert pins.status()["fault"]
    for reset_instead in (False, True):
        await pins.reset()
        await pins.load({63: 0})
        if reset_instead:
            await pins.reset()
        else:
            await pins.command(3, 2)
        await pins.load({0: 0x303F})
        await pins.start({0: 0x303F})
        await pins.finish()
        assert pins.status()["fault"]
    # External output masks act without a rising edge, including a held bus.
    for reset_instead in (False, True):
        await pins.reset()
        await pins.load([0x1000, 0xB00F, 0xD000, 0])
        await pins.start()
        await pins.advance_to_pause()
        assert pins.direction == 15
        (dut.rst_n if reset_instead else dut.ena).value = 0
        await Timer(1, unit="ns")
        assert int(dut.uio_oe.value) == int(dut.uio_out.value) == int(dut.uo_out.value) == 0
        pins.request = 0
        await pins.cycle(2)
        dut.rst_n.value = dut.ena.value = 1
        await pins.cycle(4)
        assert not any(pins.status()[x] for x in ("running", "event", "fault", "error"))
    await pins.reset()
    latency = await pins.command(3, 0)
    assert latency >= 2
    for terminal in (0, 0x0001):
        program = [0x2000] * latency + [terminal]
        await pins.reset()
        await pins.load(program)
        await pins.start(program)
        assert await pins.command(0, 10) == latency
        assert pins.status()["error"] and not pins.status()["running"]
        assert pins.status()["done"] == (terminal == 0)
        pins.model = None
    program = [0x2000] * latency + [0xB00F, 0]
    await pins.reset()
    await pins.load(program)
    await pins.start(program)
    await pins.command(3, 0)
    assert pins.direction == 0 and pins.protocol_output == 1
    # An acknowledged level is not a second request when bundled data changes.
    await pins.reset()
    await pins.load([0x1007, 0])
    await pins.start()
    pins.data = 2
    await pins.finish()
    await pins.cycle(latency + 2)
    assert pins.protocol_output == 7
    await pins.start()
    await pins.finish()
    # Cancel a pending COMMIT immediately before acceptance.
    for reset_instead in (False, True):
        await pins.reset()
        await pins.load([0])
        await pins.command(0, 0)
        await pins.command(1, 14)
        pins.command_code, pins.data = 2, 0x10
        await pins.cycle()
        pins.request ^= 1
        await pins.cycle(latency - 1)
        assert pins.status()["ack"] != pins.request
        pins.request = 0
        (dut.rst_n if reset_instead else dut.ena).value = 0
        await pins.cycle(2)
        dut.rst_n.value = dut.ena.value = 1
        await pins.cycle(latency + 1)
        await pins.start({} if reset_instead else [0])
        await pins.finish()
        assert pins.status()["fault"] == reset_instead
