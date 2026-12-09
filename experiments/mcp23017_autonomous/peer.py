"""Bounded digital MCP23017 and ordinary I2C controller test peers.

These peers are simulation components, not fabricated logic. The target has
preconfigured GPA0 change detection, BANK=0, sequential two-byte reads and
active-low IRQ. Capture starts at an explicit arbitrary 0xA5 fixture value;
that is not a power-on-register claim. Only one rising GPIO event is used.
The target never drives SCL. No debugger callback or choice determines data.
"""


class Controller:
    """Fixed-cadence random read, address 0x20, two bytes, ACK then NACK."""

    def __init__(self, register, half_period_clocks):
        self.register, self.half = register, half_period_clocks
        self.actions, self.read_bits, self.read_bytes, self.acks = [], [], [], []
        self.drive, self.index, self.remaining = 3, -1, 0
        self.kind = None
        self.started = self.done = False
        self._add(3)
        self._add(2)  # START
        self._add(0)
        self._write(0x40)
        self._write(register)
        self._add(1)
        self._add(3)
        self._add(2)  # Repeated START
        self._add(0)
        self._write(0x41)
        for byte in range(2):
            for _ in range(8):
                self._add(1)
                self._add(3, "read")
            ack = int(byte == 1)
            self._add(ack)
            self._add(ack | 2)
            self._add(1)
        self._add(0)
        self._add(2)
        self._add(3)  # STOP

    def _add(self, drive, kind=None):
        self.actions.append((drive, self.half, kind))

    def _write(self, value):
        for bit in range(7, -1, -1):
            sda = (value >> bit) & 1
            self._add(sda)
            self._add(sda | 2)
        self._add(1)
        self._add(3, "ack")
        self._add(1)

    def step(self, sda, scl):
        if self.done:
            return
        if self.started:
            # There is deliberately no clock-stretch wait or extra byte hold.
            assert scl == ((self.drive >> 1) & 1), "unexpected SCL modification"
            self.remaining -= 1
            if self.remaining:
                return
            if self.kind == "ack":
                self.acks.append(sda)
                assert sda == 0, "target NACK"
            elif self.kind == "read":
                self.read_bits.append(sda)
                if len(self.read_bits) % 8 == 0:
                    value = 0
                    for bit in self.read_bits[-8:]:
                        value = (value << 1) | bit
                    self.read_bytes.append(value)
        self.started = True
        self.index += 1
        if self.index == len(self.actions):
            self.done = True
            return
        self.drive, self.remaining, self.kind = self.actions[self.index]


class Mcp23017:
    """Pin-level ideal digital target for the declared one-input read subset."""

    def __init__(self):
        self.gpio, self.capture, self.pending = 0, 0xA5, 0
        self.previous_input = 0
        self.previous_sda = self.previous_scl = 1
        self.sda_low = False
        self.mode, self.purpose = "idle", "address"
        self.pointer = 0
        self.bits = self.value = 0
        self.ack_seen = False
        self.next_purpose = None
        self.tx_value = self.master_ack = 0
        self.events = []

    @property
    def irq_low(self):
        return bool(self.pending)

    def input(self, value, t_ps):
        if value == self.previous_input:
            return
        assert value == 1 and self.previous_input == 0, "fixture allows one rising GPIO event"
        self.previous_input = self.gpio = value
        self.capture = value
        self.pending = 1
        self.events.append(dict(kind="input", t_ps=t_ps, gpio=value, capture=self.capture,
                                pending=self.pending))

    def _receive(self, purpose):
        self.mode, self.purpose, self.bits, self.value = "rx", purpose, 0, 0
        self.sda_low = False

    def _begin_transmit(self, t_ps):
        if self.pointer == 0x0E:
            self.tx_value = self.pending
        elif self.pointer == 0x10:
            self.tx_value = self.capture
        elif self.pointer == 0x12:
            self.tx_value = self.gpio
        elif self.pointer in (0x06, 0x07, 0x08, 0x09, 0x0F, 0x11, 0x13):
            self.tx_value = 0
        else:
            raise AssertionError("unsupported target register: %02x" % self.pointer)
        self.events.append(dict(kind="read_byte", t_ps=t_ps, register=self.pointer,
                                value=self.tx_value, pending=self.pending))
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
                        assert self.value in (0x40, 0x41), "unexpected address"
                        self.next_purpose = "pointer" if self.value == 0x40 else "transmit"
                    else:
                        self.pointer = self.value
                        self.next_purpose = "restart"
                    self.events.append(dict(kind="write_byte", t_ps=t_ps,
                                            purpose=self.purpose, value=self.value))
                    self.mode = "rx_ack_setup"
            elif self.mode == "rx_ack":
                self.ack_seen = True
            elif self.mode == "tx":
                self.bits += 1
            elif self.mode == "tx_ack":
                self.master_ack = sda
                self.ack_seen = True
        elif old_scl and not scl:
            if self.mode == "rx_ack_setup":
                self.sda_low, self.ack_seen, self.mode = True, False, "rx_ack"
            elif self.mode == "rx_ack" and self.ack_seen:
                self.sda_low = False
                if self.next_purpose == "transmit":
                    self._begin_transmit(t_ps)
                elif self.next_purpose == "pointer":
                    self._receive("pointer")
                else:
                    self.mode = "restart"
            elif self.mode == "tx":
                if self.bits == 8:
                    # Effect occurs at the terminal data-bit falling edge.
                    # Zero analog propagation delay is an explicit model limit.
                    if self.pointer in (0x10, 0x12):
                        before = self.pending
                        self.pending = 0
                        self.events.append(dict(kind="clear", t_ps=t_ps,
                                                register=self.pointer, before=before, after=0))
                    self.sda_low, self.ack_seen, self.mode = False, False, "tx_ack"
                else:
                    self.sda_low = not bool((self.tx_value >> (7 - self.bits)) & 1)
            elif self.mode == "tx_ack" and self.ack_seen:
                self.sda_low = False
                if self.master_ack == 0:
                    self.pointer += 1
                    self._begin_transmit(t_ps)
                else:
                    self.mode = "stop"

    def settled(self, sda, scl):
        # The target's own SDA transition happens during SCL-low. Preserve the
        # resolved state so it cannot be mistaken for a controller START later.
        self.previous_sda, self.previous_scl = sda, scl
