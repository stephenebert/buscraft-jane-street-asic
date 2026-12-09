"""Bounded EEPROM personalities and public-ISA frontend for the driver case.

The programmed target serves the declared one-byte write/random-read shapes.
Host framing assistance chooses its routines; only received bytes and observed
bus boundaries advance the device models. This is not a general I2C target.
"""

from dataclasses import dataclass
from typing import Optional, Tuple

from tools.protocol_program import (
    Assembler, count, direction, in_bit, limit, out, pause, set_pin, shift,
    trap, wait, wait_pin,
)


SDA, SCL = 0, 1
ADDRESS = 0x50
WRITE_CLOCKS = 40000
RESPONSE_GUARD_CLOCKS = 256
PERSONALITIES = ("instant", "busy")


def firmware():
    """A 58-word image; LIMIT1024 is armed once for the complete C invocation.

    start receives START and its address. receive starts from a held low clock.
    ack/nack complete a ninth clock and park with SCL low/SDA released.
    boundary recognizes only the declared repeated START, then holds before
    the next address. transmit takes bit-reversed TX and returns master ACK
    in RX bit0. final_stop observes the final STOP and parks with both released.
    ACK/data drive is stable at least six clocks before target SCL release.
    ACK SDA release waits at least seven clocks after the observed SCL fall;
    the transmit loop already delays its next SDA action by six clocks.
    """
    p = Assembler()
    p.emit(out(0), limit(1024))
    p.label("park")
    p.emit(pause())
    p.branch("jmp", "park")
    p.label("start")
    p.emit(wait_pin(SDA, 1), wait_pin(SCL, 1), wait_pin(SDA, 0))
    p.branch("jpin", "start_low", SCL, 1)
    p.branch("jmp", "start")
    p.label("start_low")
    p.emit(wait_pin(SCL, 0))
    p.label("receive")
    p.emit(count(8), set_pin(SCL, 0, enable=True))
    p.label("receive_bit")
    p.emit(wait_pin(SCL, 1), in_bit(SDA), wait_pin(SCL, 0))
    p.branch("loop", "receive_bit")
    p.emit(direction(2))
    p.branch("jmp", "park")
    p.label("ack")
    p.emit(direction(3))
    p.branch("jmp", "ack_settle")
    p.label("nack")
    p.emit(direction(2))
    p.label("ack_settle")
    p.emit(wait(4), set_pin(SCL, 0, enable=True), wait_pin(SCL, 1),
           wait_pin(SCL, 0), wait(2), direction(2))
    p.branch("jmp", "park")
    p.label("transmit")
    p.emit(count(8))
    p.label("transmit_bit")
    p.emit(shift(SDA, enable=True, invert=True), wait(4),
           set_pin(SCL, 0, enable=True), wait_pin(SCL, 1),
           wait_pin(SCL, 0), set_pin(SCL, 1, enable=True))
    p.branch("loop", "transmit_bit")
    p.emit(direction(2), set_pin(SCL, 0, enable=True), wait_pin(SCL, 1),
           in_bit(SDA), wait_pin(SCL, 0), direction(2))
    p.branch("jmp", "park")
    p.label("boundary")
    p.emit(direction(0), wait_pin(SDA, 1), wait_pin(SCL, 1), wait_pin(SDA, 0))
    p.branch("jpin", "boundary_low", SCL, 1)
    p.emit(trap())
    p.label("boundary_low")
    p.emit(wait_pin(SCL, 0), direction(2))
    p.branch("jmp", "park")
    p.label("final_stop")
    p.emit(direction(0), wait_pin(SDA, 0), wait_pin(SCL, 1), wait_pin(SDA, 1))
    p.branch("jpin", "park", SCL, 1)
    p.emit(trap())
    return p.finish()


def _byte(value):
    if type(value) is not int or not 0 <= value <= 255:
        raise ValueError("expected an integer byte")
    return value


def _cycle(value):
    if type(value) is not int or value < 0:
        raise ValueError("expected a nonnegative core cycle")
    return value


class SessionError(ValueError):
    pass


class StaleProposalError(SessionError):
    pass


@dataclass(frozen=True)
class ModelState:
    memory: Tuple[int, ...]
    pointer: int
    phase: str
    write_buffer: Optional[Tuple[int, int]]
    programming: bool
    busy_until: Optional[int]
    pending_write: Optional[Tuple[int, int]]


class EepromModel:
    """Sixteen bytes, one-byte pages, and a configurable programming delay.

    Parsing state is driven by observed requests. Response launch advances
    only the corresponding accepted transfer; a NACKed address accepts no
    offset/data. The busy timer's origin is the physical STOP timestamp.
    """

    def __init__(self, personality, initial=0x35, busy_forever=False):
        if personality not in PERSONALITIES:
            raise ValueError("unknown EEPROM personality")
        self.personality = personality
        self.memory = [_byte(initial)] * 16
        self.pointer = 0
        self.phase = "idle"
        self.write_buffer = self.pending_write = None
        self.programming = False
        self.busy_until = None
        self.busy_forever = bool(busy_forever)
        self.pending_kind = self.pending_byte = None

    def advance(self, cycle):
        if self.programming and self.busy_until is not None and cycle >= self.busy_until:
            address, value = self.pending_write
            self.memory[address] = value
            self.pending_write = None
            self.programming = False
            self.busy_until = None

    def start(self):
        if self.pending_kind is not None:
            raise SessionError("START arrived with an unlaunched response")
        self.phase = "address"

    def byte(self, value):
        if self.pending_kind is not None or self.phase not in ("address", "offset", "data"):
            raise SessionError("byte outside the supported EEPROM transfer shape")
        self.pending_kind, self.pending_byte = "ack", value

    def response(self, kind):
        if kind == "ack":
            if self.pending_kind != "ack":
                raise SessionError("no received byte awaits acknowledgment")
            if self.phase == "address":
                return int((self.pending_byte >> 1) != ADDRESS or self.programming)
            return 0
        if kind != "read" or self.phase != "read" or self.pending_kind is not None:
            raise SessionError("read response outside an accepted read address")
        return self.memory[self.pointer]

    def expiry(self, kind):
        if (kind == "ack" and self.phase == "address" and
                self.pending_byte >> 1 == ADDRESS and self.programming):
            return self.busy_until
        return None

    def launch(self, kind, value):
        if self.response(kind) != value:
            raise StaleProposalError("model response changed before launch")
        if kind == "read":
            self.phase = "master_ack"
            return
        byte = self.pending_byte
        if value:
            self.phase = "rejected"
        elif self.phase == "address":
            self.phase = "read" if byte & 1 else "offset"
        elif self.phase == "offset":
            if byte >= 16:
                raise SessionError("word address exceeds the declared sixteen bytes")
            self.pointer, self.phase = byte, "data"
        else:
            self.write_buffer = (self.pointer, byte)
            self.phase = "write_stop"
        self.pending_kind = self.pending_byte = None

    def master_ack(self, bit):
        if self.phase != "master_ack":
            raise SessionError("controller ACK outside a transmitted byte")
        self.pointer = (self.pointer + 1) & 15
        self.phase = "read" if bit == 0 else "read_stop"

    def stop(self, physical_cycle):
        if self.pending_kind is not None:
            raise SessionError("STOP arrived with an unlaunched response")
        if self.write_buffer is not None:
            if self.personality == "instant":
                address, value = self.write_buffer
                self.memory[address] = value
            else:
                if self.programming:
                    raise SessionError("accepted a write while programming")
                self.pending_write = self.write_buffer
                self.programming = True
                self.busy_until = None if self.busy_forever else physical_cycle + WRITE_CLOCKS
            self.write_buffer = None
        self.phase = "idle"

    def snapshot(self):
        return ModelState(tuple(self.memory), self.pointer, self.phase,
                          self.write_buffer, self.programming, self.busy_until,
                          self.pending_write)


@dataclass(frozen=True)
class InputEvent:
    index: int
    kind: str
    value: Optional[int]
    cycle: int
    source: str


@dataclass(frozen=True)
class Proposal:
    identifier: int
    revision: int
    event_index: int
    kind: str
    candidates: Tuple[Tuple[str, int], ...]
    cycle: int

    @property
    def divergent(self):
        return len({value for _, value in self.candidates}) > 1


@dataclass(frozen=True)
class Grant:
    identifier: int
    revision: int
    proposal_id: int
    kind: str
    value: int
    basis: str
    cycle: int
    expires_at: Optional[int]


class EepromSession:
    """Observe, compare, authorize and launch one response at a time.

    A singleton personality is the fixed-mode adapter: no comparison or
    selection is performed. Paired equal replies leave both models active.
    The first differing reply selects once; the retired model then freezes.
    Input history, proposals, grants and exposed snapshots are immutable.
    """

    def __init__(self, personalities=PERSONALITIES, busy_forever=False, initial=0x35):
        names = tuple(personalities)
        if not names or len(set(names)) != len(names) or any(
                name not in PERSONALITIES for name in names):
            raise ValueError("choose distinct supported personalities")
        self._models = {name: EepromModel(name, initial, busy_forever) for name in names}
        self._history = ()
        self._selected = None
        self._retired = ()
        self._cycle = self._revision = self._serial = 0
        self._proposal = self._grant = None
        self.first_reply_divergence = self.first_internal_divergence = None
        self.aborted = False
        self.abort_reason = None

    @property
    def history(self):
        return self._history

    @property
    def selected(self):
        return self._selected

    @property
    def retired(self):
        return self._retired

    def _active(self):
        return self._models.items() if self.selected is None else (
            (self.selected, self._models[self.selected]),)

    def advance(self, cycle):
        self._cycle = max(self._cycle, _cycle(cycle))
        for _, model in self._active():
            model.advance(self._cycle)

    def states(self, cycle=None):
        if cycle is not None:
            self.advance(cycle)
        return tuple((name, model.snapshot()) for name, model in self._models.items())

    def _observe(self, kind, value, cycle, source):
        if self.aborted or self._grant is not None:
            raise SessionError("cannot observe input in aborted or authorized response state")
        cycle = _cycle(cycle)
        if self._history and cycle < self._history[-1].cycle:
            raise SessionError("input observations are out of wire order")
        self.advance(cycle)
        self._history += (InputEvent(len(self._history), kind, value, cycle, source),)
        self._revision += 1
        self._proposal = None

    def observe_start(self, cycle):
        self._observe("start", None, cycle, "frontend_and_observed_start")
        for _, model in self._active():
            model.start()

    def observe_byte(self, value, cycle):
        value = _byte(value)
        self._observe("byte", value, cycle, "public_rx")
        for _, model in self._active():
            model.byte(value)

    def observe_master_ack(self, bit, cycle):
        if type(bit) is not int or bit not in (0, 1):
            raise ValueError("controller ACK must be zero or one")
        self._observe("master_ack", bit, cycle, "public_rx")
        for _, model in self._active():
            model.master_ack(bit)

    def observe_stop(self, cycle):
        self._observe("stop", None, cycle, "frontend_and_observed_stop")
        for _, model in self._active():
            model.stop(cycle)
            model.advance(self._cycle)
        states = self.states()
        if (len(states) > 1 and len({state for _, state in states}) > 1 and
                self.first_internal_divergence is None):
            self.first_internal_divergence = (len(self._history) - 1, states)

    def _candidates(self, kind, cycle):
        if self.aborted:
            raise SessionError("aborted session cannot produce a response")
        self.advance(cycle)
        return tuple((name, model.response(kind)) for name, model in self._active())

    def _prepare(self, kind, cycle):
        if self._grant is not None:
            raise SessionError("a response is already authorized")
        candidates = self._candidates(kind, cycle)
        self._serial += 1
        self._proposal = Proposal(self._serial, self._revision, len(self._history) - 1,
                                  kind, candidates, _cycle(cycle))
        if len(candidates) > 1 and self._proposal.divergent and self.first_reply_divergence is None:
            self.first_reply_divergence = self._proposal
        return self._proposal

    def prepare_ack(self, cycle):
        return self._prepare("ack", cycle)

    def prepare_read(self, cycle):
        return self._prepare("read", cycle)

    def authorize(self, proposal, name_or_none, cycle):
        if (not isinstance(proposal, Proposal) or self._grant is not None or
                proposal is not self._proposal or
                proposal.revision != self._revision):
            raise StaleProposalError("proposal is not the current pending response")
        current = self._candidates(proposal.kind, cycle)
        if current != proposal.candidates:
            raise StaleProposalError("timer or selected state changed the proposed response")
        values = dict(current)
        if self.selected is not None and name_or_none not in (None, self.selected):
            raise SessionError("retired personality cannot regain control")
        if len(current) > 1 and proposal.divergent:
            if name_or_none not in values:
                raise SessionError("a disagreement requires one active personality choice")
            self._selected = name_or_none
            self._retired = tuple(name for name in self._models if name != self.selected)
            value, basis = values[self.selected], "selected"
        else:
            if self.selected is None and len(current) > 1 and name_or_none is not None:
                raise SessionError("equal responses do not authorize retiring a model")
            if len(current) == 1 and name_or_none not in (None, current[0][0]):
                raise SessionError("fixed response does not admit another personality")
            value = current[0][1]
            basis = "selected" if self.selected is not None else (
                "fixed" if len(current) == 1 else "agreed")
        expiries = [model.expiry(proposal.kind) for _, model in self._active()]
        expiries = [expiry for expiry in expiries if expiry is not None]
        self._serial += 1
        self._grant = Grant(self._serial, self._revision, proposal.identifier,
                            proposal.kind, value, basis, _cycle(cycle),
                            min(expiries) if expiries else None)
        return self._grant

    def mark_launched(self, grant, cycle):
        """Consume once after staging, before RESUME; refuse expiring responses.

        The 256-clock margin conservatively covers the declared controller's
        remaining 100-clock low phase and this routine's launch latency. It
        never advances the timer speculatively into the future. Changing that
        wire timing requires revisiting this bounded margin.
        """
        if (not isinstance(grant, Grant) or grant is not self._grant or
                grant.revision != self._revision):
            raise StaleProposalError("grant was consumed or belongs to another response")
        current = self._candidates(grant.kind, cycle)
        if any(value != grant.value for _, value in current):
            raise StaleProposalError("authorized response changed before launch")
        if grant.expires_at is not None and _cycle(cycle) + RESPONSE_GUARD_CLOCKS >= grant.expires_at:
            raise StaleProposalError("response may expire before its wire launch completes")
        for _, model in self._active():
            model.launch(grant.kind, grant.value)
        self._grant = self._proposal = None
        self._revision += 1

    def abort(self, reason, cycle, source="host_abort"):
        if self.aborted:
            raise SessionError("session was already aborted")
        if not isinstance(reason, str) or not reason:
            raise ValueError("abort needs a reason")
        self.advance(cycle)
        self._history += (InputEvent(len(self._history), "abort", None,
                                     _cycle(cycle), source),)
        self.aborted, self.abort_reason = True, reason
        self._proposal = self._grant = None
