"""Shared cycle-level wire frontends for two device-behavior dispatchers.

These frontends have no device-register, conversion, queue, or producer logic.
They submit READ/WRITE/FINISH descriptors to the supplied engine and commit an
accepted descriptor at a declared wire boundary.  Both dispatchers receive
the same frontend implementation.  Inputs pass through two flops, with the
old second stage consumed at each step.  The engine advances before wire
actions, giving autonomous production/completion priority at a coincident
commit.  These are Python models, not synthesizable RTL.
"""

from experiments.device_behavior import READ, WRITE, FINISH


class I2CTarget:
    """Configured 16-bit-register frontend: SDA0, SCL1, active-low ALERT2.

    Address 0x48, pointers 0/1, and writable pointer1 are interface metadata.
    Reads prepare on address bit8 and commit at its ACK rise.  Writes prepare
    on the second data byte's bit8 and commit at its ACK rise.  Acceptance must
    be ready by the preceding falling edge.  The engine owns word values and
    side effects; this frontend only stores pointer and serialization state.
    """

    def __init__(self, engine, address=0x48, pointers=(0, 1), writable=(1,)):
        self.engine = engine
        self.address = address
        self.pointers = tuple(pointers)
        self.writable = tuple(writable)
        self.meta = self.sync = self.previous = 3
        self.tick = -1
        self.output = self.output_enable = 0
        self.pointer = 0
        self.state = "idle"
        self.events, self.errors = [], []
        self._sda_low = False
        self._byte = self._bits = 0
        self._kind = "address"
        self._ack = False
        self._engine_pending = False
        self._after_ack = "ignore"
        self._high = self._word = self._read_byte = self._send_bits = 0
        self._master_ack = False

    def _event(self, name, **values):
        entry = dict(tick=self.tick, event=name, **values)
        self.events.append(entry)
        return entry

    def _reject(self, reason, **values):
        self.errors.append(self._event("nack", reason=reason, **values))
        self._ack = False
        self._after_ack = "ignore"
        if self._engine_pending:
            self.engine.cancel()
            self._engine_pending = False

    def _receive(self, kind):
        self.state, self._kind = "receive", kind
        self._byte = self._bits = 0

    def _start(self):
        self._event("start", repeated=self.state != "idle")
        self.engine.cancel()
        self._engine_pending = False
        self._sda_low = False
        self._receive("address")

    def _stop(self):
        self._event("stop")
        self.engine.cancel()
        self._engine_pending = False
        self._sda_low = False
        self.state = "idle"

    def _prepare(self, event, address, value=0):
        self.engine.prepare(event, address, value)
        self._engine_pending = True
        self._event("prepare", kind=event, address=address, value=value)

    def _received(self):
        self._ack = True
        kind, value = self._kind, self._byte
        if kind == "address":
            self._event("address", address=value >> 1, reading=bool(value & 1))
            if value >> 1 != self.address:
                self._reject("address", value=value)
            elif value & 1:
                self._prepare(READ, self.pointer)
                self._after_ack = "send"
            else:
                self._after_ack = "pointer"
        elif kind == "pointer":
            if value not in self.pointers:
                self._reject("pointer", value=value)
            else:
                self.pointer = value
                self._event("pointer", value=value)
                self._after_ack = "word_high" if value in self.writable else "extra_write"
        elif kind == "word_high":
            self._high = value
            self._after_ack = "word_low"
        elif kind == "word_low":
            self._prepare(WRITE, self.pointer, (self._high << 8) | value)
            self._after_ack = "extra_write"
        else:
            self._reject("extra_write", address=self.pointer, value=value)
        self.state = "ack_prepare"

    def _send_first(self):
        self.state = "send"
        self._send_bits = 0
        self._sda_low = not bool(self._word & (1 << (15 - 8 * self._read_byte)))

    def _rising(self, sda):
        if self.state == "receive":
            self._byte = ((self._byte << 1) | sda) & 255
            self._bits += 1
            if self._bits == 8:
                self._received()
        elif self.state == "ack_rise":
            if self._engine_pending:
                if not self._ack:
                    raise AssertionError("rejected descriptor survived into commit")
                response = self.engine.commit()
                self._engine_pending = False
                self._event("commit", address=self.pointer, response=response,
                            reading=self._after_ack == "send")
                if self._after_ack == "send":
                    if type(response) is not int or not 0 <= response <= 65535:
                        raise AssertionError("read descriptor did not return a word")
                    self._word = response
            self.state = "ack_end"
        elif self.state == "send":
            self._send_bits += 1
        elif self.state == "master_ack":
            self._master_ack = sda == 0
            self._event("master_ack", byte=self._read_byte, ack=self._master_ack)
            if self._read_byte == 1 and self._master_ack:
                self.errors.append(self._event("unsupported_extension"))
            self.state = "master_ack_end"

    def _falling(self):
        if self.state == "ack_prepare":
            if self._engine_pending and not self.engine.ready:
                self._reject("dispatcher_deadline")
            elif self._engine_pending and not self.engine.accept:
                self._reject("descriptor_rejected")
            self._sda_low = self._ack
            self.state = "ack_rise"
        elif self.state == "ack_end":
            self._sda_low = False
            if not self._ack:
                self.state = "ignore"
            elif self._after_ack == "send":
                self._read_byte = 0
                self._send_first()
            else:
                self._receive(self._after_ack)
        elif self.state == "send":
            if self._send_bits == 8:
                self._sda_low = False
                self.state = "master_ack"
            else:
                bit = 15 - 8 * self._read_byte - self._send_bits
                self._sda_low = not bool(self._word & (1 << bit))
        elif self.state == "master_ack_end":
            self._sda_low = False
            if self._master_ack and self._read_byte == 0:
                self._read_byte = 1
                self._send_first()
            else:
                self.state = "ignore"

    def step(self, tick, raw):
        if type(tick) is not int or tick < 0 or (self.tick >= 0 and tick != self.tick + 1):
            raise ValueError("tick must advance by one core clock")
        if type(raw) is not int or not 0 <= raw <= 15:
            raise ValueError("raw must contain four resolved pin levels")
        self.tick = tick
        sampled = self.sync
        self.sync, self.meta = self.meta, raw
        self.engine.advance(tick)
        scl, old_scl = bool(sampled & 2), bool(self.previous & 2)
        sda, old_sda = int(bool(sampled & 1)), int(bool(self.previous & 1))
        if scl and old_scl and sda != old_sda:
            self._start() if sda == 0 else self._stop()
        elif scl and not old_scl:
            self._rising(sda)
        elif not scl and old_scl:
            self._falling()
        self.previous = sampled
        self.output_enable = int(self._sda_low) | (4 if self.engine.alert_level == 0 else 0)
        return self.output, self.output_enable


class SPITarget:
    """Mode0 command/read16 framing: MOSI0, SCK1, CS2, MISO3.

    Commands80/81 select register0/1.  The read prepares on command bit8's
    rise, commits at the next fall, and snapshots the complete response.
    FINISH prepares immediately after that commit and commits on data bit16's
    rise.  A CS abort cancels FINISH; the frontend has no queue/pop knowledge.
    Raw CS directly masks MISO enable while synchronized CS controls the FSM.
    """

    def __init__(self, engine):
        self.engine = engine
        self.meta = self.sync = self.previous = 4
        self.tick = -1
        self.output = self.output_enable = 0
        self._drive = False
        self.state = "idle"
        self.events, self.errors = [], []
        self._command = self._bits = self._word = self._data_bits = self._address = 0

    def _event(self, name, **values):
        event = dict(tick=self.tick, event=name, **values)
        self.events.append(event)
        return event

    def _start(self):
        self.engine.cancel()
        self._drive = False
        self._command = self._bits = self._data_bits = 0
        self.state = "command"
        self._event("select")

    def _release(self):
        self._event("deselect", partial=self.state not in ("idle", "complete", "ignore"),
                    data_bits=self._data_bits)
        self.engine.cancel()
        self._drive = False
        self.state = "idle"

    def _rising(self, mosi):
        if self.state == "command":
            self._command = ((self._command << 1) | mosi) & 255
            self._bits += 1
            if self._bits == 8:
                if self._command not in (0x80, 0x81):
                    self.state = "ignore"
                    self._event("ignored_command", value=self._command)
                else:
                    self._address = self._command & 1
                    self.engine.prepare(READ, self._address)
                    self._event("prepare", kind=READ, address=self._address)
                    self.state = "read_prepare"
        elif self.state == "send":
            self._data_bits += 1
            if self._data_bits == 16:
                if not self.engine.ready or not self.engine.accept:
                    raise AssertionError("FINISH descriptor missed final data edge")
                self.engine.commit()
                self._event("commit", kind=FINISH, address=self._address)
                self.state = "complete"

    def _falling(self):
        if self.state == "read_prepare":
            if not self.engine.ready or not self.engine.accept:
                self.errors.append(self._event("dispatcher_deadline_or_rejection"))
                self.engine.cancel()
                self.state = "ignore"
                return
            self._word = self.engine.commit()
            if type(self._word) is not int or not 0 <= self._word <= 65535:
                raise AssertionError("SPI read did not return a word")
            self._event("commit", kind=READ, address=self._address, response=self._word)
            self.engine.prepare(FINISH, self._address)
            self._event("prepare", kind=FINISH, address=self._address)
            self._data_bits = 0
            self.output = ((self._word >> 15) & 1) << 3
            self._drive = True
            self.state = "send"
        elif self.state == "send":
            self.output = ((self._word >> (15 - self._data_bits)) & 1) << 3
        elif self.state == "complete":
            self._drive = False

    def step(self, tick, raw):
        if type(tick) is not int or tick < 0 or (self.tick >= 0 and tick != self.tick + 1):
            raise ValueError("tick must advance by one core clock")
        if type(raw) is not int or not 0 <= raw <= 15:
            raise ValueError("raw must contain four resolved pin levels")
        self.tick = tick
        sampled = self.sync
        self.sync, self.meta = self.meta, raw
        self.engine.advance(tick)
        selected, previously_selected = not bool(sampled & 4), not bool(self.previous & 4)
        if not selected:
            if previously_selected:
                self._release()
        else:
            if not previously_selected:
                self._start()
            if sampled & 2 and not self.previous & 2:
                self._rising(sampled & 1)
            elif not sampled & 2 and self.previous & 2:
                self._falling()
        self.previous = sampled
        self.output_enable = 8 if self._drive and not raw & 4 else 0
        return self.output, self.output_enable
