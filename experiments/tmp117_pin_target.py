"""Conventional I2C front end for the restricted TMP117 experiment.

This deliberately ordinary state machine wraps ``tmp117_conventional.Sensor``;
it is a cycle-level comparator, not core microcode, synthesizable RTL, or a
complete TMP117 implementation.  Call ``step(tick, resolved_bus)`` on every
20 MHz core clock.  Bit 0 is SDA, bit 1 SCL, and bit 2 ALERT.  The returned mask
enables open-drain zero drivers; SCL is never driven.  Resolve the previous
mask with the controller's drivers and pull-ups before calling step().

Two input flops and consumption of the old synchronized value match the core
model.  Only address 0x48 and pointer registers 0/1 are supported.  Configuration
writes are two bytes, MSB first.  Reads snapshot a 16-bit word and clear ready
on the synchronized rising edge of the read-address ACK clock.  Configuration
writes commit on the corresponding second-data-byte ACK edge.  These edges
are declared emulator policy, not claims about internal TMP117 timing.

Pointer writes survive STOP, so either a repeated START or a later transaction
can read the selected register.  A first-byte NACK, STOP, or repeated START
aborts the remaining response, without undoing its earlier read-clear.  A
second-byte ACK requests an unsupported longer read; the target releases SDA.
Unsupported bytes are NACKed.  Configuration validity, including rejecting an
active one-shot retrigger, is latched on the eighth data rising edge, when the
byte becomes available.  A conversion completing before the following ACK
does not retroactively change that rejection.  Completion precedes every bus
action at the same core tick.  Initial state is a preconfigured shutdown test
fixture; no power-on defaults, EEPROM, analog conversion, continuous mode,
thermal alert, general-call behavior, clock stretching, or I2C timeout is
claimed.
"""

from experiments.tmp117_conventional import Sensor as Conventional


SDA = 1
SCL = 2
ALERT = 4


class Target:
    """Independent pin FSM with observable register commits and diagnostics."""

    def __init__(self, old=0x0C80, new=0x0C81, conversion_ticks=310000):
        if type(new) is not int or not 0 <= new <= 0xFFFF:
            raise ValueError("new must be an unsigned 16-bit temperature word")
        self.sensor = Conventional(old, conversion_ticks, "completion_first")
        self.new = new
        self.meta = self.sync = self.previous = SDA | SCL
        self.tick = -1
        self.output = 0
        self.output_enable = 0
        self.state = "idle"
        self.pointer = 0
        self.events = []
        self.read_events = []
        self.write_events = []
        self.errors = []
        self._sda_low = False
        self._byte = 0
        self._bits = 0
        self._receive_kind = "address"
        self._ack = False
        self._after_ack = "ignore"
        self._commit = None
        self._high_config = 0
        self._read_word = 0
        self._read_byte = 0
        self._send_bits = 0
        self._master_ack = False

    def _event(self, event, **fields):
        entry = {"tick": self.tick, "event": event, **fields}
        self.events.append(entry)
        return entry

    def _reject(self, reason, **fields):
        entry = self._event("nack", reason=reason, **fields)
        self.errors.append(entry)
        self._ack = False
        self._after_ack = "ignore"
        self._commit = None

    def _receive(self, kind):
        self.state = "receive"
        self._receive_kind = kind
        self._byte = 0
        self._bits = 0

    def _start(self):
        self._event("start", repeated=self.state != "idle")
        self._sda_low = False
        self._commit = None
        self._receive("address")

    def _stop(self):
        self._event("stop")
        self._sda_low = False
        self._commit = None
        self.state = "idle"

    def _received_byte(self):
        kind, value = self._receive_kind, self._byte
        self._ack = True
        self._commit = None
        if kind == "address":
            address, reading = value >> 1, bool(value & 1)
            self._event("address", address=address, reading=reading)
            if address != 0x48:
                self._reject("unsupported_address", address=address)
            elif reading:
                self._commit = ("read", self.pointer)
                self._after_ack = "send"
            else:
                self._after_ack = "pointer"
        elif kind == "pointer":
            if value not in (0, 1):
                self._reject("unsupported_pointer", value=value)
            else:
                self.pointer = value
                self._event("pointer", value=value)
                self._after_ack = "config_high" if value == 1 else "extra_write"
        elif kind == "config_high":
            self._high_config = value
            self._after_ack = "config_low"
        elif kind == "config_low":
            config = (self._high_config << 8) | value
            operation = ("write_config", config, self.new)
            # Reuse this comparator's register validation but not the parent's
            # controller or reference model.  Validation has no side effects.
            try:
                self.sensor._validate(self.tick, operation)
            except ValueError as error:
                self._reject("unsupported_configuration", value=config,
                             detail=str(error))
            else:
                self._commit = operation
                self._after_ack = "extra_write"
        else:
            self._reject("unsupported_extra_write", pointer=self.pointer,
                         value=value)
        self.state = "ack_prepare"

    def _commit_operation(self):
        if self._commit is None:
            return
        operation = self._commit
        self._commit = None
        if operation[0] == "read":
            self._read_word = self.sensor.process(self.tick, operation)
            entry = self._event("read", register=operation[1],
                                value=self._read_word)
            self.read_events.append(entry)
        else:
            self.sensor.process(self.tick, operation)
            entry = self._event("write_config", config=operation[1],
                                value=operation[1],
                                next_temperature=operation[2])
            self.write_events.append(entry)

    def _send_first_bit(self):
        self.state = "send"
        self._send_bits = 0
        self._sda_low = not bool(self._read_word & (1 << (15 - 8 * self._read_byte)))

    def _rising(self, sda):
        if self.state == "receive":
            self._byte = ((self._byte << 1) | sda) & 0xFF
            self._bits += 1
            if self._bits == 8:
                self._received_byte()
        elif self.state == "ack_rise":
            if self._ack:
                self._commit_operation()
            self.state = "ack_end"
        elif self.state == "send":
            self._send_bits += 1
        elif self.state == "master_ack":
            self._master_ack = sda == 0
            self._event("master_ack", byte_index=self._read_byte,
                        ack=self._master_ack)
            if self._read_byte == 1 and self._master_ack:
                self.errors.append(self._event("unsupported_read_extension"))
            self.state = "master_ack_end"

    def _falling(self):
        if self.state == "ack_prepare":
            self._sda_low = self._ack
            self.state = "ack_rise"
        elif self.state == "ack_end":
            self._sda_low = False
            if not self._ack or self._after_ack == "ignore":
                self.state = "ignore"
            elif self._after_ack == "send":
                self._read_byte = 0
                self._send_first_bit()
            else:
                self._receive(self._after_ack)
        elif self.state == "send":
            if self._send_bits == 8:
                self._sda_low = False
                self.state = "master_ack"
            else:
                bit = 15 - 8 * self._read_byte - self._send_bits
                self._sda_low = not bool(self._read_word & (1 << bit))
        elif self.state == "master_ack_end":
            self._sda_low = False
            if self._master_ack and self._read_byte == 0:
                self._read_byte = 1
                self._send_first_bit()
            else:
                self.state = "ignore"

    def step(self, tick, raw):
        """Consume the old synchronizer output and return this tick's OE mask.

        Ticks must be consecutive after the first call, whose tick may be zero
        or later.  Raw bus values are four-bit resolved levels; ALERT is ignored
        on input.  The sensor's abstract SCL marker remains high: its read and
        write API is called only at valid rising ACK edges, while this pin FSM
        alone owns the actual bus level and stalls.  Autonomous time advances
        on every call even if SCL remains low.
        """
        if type(tick) is not int or tick < 0 or (self.tick >= 0 and tick != self.tick + 1):
            raise ValueError("tick must be a nonnegative consecutive core clock")
        if type(raw) is not int or not 0 <= raw <= 15:
            raise ValueError("raw must be a four-bit resolved bus value")
        self.tick = tick
        sampled = self.sync
        self.sync, self.meta = self.meta, raw
        # Processing time before bus actions makes simultaneous completion/read
        # ordering explicit and guarantees progress during an indefinite stall.
        self.sensor.process(tick)
        scl = bool(sampled & SCL)
        old_scl = bool(self.previous & SCL)
        sda = int(bool(sampled & SDA))
        old_sda = int(bool(self.previous & SDA))
        if scl and old_scl and sda != old_sda:
            if sda == 0:
                self._start()
            else:
                self._stop()
        elif scl and not old_scl:
            self._rising(sda)
        elif not scl and old_scl:
            self._falling()
        self.previous = sampled
        self.output_enable = ((SDA if self._sda_low else 0)
                              | (ALERT if self.sensor.alert_level == 0 else 0))
        return self.output_enable
