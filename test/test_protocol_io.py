"""Protocol peers observe resolved pins, independently of the ISA interpreter.

These are digital simulations of downloadable programs and a declared debug
target. They do not establish behavior of a physical MCU or analog bus.
"""

import cocotb

from test_programmable_output import Pins
from tools.uart_program import uart_program
from tools.protocol_program import (
    uart_rx_program, spi_master_program, spi_target_program,
    i2c_write_program, i2c_read_program, breakpoint_swd_program,
)
from tools.protocol_host import ProtocolHost, DebugTransferError


async def boot(pins, words, peer=None):
    pins.peer = pins.before_cycle = None
    pins.input_override = None
    pins.set_external(15, 0)
    await pins.reset()
    pins.peer = peer
    await pins.load(words)
    await pins.start(words, model=False)


async def terminal(pins, limit=30000):
    for _ in range(limit):
        if pins.status()["event"] or pins.status()["fault"]:
            return pins.status()
        await pins.cycle()
    raise AssertionError("program exceeded its declared protocol test bound")


def output(pins):
    return (int(pins.dut.uio_out.value) >> 4) & 15


def enables(pins):
    return (int(pins.dut.uio_oe.value) >> 4) & 15


def require_open_drain(pins, mask=3):
    assert output(pins) & enables(pins) & mask == 0, "open drain drove high"


class SpiPeripheral:
    """Mode-zero responder; does not see program words or core registers."""

    def __init__(self, response):
        self.response = response
        self.last = 15
        self.received = []
        self.current = self.edges = 0

    def __call__(self, pins):
        now = pins.resolved_pins()
        cs, old_cs = (now >> 3) & 1, (self.last >> 3) & 1
        clk, old_clk = (now >> 2) & 1, (self.last >> 2) & 1
        if old_cs and not cs:
            self.current = self.edges = 0
        if not old_cs and not cs and not old_clk and clk:
            self.current = (self.current << 1) | (now & 1)
            self.edges += 1
        if not old_cs and cs:
            assert self.edges == 8
            self.received.append(self.current)
        index = self.edges if not clk else max(0, self.edges - 1)
        bit = (self.response >> (7 - min(index, 7))) & 1
        pins.set_external(bit << 1, 2 if not cs else 0)
        self.last = now


class I2cPeripheral:
    """One-byte I2C peripheral with ACK/NACK, read data and clock stretching."""

    def __init__(self, address=0x52, read_byte=0x96, nack_address=False,
                 nack_data=False, stretch=0):
        self.address, self.read_byte = address, read_byte
        self.nack_address, self.nack_data = nack_address, nack_data
        self.stretch = stretch
        self.last = 3
        self.mode = "idle"
        self.bits = self.value = self.bytes = 0
        self.sda_low = False
        self.stretch_left = 0
        self.stretched = 0
        self.ack_high = False
        self.read = False
        self.received = []
        self.master_acks = []
        self.starts = self.stops = 0
        self.rises = []

    def drive(self, pins):
        low = int(self.sda_low) | (2 if self.stretch_left else 0)
        pins.set_external(0, low)

    def __call__(self, pins):
        require_open_drain(pins)
        if self.stretch_left:
            self.stretch_left -= 1
        self.drive(pins)
        now = pins.resolved_pins() & 3
        sda, scl = now & 1, (now >> 1) & 1
        old_sda, old_scl = self.last & 1, (self.last >> 1) & 1
        if scl and old_scl and old_sda and not sda:
            self.mode = "receive"
            self.bits = self.value = self.bytes = 0
            self.starts += 1
        elif scl and old_scl and not old_sda and sda:
            self.mode = "idle"
            self.sda_low = False
            self.stops += 1
        elif not old_scl and scl:
            self.rises.append(pins.cycles)
            if self.mode == "receive":
                self.value = (self.value << 1) | sda
                self.bits += 1
                if self.bits == 8:
                    self.received.append(self.value)
                    if self.bytes == 0:
                        self.read = bool(self.value & 1)
                        self.accept = (self.value >> 1 == self.address and
                                       not self.nack_address)
                    else:
                        self.accept = not self.nack_data
                    self.bytes += 1
                    self.mode = "ack_pending"
            elif self.mode == "ack":
                self.ack_high = True
            elif self.mode == "transmit":
                self.bits += 1
            elif self.mode == "master_ack":
                self.master_acks.append(sda)
                self.mode = "wait_stop"
        elif old_scl and not scl:
            if self.mode == "ack_pending":
                self.sda_low = self.accept
                self.mode, self.ack_high = "ack", False
                if self.stretch and self.bytes == 1:
                    self.stretch_left = self.stretch
                    self.stretched += 1
            elif self.mode == "ack" and self.ack_high:
                self.sda_low = False
                self.bits = self.value = 0
                if not self.accept:
                    self.mode = "wait_stop"
                elif self.bytes == 1 and self.read:
                    self.mode = "transmit"
                    self.sda_low = not bool(self.read_byte & 128)
                else:
                    self.mode = "receive"
            elif self.mode == "transmit":
                if self.bits == 8:
                    self.sda_low = False
                    self.mode = "master_ack"
                else:
                    self.sda_low = not bool(self.read_byte & (128 >> self.bits))
        self.drive(pins)
        self.last = pins.resolved_pins() & 3


def check_i2c_standard_mode_timing(trace, core_period_ns=50):
    """Check selected UM10204 Rev.7 Table 11 digital timing limits.

    Trace entries are (core tick, resolved SDA/SCL). This checker knows no
    firmware addresses or peer state. Ideal digital edges do not establish
    rise/fall time, loading, voltage thresholds, or analog I2C compliance.
    """
    transitions = [(tick, old, new) for (_, old), (tick, new)
                   in zip(trace, trace[1:]) if old != new]
    starts = [tick for tick, old, new in transitions if old == 3 and new == 2]
    stops = [tick for tick, old, new in transitions if old == 2 and new == 3]
    assert len(starts) == len(stops) == 1, (starts, stops)
    start, stop = starts[0], stops[0]
    assert start < stop
    body = [(tick, old, new) for tick, old, new in transitions if start <= tick <= stop]
    falls = [tick for tick, old, new in body if old & 2 and not new & 2]
    rises = [tick for tick, old, new in body if not old & 2 and new & 2]
    # Address, its ACK, one data byte, its ACK/NACK, then STOP preparation.
    assert len(falls) == len(rises) == 19, (falls, rises)
    assert all(fall < rise for fall, rise in zip(falls, rises))
    low = [rise - fall for fall, rise in zip(falls, rises)]
    high = [fall - rise for fall, rise in zip(falls[1:], rises[:-1])]
    periods = [right - left for left, right in zip(rises, rises[1:])]
    setup = []
    last_sda_change = start
    for tick, old, new in body:
        if (old ^ new) & 1:
            last_sda_change = tick
            if old & 2 and new & 2:
                assert tick in (start, stop), "SDA changed during an SCL high phase"
        if not old & 2 and new & 2:
            setup.append(tick - last_sda_change)
    measured = {
        "low_min_ns": min(low) * core_period_ns,
        "high_min_ns": min(high) * core_period_ns,
        "period_min_ns": min(periods) * core_period_ns,
        "start_hold_ns": (falls[0] - start) * core_period_ns,
        "stop_setup_ns": (stop - rises[-1]) * core_period_ns,
        "data_setup_min_ns": min(setup) * core_period_ns,
    }
    required = dict(low_min_ns=4700, high_min_ns=4000, period_min_ns=10000,
                    start_hold_ns=4000, stop_setup_ns=4000, data_setup_min_ns=250)
    for name, minimum in required.items():
        assert measured[name] >= minimum, (name, measured[name], minimum)
    return measured


@cocotb.test()
async def uart_programs_obey_pin_framing(dut):
    pins = Pins(dut)
    for payload, period in (([0x00, 0xA5, 0xFF], 32), ([0x81], 174)):
        wave = []
        await boot(pins, uart_program(payload, period),
                   lambda p: wave.append(p.resolved_pins() & 1))
        assert not (await terminal(pins))["fault"]
        offset = 0
        for value in payload:
            start = next(i for i in range(max(1, offset), len(wave))
                         if wave[i - 1] and not wave[i])
            expected = [0] + [(value >> b) & 1 for b in range(8)] + [1]
            for bit, level in enumerate(expected):
                segment = wave[start + bit * period:start + (bit + 1) * period]
                assert len(segment) == period and segment == [level] * period, (
                    value, bit, segment)
            offset = start + 10 * period

    for period, value in ([(32, b) for b in (0x00, 0x96, 0xFF)] +
                          [(6, b) for b in range(256)]):
        await boot(pins, uart_rx_program(period))
        pins.set_external(1, 1)
        await pins.cycle(7)
        for bit in [0] + [(value >> b) & 1 for b in range(8)] + [1]:
            pins.set_external(bit, 1)
            await pins.cycle(period)
        status = await terminal(pins)
        assert status["paused"] and not status["fault"]
        assert await pins.read_rx() == value

    # A low stop bit must not be presented as a successfully received frame.
    await boot(pins, uart_rx_program(32))
    pins.set_external(1, 1)
    await pins.cycle(7)
    for bit in [0] + [(0x96 >> b) & 1 for b in range(8)] + [0]:
        pins.set_external(bit, 1)
        await pins.cycle(32)
    assert (await terminal(pins))["fault"]
    assert enables(pins) == 0

    # A pulse visible through the synchronizer but shorter than half a bit
    # fails the independent start-center check.
    await boot(pins, uart_rx_program(32))
    pins.set_external(1, 1)
    await pins.cycle(7)
    pins.set_external(0, 1)
    await pins.cycle(5)
    pins.set_external(1, 1)
    assert (await terminal(pins))["fault"]


@cocotb.test()
async def spi_full_duplex_and_dependent_response(dut):
    pins = Pins(dut)
    for half, tx, response in ((20, 0x00, 0xFF), (20, 0xA6, 0x39),
                               (20, 0xFF, 0x00), (6, 0xA6, 0x39)):
        peer = SpiPeripheral(response)
        await boot(pins, spi_master_program(tx, half_period=half), peer)
        status = await terminal(pins)
        assert status["paused"] and not status["fault"]
        assert peer.received == [tx]
        assert await pins.read_rx() == response

    for half, command in ((20, 0x96), (20, 0x00), (20, 0xFF), (12, 0xA6)):
        await boot(pins, spi_target_program())
        pins.set_external(8, 13)  # CS high, clock low; MISO is the target output.
        await pins.cycle(8)
        pins.set_external(0, 13)
        await pins.cycle(20)
        observed = []
        for byte in (command, 0x5A):
            result = 0
            for b in range(7, -1, -1):
                mosi = (byte >> b) & 1
                pins.set_external(mosi, 13)
                # Unequal low phases ensure the target follows SCLK, not elapsed time.
                await pins.cycle(half + (b % 3) * 7)
                # Mode zero samples at the edge, not after the target has had
                # an entire high phase to repair a late response.
                miso_at_edge = (pins.resolved_pins() >> 1) & 1
                pins.set_external(mosi | 4, 13)
                await pins.cycle(half)
                result = (result << 1) | miso_at_edge
            observed.append(result)
        pins.set_external(0, 13)
        await pins.cycle(20)
        pins.set_external(8, 13)
        status = await terminal(pins)
        assert status["paused"] and not status["fault"]
        assert observed[1] == command, (command, observed)


@cocotb.test()
async def i2c_ack_nack_read_and_stretch(dut):
    pins = Pins(dut)
    # Check the default programs at the declared 20 MHz core clock. Explicit
    # half-periods 4 and 20 below exercise the engine, not I2C timing compliance.
    for read, stretch in ((False, 0), (True, 0), (False, 250), (True, 250)):
        peer = I2cPeripheral(read_byte=0x96, stretch=stretch)
        trace = []

        def observe(p):
            peer(p)
            trace.append((p.cycles, p.resolved_pins() & 3))

        words = i2c_read_program(0x52) if read else i2c_write_program(0x52, 0xA6)
        await boot(pins, words, observe)
        status = await terminal(pins)
        assert status["paused"] and not status["fault"]
        if read:
            assert peer.received == [0xA5] and peer.master_acks == [1]
            assert await pins.read_rx() == 0x96
        else:
            assert peer.received == [0xA4, 0xA6]
        measured = check_i2c_standard_mode_timing(trace)
        dut._log.info("Default I2C %s, stretch=%d: %s", "read" if read else "write",
                      stretch, measured)
    for half, stretch in ((20, 0), (20, 95), (4, 0), (4, 95)):
        peer = I2cPeripheral(stretch=stretch)
        await boot(pins, i2c_write_program(0x52, 0xA6, half_period=half), peer)
        status = await terminal(pins)
        assert not status["fault"]
        assert peer.received == [0xA4, 0xA6]
        assert peer.starts == peer.stops == 1
        assert peer.stretched == bool(stretch)
        if stretch:
            assert max(b - a for a, b in zip(peer.rises, peer.rises[1:])) >= stretch
    for half, value in ((20, 0x00), (20, 0x96), (20, 0xFF), (4, 0x69)):
        peer = I2cPeripheral(read_byte=value, stretch=75)
        await boot(pins, i2c_read_program(0x52, half_period=half), peer)
        status = await terminal(pins)
        assert status["paused"] and not status["fault"]
        assert await pins.read_rx() == value
        assert peer.received == [0xA5]
        assert peer.master_acks == [1], "one-byte read must terminate with NACK"
        assert peer.stops == 1
    for kwargs, expected in ((dict(nack_address=True), [0xA4]),
                             (dict(nack_data=True), [0xA4, 0xA6])):
        peer = I2cPeripheral(**kwargs)
        await boot(pins, i2c_write_program(0x52, 0xA6), peer)
        assert (await terminal(pins))["fault"]
        assert peer.received == expected
        assert enables(pins) == 0


class DebugPeer:
    """Decode actual SWD edges into a small, explicitly declared DP/AP0 model.

    Memory requests do not execute instructions. DHCSR writes immediately
    update a modeled halt bit; there is no physical MCU or exact-halt claim.
    The peer does not see host commands, program words, or request arguments.
    """

    def __init__(self):
        self.bus_low = 0
        self.drive_bit = None
        self.last_clk = 1
        self.state = "reset"
        self.bits = []
        self.reset_ones = 0
        self.idle_left = 8
        self.ack = 1
        self.tar = self.csw = self.posted = self.power = self.select = 0
        self.halted = self.debug_enabled = False
        self.requests = []
        self.writes = []
        self.reads = []
        self.edges = 0
        self.wait_once = self.fault_once = self.parity_once = False
        self.hold_required = False
        self.forbid_hold = False
        self.hold_ticks = 0
        self.last_scl = 1
        self.i2c_rises = []
        self.i2c_falls = []
        self.first_hold = None

    def drive(self, pins):
        mask = self.bus_low | (4 if self.drive_bit is not None else 0)
        value = 4 if self.drive_bit else 0
        pins.set_external(value, mask)

    def memory_read(self):
        assert self.csw == 0x23000002, "fixture requires 32-bit nonincrementing AP accesses"
        if self.tar == 0xE000EDF0:
            return int(self.debug_enabled) | (int(self.halted) << 17)
        assert self.tar == 0x20000000, hex(self.tar)
        self.reads.append((self.tar, self.halted))
        return 0x51A7C0DE

    def read_request(self):
        ap, _, address = self.request
        if ap:
            assert self.select == 0
            old = self.posted
            if address == 12:
                self.posted = self.memory_read()
            elif address == 0:
                self.posted = self.csw
            elif address == 4:
                self.posted = self.tar
            else:
                raise AssertionError("unsupported AP fixture register")
            return old
        if address == 0:
            return 0x2BA01477
        if address == 4:
            return self.power | (0xA0000000 if self.power == 0x50000000 else 0)
        assert address == 12
        return self.posted

    def write_request(self, value):
        ap, _, address = self.request
        self.writes.append((ap, address, value))
        if not ap:
            if address == 4:
                self.power = value
            elif address == 8:
                self.select = value
            else:
                assert address == 0
            return
        assert self.select == 0
        if address == 0:
            self.csw = value
        elif address == 4:
            self.tar = value
        else:
            assert address == 12 and self.tar == 0xE000EDF0
            assert value >> 16 == 0xA05F
            self.debug_enabled = bool(value & 1)
            self.halted = bool(value & 2)

    def rising(self, pins, level, host_drives):
        self.edges += 1
        if self.state == "reset":
            assert host_drives and level == 1
            self.reset_ones += 1
            if self.reset_ones == 51:
                self.state = "activation_idle"
            return
        if self.state == "activation_idle":
            assert host_drives and level == 0
            self.idle_left -= 1
            if not self.idle_left:
                self.state = "request"
            return
        if self.state == "request":
            assert host_drives, "request bit must be driven by host"
            self.bits.append(level)
            if len(self.bits) == 8:
                b = self.bits
                assert (b[0], b[6], b[7]) == (1, 0, 1), b
                assert b[5] == sum(b[1:5]) % 2, "SWD request parity"
                self.request = (bool(b[1]), bool(b[2]), b[3] * 4 + b[4] * 8)
                self.requests.append(self.request)
                self.ack = 1
                if self.wait_once:
                    self.wait_once = False
                    self.ack = 2
                elif self.fault_once:
                    self.fault_once = False
                    self.ack = 4
                if self.ack == 1 and self.request[1]:
                    value = self.read_request()
                    self.response = [(value >> i) & 1 for i in range(32)]
                    parity = sum(self.response) % 2
                    if self.parity_once:
                        self.parity_once = False
                        parity ^= 1
                    self.response.append(parity)
                self.bits = []
                self.state = "turn_target"
        elif self.state == "turn_target":
            assert not host_drives and self.drive_bit is None
            self.state, self.index = "ack", 0
        elif self.state == "ack":
            assert not host_drives and self.drive_bit is not None
            self.index += 1
            if self.index == 3:
                if self.ack != 1:
                    self.state, self.after_turn = "turn_host", "request"
                elif self.request[1]:
                    self.state, self.index = "read", 0
                else:
                    self.state, self.after_turn = "turn_host", "write"
        elif self.state == "read":
            assert not host_drives and level == self.response[self.index]
            self.index += 1
            if self.index == 33:
                self.state, self.after_turn = "turn_host", "idle"
        elif self.state == "turn_host":
            assert not host_drives and self.drive_bit is None
            self.state = self.after_turn
        elif self.state == "write":
            assert host_drives and self.drive_bit is None
            self.bits.append(level)
            if len(self.bits) == 33:
                assert self.bits[-1] == sum(self.bits[:32]) % 2, "SWD data parity"
                self.write_request(sum(bit << i for i, bit in enumerate(self.bits[:32])))
                self.bits = []
                self.state = "idle"
        else:
            assert self.state == "idle" and host_drives and level == 0
            self.state = "request"

    def __call__(self, pins):
        require_open_drain(pins)
        if self.forbid_hold:
            assert not enables(pins) & 2, "SCL was held before the selected data boundary"
        if enables(pins) & 2 and self.first_hold is None:
            self.first_hold = pins.cycles
        if self.hold_required:
            assert enables(pins) & 2 and not pins.resolved_pins() & 2
            self.hold_ticks += 1
        now = pins.resolved_pins()
        scl = (now >> 1) & 1
        if not self.last_scl and scl:
            self.i2c_rises.append(pins.cycles)
        if self.last_scl and not scl:
            self.i2c_falls.append(pins.cycles)
        self.last_scl = scl
        clk = (now >> 3) & 1
        # An undriven pullup during reset is not a SWCLK edge.
        if enables(pins) & 8:
            if not self.last_clk and clk:
                self.rising(pins, (now >> 2) & 1, bool(enables(pins) & 4))
            if self.last_clk and not clk:
                if self.state == "ack":
                    self.drive_bit = (self.ack >> self.index) & 1
                elif self.state == "read":
                    self.drive_bit = self.response[self.index]
                else:
                    self.drive_bit = None
        self.last_clk = clk
        self.drive(pins)


async def send_i2c_boundary(pins, peer, host, address=0x52, data=(0xA6,),
                            expected_hold=True):
    """Legal uninterrupted address+W/ACK/data prefix, driven independently."""
    await host.staged(7, host.labels["monitor"])
    await pins.command(3, 5)
    peer.bus_low = 0
    await pins.cycle(12)
    peer.forbid_hold = True
    rise_count, fall_count = len(peer.i2c_rises), len(peer.i2c_falls)
    peer.bus_low = 1  # START: SDA low while SCL remains released.
    await pins.cycle(20)
    bits = [(address << 1 >> b) & 1 for b in range(7, -1, -1)]
    bits += [0]  # The declared downstream target acknowledges the address.
    for index, byte in enumerate(data):
        bits += [(byte >> b) & 1 for b in range(7, -1, -1)]
        if index + 1 < len(data):
            bits += [0]  # ACK for each preceding data byte.
    for bit in bits:
        peer.bus_low = 2 | (0 if bit else 1)
        await pins.cycle(20)
        assert pins.resolved_pins() & 2 == 0
        peer.bus_low &= 1
        await pins.cycle(20)
        assert pins.resolved_pins() & 2, "controller's released SCL did not physically rise"
    assert len(peer.i2c_rises) - rise_count == len(bits)
    assert len(peer.i2c_falls) - fall_count == len(bits)
    assert peer.first_hold is None
    peer.forbid_hold = not expected_hold
    peer.bus_low = 2
    await pins.cycle(20)
    assert len(peer.i2c_falls) - fall_count == len(bits) + 1
    if not expected_hold:
        assert pins.status()["fault"] and not enables(pins) & 2
        return
    await pins.advance_to_pause(100)
    assert enables(pins) & 2
    assert peer.first_hold is not None and peer.first_hold >= peer.i2c_falls[-1]
    # Releasing the controller's SCL cannot defeat the emulator's hold.
    peer.bus_low = 0
    await pins.cycle(8)
    assert pins.resolved_pins() & 2 == 0
    assert await pins.read_rx() == address << 1


@cocotb.test()
async def breakpoint_address_and_second_byte_boundary(dut):
    pins = Pins(dut)
    for configured, observed, payload in ((0x52, 0x53, (0xA6,)),
                                          (0x52, 0x52, (0x39, 0xA6))):
        program = breakpoint_swd_program(configured, data_bytes=len(payload), watchdog=16)
        peer = DebugPeer()
        await boot(pins, program.words, peer)
        await pins.advance_to_pause(20)
        host = ProtocolHost(pins, program.labels)
        await send_i2c_boundary(pins, peer, host, address=observed, data=payload,
                                expected_hold=configured == observed)


@cocotb.test()
async def host_loader_rejection_cannot_report_routine_success(dut):
    pins = Pins(dut)
    program = breakpoint_swd_program(0x52)
    await boot(pins, program.words)
    await pins.advance_to_pause(20)
    host = ProtocolHost(pins, program.labels)
    await pins.command(3, 255)
    assert pins.status()["error"]
    try:
        await host.routine("release_hold")
    except DebugTransferError as error:
        assert "loader" in str(error)
    else:
        raise AssertionError("a rejected RESUME was reported as a successful helper")


@cocotb.test()
async def swd_fault_ack_is_bounded_and_recoverable(dut):
    pins = Pins(dut)
    program = breakpoint_swd_program(0x52)
    peer = DebugPeer()
    await boot(pins, program.words, peer)
    await pins.advance_to_pause(20)
    host = ProtocolHost(pins, program.labels)
    await host.line_reset()
    peer.fault_once = True
    first_edge = peer.edges
    try:
        await host.transfer(False, True, 0)
    except DebugTransferError as error:
        assert "ACK 100" in str(error)
    else:
        raise AssertionError("FAULT acknowledgement was accepted")
    assert peer.edges - first_edge == 13, "FAULT must not invent a data phase"
    assert peer.state == "request" and peer.drive_bit is None
    # This fixture's injected FAULT is transient. Real sticky target faults
    # require target-specific ABORT/recovery, not blind retries.
    assert await host.transfer(False, True, 0) == 0x2BA01477


@cocotb.test()
async def transaction_breakpoint_swd_and_watchdog(dut):
    pins = Pins(dut)
    program = breakpoint_swd_program(0x52, watchdog=256)
    peer = DebugPeer()
    await boot(pins, program.words, peer)
    await pins.advance_to_pause(20)
    host = ProtocolHost(pins, program.labels)
    await host.prearm()
    prearm_edges, prearm_requests = peer.edges, len(peer.requests)
    assert not peer.halted
    await send_i2c_boundary(pins, peer, host)
    peer.hold_required = True
    peer.wait_once = True
    assert await host.halt_inspect_resume() == 0x51A7C0DE
    assert host.waits == 1
    assert not peer.halted and peer.reads == [(0x20000000, True)]
    assert peer.state == "request" and peer.drive_bit is None
    peer.hold_required = False
    peer.bus_low = 1  # Downstream data ACK is ready while SCL is still held.
    await host.routine("release_hold")
    assert not enables(pins) & 2 and pins.resolved_pins() & 3 == 2
    await pins.cycle(20)
    peer.bus_low = 3
    await pins.cycle(20)
    peer.bus_low = 1
    await pins.cycle(20)
    peer.bus_low = 0  # STOP after the resumed ACK.
    await pins.cycle(20)
    assert pins.resolved_pins() & 3 == 3
    dut._log.info("Pin-decoded SWD: prearm %d clocks/%d transfers; hold %d clocks/%d transfers; %d core hold ticks",
                  prearm_edges, prearm_requests, peer.edges - prearm_edges,
                  len(peer.requests) - prearm_requests, peer.hold_ticks)

    # A stopped host during a hold is released by the running core watchdog.
    # It does not imply an attached CPU resumes after a debug-link failure.
    program = breakpoint_swd_program(0x52, watchdog=8)
    peer = DebugPeer()
    await boot(pins, program.words, peer)
    await pins.advance_to_pause(20)
    host = ProtocolHost(pins, program.labels)
    await send_i2c_boundary(pins, peer, host)
    count = 0
    while not pins.status()["fault"] and count < 2049:
        require_open_drain(pins)
        await pins.cycle()
        count += 1
    assert pins.status()["fault"] and enables(pins) == 0
    assert pins.resolved_pins() & 3 == 3
    assert count < 2048, "watchdog must also count clocks before PAUSE"


@cocotb.test()
async def swd_bad_read_parity_does_not_return_data(dut):
    pins = Pins(dut)
    program = breakpoint_swd_program(0x52, watchdog=128)
    peer = DebugPeer()
    await boot(pins, program.words, peer)
    await pins.advance_to_pause(20)
    host = ProtocolHost(pins, program.labels)
    await host.prearm()
    await send_i2c_boundary(pins, peer, host)
    peer.parity_once = True
    try:
        await host.halt_inspect_resume()
    except DebugTransferError as error:
        assert "parity" in str(error)
    else:
        raise AssertionError("bad SWD parity was accepted")
    # Independent watchdog expiry releases the held bus, but cannot promise
    # CPU recovery: the modeled halt write already took effect.
    assert peer.halted
    for _ in range(128 * 256):
        if pins.status()["fault"]:
            break
        await pins.cycle()
    assert pins.status()["fault"] and enables(pins) == 0
    assert pins.resolved_pins() & 3 == 3 and peer.halted
