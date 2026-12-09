# SPDX-License-Identifier: Apache-2.0
"""Bounded BANK=0 MCP23017 and nonstretching I2C controller for Linux testing.

This is an ideal digital peripheral, not an electrical MCP23017 model. Reset
configuration starts with IODIR=0xffff and other implemented configuration zero.
Capture is explicitly seeded to zero (not claimed as a power-on capture value).
GPA0 is the only changing external input; all other external inputs are zero.
BANK=1 and SEQOP=1 are rejected rather than silently emulated incorrectly.
Interrupt capture/clear is per bank; reads commit their clear at the last data
bit's falling edge. The supported experiment uses input-change mode, GPA0,
active-low IRQ, and sequential register transfers. No driver identity or
expected-result value is passed to this model.
"""


class Controller:
    """Execute Linux I2C messages on digital wires, with repeated STARTs."""

    def __init__(self, messages, half_period_clocks=100):
        if not isinstance(messages, list) or not 1 <= len(messages) <= 8:
            raise ValueError("require one through eight I2C messages")
        if type(half_period_clocks) is not int or half_period_clocks < 26:
            raise ValueError("unsupported I2C half period")
        self.half = half_period_clocks
        self.actions, self.acks, self.read_data = [], [], []
        self.drive, self.index, self.remaining = 3, -1, 0
        self.kind = None
        self.started = self.done = False
        for index, msg in enumerate(messages):
            if type(msg.get("addr")) is not int or msg["addr"] != 0x20:
                raise ValueError("only address 0x20 is modeled")
            flags = msg.get("flags")
            # I2C_M_DMA_SAFE changes buffer ownership, not wire behavior.
            if type(flags) is not int or flags & ~0x201:
                raise ValueError("unsupported I2C flags")
            reading = bool(flags & 1)
            self.read_data.append([])
            if reading:
                length = msg.get("len")
                if type(length) is not int or not 1 <= length <= 32:
                    raise ValueError("unsupported read length")
            else:
                payload = msg.get("data")
                if not isinstance(payload, list) or not 1 <= len(payload) <= 32 or any(
                    type(value) is not int or not 0 <= value <= 255 for value in payload
                ):
                    raise ValueError("invalid write payload")
            self._add(1)  # release SDA with SCL low, including repeated START
            self._add(3)
            self._add(2)
            self._add(0)
            self._write((msg["addr"] << 1) | int(reading))
            if reading:
                for byte in range(length):
                    for bit in range(8):
                        self._add(1)
                        self._add(3, ("read", index, byte, bit))
                    ack = int(byte == length - 1)
                    self._add(ack)
                    self._add(ack | 2)
                    self._add(1)
            else:
                for value in payload:
                    self._write(value)
        self._add(0)
        self._add(2)
        self._add(3)

    def _add(self, drive, kind=None):
        self.actions.append((drive, self.half, kind))

    def _write(self, value):
        for bit in range(7, -1, -1):
            level = (value >> bit) & 1
            self._add(level)
            self._add(level | 2)
        self._add(1)
        self._add(3, ("ack",))
        self._add(1)

    def step(self, sda, scl):
        if self.done:
            return
        if self.started:
            if scl != (self.drive >> 1) & 1:
                raise AssertionError("peripheral unexpectedly changed SCL")
            self.remaining -= 1
            if self.remaining:
                return
            if self.kind and self.kind[0] == "ack":
                self.acks.append(sda)
                if sda:
                    raise AssertionError("unexpected peripheral NACK")
            elif self.kind and self.kind[0] == "read":
                _, index, byte, bit = self.kind
                if bit == 0:
                    self.read_data[index].append(0)
                self.read_data[index][byte] = self.read_data[index][byte] * 2 + sda
        self.started = True
        self.index += 1
        if self.index == len(self.actions):
            self.done = True
            return
        self.drive, self.remaining, self.kind = self.actions[self.index]


class Mcp23017:
    """Configuration-aware, pin-driven digital MCP subset for the real driver."""

    def __init__(self):
        self.regs = [0] * 0x16
        self.regs[0] = self.regs[1] = 255
        self.external = self.baseline = 0
        self.pending = [0, 0]
        self.capture = [0, 0]
        self.previous_sda = self.previous_scl = 1
        self.sda_low = False
        self.mode, self.purpose = "idle", "address"
        self.pointer = self.bits = self.value = 0
        self.ack_seen = False
        self.next_purpose = None
        self.tx_value = self.master_ack = 0
        self.events = []

    def state(self):
        return dict(registers=list(self.regs), external=self.external,
                    baseline=self.baseline, pending=list(self.pending),
                    capture=list(self.capture), pointer=self.pointer,
                    irq_low=self.irq_low)

    def _word(self, address):
        return self.regs[address] | self.regs[address + 1] << 8

    @property
    def gpio(self):
        directions = self._word(0)
        return ((self.external & directions) | (self._word(0x14) & ~directions)) & 0xffff

    @property
    def irq_low(self):
        # The parent input is INTA. MIRROR includes B when enabled; the actual
        # experiment enables only GPA0, so B remains a meaningful zero control.
        asserted = bool(self.pending[0] or (self.regs[0x0a] & 0x40 and self.pending[1]))
        if self.regs[0x0a] & 2 and not self.regs[0x0a] & 4:
            raise ValueError("active-high parent IRQ is outside this fixture")
        return asserted

    def _evaluate(self, t_ps, banks=(0, 1)):
        directions, enables = self._word(0), self._word(4)
        intcon, defval = self._word(8), self._word(6)
        compare = ((self.external ^ self.baseline) & ~intcon) | ((self.external ^ defval) & intcon)
        flags = compare & directions & enables
        logical_gpio = self.gpio ^ (self._word(2) & directions)
        for bank in banks:
            bits = flags >> (8 * bank) & 255
            if bits and not self.pending[bank]:
                self.pending[bank] = bits
                self.capture[bank] = logical_gpio >> (8 * bank) & 255
                self.events.append(dict(kind="interrupt", t_ps=t_ps, bank=bank,
                                        flags=bits, capture=self.capture[bank]))

    def input(self, value, t_ps):
        if value not in (0, 1):
            raise ValueError("GPA0 requires one digital bit")
        if value == self.external & 1:
            return
        self.external = (self.external & ~1) | value
        self.events.append(dict(kind="input", t_ps=t_ps, gpa0=value))
        self._evaluate(t_ps)

    def read(self, address, t_ps):
        if not 0 <= address < 0x16:
            raise ValueError("unsupported register address")
        if address in (0x0e, 0x0f):
            value = self.pending[address & 1]
        elif address in (0x10, 0x11):
            value = self.capture[address & 1]
        elif address in (0x12, 0x13):
            value = (self.gpio ^ (self._word(2) & self._word(0))) >> (8 * (address & 1)) & 255
        else:
            value = self.regs[address]
        self.events.append(dict(kind="read_byte", t_ps=t_ps, register=address,
                                value=value, pending=list(self.pending)))
        return value

    def write(self, address, value, t_ps):
        if not 0 <= address < 0x16 or not 0 <= value <= 255:
            raise ValueError("unsupported register write")
        if address in (0x0a, 0x0b):
            if value & 0xa0:
                raise ValueError("BANK=1 or SEQOP=1 is outside this model")
            if value & 2 and not value & 4:
                raise ValueError("active-high IRQ is outside this fixture")
            self.regs[0x0a] = self.regs[0x0b] = value & 0xfe
        elif address in (0x12, 0x13):
            self.regs[address + 2] = value  # GPIO writes update OLAT.
        elif address not in (0x0e, 0x0f, 0x10, 0x11):
            self.regs[address] = value
        self.events.append(dict(kind="register_write", t_ps=t_ps, register=address,
                                value=value))
        self._evaluate(t_ps)

    def end_read(self, address, t_ps):
        if address in (0x10, 0x11, 0x12, 0x13):
            bank = address & 1
            before = self.pending[bank]
            self.pending[bank] = 0
            mask = 255 << (8 * bank)
            self.baseline = (self.baseline & ~mask) | (self.external & mask)
            self.events.append(dict(kind="clear", t_ps=t_ps, register=address,
                                    bank=bank, before=before, after=0))
            # For DEFVAL comparison a continuing level can reassert. GPA0's
            # edge experiment uses INTCON=0, so a consumed event stays clear.
            self._evaluate(t_ps, banks=(bank,))

    def _increment(self):
        self.pointer = (self.pointer + 1) % 0x16

    def _receive(self, purpose):
        self.mode, self.purpose, self.bits, self.value = "rx", purpose, 0, 0
        self.sda_low = False

    def _begin_transmit(self, t_ps):
        self.tx_value = self.read(self.pointer, t_ps)
        self.bits, self.mode = 0, "tx"
        self.sda_low = not bool(self.tx_value & 0x80)

    def bus(self, sda, scl, t_ps):
        old_sda, old_scl = self.previous_sda, self.previous_scl
        self.previous_sda, self.previous_scl = sda, scl
        if old_scl and scl and old_sda != sda:
            if sda == 0:
                self.events.append(dict(kind="start", t_ps=t_ps))
                self._receive("address")
            else:
                self.events.append(dict(kind="stop", t_ps=t_ps))
                self.mode, self.sda_low = "idle", False
            return
        if not old_scl and scl:
            if self.mode == "rx":
                self.value = (self.value << 1) | sda
                self.bits += 1
                if self.bits == 8:
                    if self.purpose == "address":
                        if self.value not in (0x40, 0x41):
                            raise ValueError("unmodeled device address")
                        self.next_purpose = "pointer" if self.value == 0x40 else "transmit"
                    elif self.purpose == "pointer":
                        if self.value >= 0x16:
                            raise ValueError("unsupported pointer")
                        self.pointer, self.next_purpose = self.value, "data"
                    else:
                        self.write(self.pointer, self.value, t_ps)
                        self._increment()
                        self.next_purpose = "data"
                    self.events.append(dict(kind="write_byte", t_ps=t_ps,
                                            purpose=self.purpose, value=self.value))
                    self.mode = "rx_ack_setup"
            elif self.mode == "rx_ack":
                self.ack_seen = True
            elif self.mode == "tx":
                self.bits += 1
            elif self.mode == "tx_ack":
                self.master_ack, self.ack_seen = sda, True
        elif old_scl and not scl:
            if self.mode == "rx_ack_setup":
                self.sda_low, self.ack_seen, self.mode = True, False, "rx_ack"
            elif self.mode == "rx_ack" and self.ack_seen:
                self.sda_low = False
                if self.next_purpose == "transmit":
                    self._begin_transmit(t_ps)
                else:
                    self._receive(self.next_purpose)
            elif self.mode == "tx":
                if self.bits == 8:
                    self.end_read(self.pointer, t_ps)
                    self.sda_low, self.ack_seen, self.mode = False, False, "tx_ack"
                else:
                    self.sda_low = not bool((self.tx_value >> (7 - self.bits)) & 1)
            elif self.mode == "tx_ack" and self.ack_seen:
                self.sda_low = False
                if self.master_ack == 0:
                    self._increment()
                    self._begin_transmit(t_ps)
                else:
                    self.mode = "stop"

    def settled(self, sda, scl):
        self.previous_sda, self.previous_scl = sda, scl
