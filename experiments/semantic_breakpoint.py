"""Bounded, host-assisted I2C semantic breakpoint on the unchanged ISA.

The fixture is one byte write followed by one byte read at address 0x52.
Clock phases and START/STOP setup/hold are at least 100 core clocks. The host
uses public RX snapshots and the firmware's boundary flags; no model reads
RTL state or predicts controller requests. This is not a general I2C target.
"""

from dataclasses import dataclass
from typing import Optional, Tuple

from tools.protocol_program import (
    Assembler, count, direction, in_bit, limit, out, pause, set_pin, shift,
    trap, wait, wait_pin,
)


SDA, SCL = 0, 1
ADDRESS = 0x52
PERSONALITIES = ("immediate", "stop_commit")


def firmware():
    """Return a 63-word Program with reusable, host-selected routine entries.

    Public START clears enables. All driven output latches remain zero.
    ``start`` receives the first address; ``receive`` receives a byte from an
    existing SCL hold. Both initialize COUNT themselves and park before ACK.
    ``ack`` parks after the ninth falling edge with SDA released. The fixture
    accepts only its declared valid address/data; no target NACK is provided.
    ``transmit`` takes bit-reversed host TX, sends eight bits, captures the
    controller ACK/NACK in RX bit 0, and parks after its falling edge.

    ``boundary`` is legal only at the declared transaction boundary. It
    returns RX bit 0 equal to one for STOP then START, or zero for repeated
    START, holding SCL before the following address's first rising edge.
    Delaying STOP delivery until that START is harmless for these timer-free
    models. ``final_stop`` recognizes the final wire STOP and parks released.
    LIMIT 128 includes host service and pauses; it is never renewed here.
    """
    p = Assembler()
    p.emit(out(0), limit(128))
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
    p.emit(set_pin(SCL, 1, enable=True))
    p.branch("jmp", "park")

    p.label("ack")
    p.emit(direction(3), wait(4),
           set_pin(SCL, 0, enable=True), wait_pin(SCL, 1),
           wait_pin(SCL, 0), direction(2))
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
    p.emit(direction(0), wait_pin(SCL, 1))
    p.branch("jpin", "repeat_wait", SDA, 1)
    p.emit(wait_pin(SDA, 1))
    p.branch("jpin", "stop_seen", SCL, 1)
    p.emit(trap())
    p.label("stop_seen")
    p.emit(in_bit(SDA), wait_pin(SDA, 0))
    p.branch("jpin", "boundary_low", SCL, 1)
    p.emit(trap())
    p.label("repeat_wait")
    p.emit(wait_pin(SDA, 0))
    p.branch("jpin", "repeat_seen", SCL, 1)
    p.emit(trap())
    p.label("repeat_seen")
    p.emit(in_bit(SDA))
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
        raise ValueError("value must be an integer byte")
    return value


@dataclass(frozen=True)
class ModelState:
    value: int
    pending: Optional[int]


class ImmediateRegister:
    """Apply a completed data byte immediately; STOP has no extra effect."""

    def __init__(self, initial):
        self._value = _byte(initial)
        self._pending = None

    def write(self, value):
        self._value = _byte(value)

    def stop(self):
        pass

    def reply(self):
        return self._value

    def snapshot(self):
        return ModelState(self._value, self._pending)


class StopCommitRegister(ImmediateRegister):
    """Keep one pending write until a frontend-reported wire STOP."""

    def write(self, value):
        self._pending = _byte(value)

    def stop(self):
        if self._pending is not None:
            self._value, self._pending = self._pending, None


@dataclass(frozen=True)
class InputEvent:
    index: int
    kind: str
    value: Optional[int]
    cycle: int
    source: str
    frontend: str


@dataclass(frozen=True)
class StateDivergence:
    event_index: int
    states: Tuple[Tuple[str, ModelState], ...]


@dataclass(frozen=True)
class ReplyProposal:
    event_index: int
    candidates: Tuple[Tuple[str, int], ...]

    @property
    def divergent(self):
        return len({value for _, value in self.candidates}) > 1


class SessionError(ValueError):
    pass


class PairedSession:
    """Compare observed requests, then irrevocably select one reply source.

    ``observe_*`` must be called only after public RX readback or completion
    of its named firmware entry. Cycle denotes host observation time, not an
    inferred exact bus edge. The separate pin observer checks that provenance.
    History and all exposed model snapshots are immutable. Once selected,
    the other model is retained as a frozen historical state, never advanced.
    A singleton ``personalities`` tuple supplies the ordinary fixed baseline.
    """

    def __init__(self, initial, personalities=PERSONALITIES):
        names = tuple(personalities)
        if not names or len(set(names)) != len(names) or any(
                name not in PERSONALITIES for name in names):
            raise ValueError("choose distinct supported personalities")
        factories = {"immediate": ImmediateRegister,
                     "stop_commit": StopCommitRegister}
        self._models = {name: factories[name](initial) for name in names}
        self._history = ()
        self._phase = "need_start"
        self._write_seen = False
        self._proposal = None
        self._selected_value = None
        self._selected = None
        self._retired = ()
        self.aborted = False
        self.abort_reason = None
        self.launched = False
        self.first_internal_divergence = None
        self.first_reply_divergence = None

    @property
    def history(self):
        return self._history

    @property
    def selected(self):
        return self._selected

    @property
    def retired(self):
        return self._retired

    @property
    def completed(self):
        return self._phase == "complete"

    def states(self):
        return tuple((name, model.snapshot()) for name, model in self._models.items())

    def _active(self):
        return self._models.items() if self.selected is None else (
            (self.selected, self._models[self.selected]),)

    def _require(self, phase):
        if self.aborted or self._phase != phase:
            raise SessionError("operation requires phase " + phase)

    def _record(self, kind, value, cycle, source, frontend):
        if type(cycle) is not int or cycle < 0 or (
                self._history and cycle < self._history[-1].cycle):
            raise ValueError("observation cycles must be nondecreasing integers")
        event = InputEvent(len(self._history), kind, value, cycle, source, frontend)
        self._history += (event,)
        return event

    def observe_start(self, *, cycle):
        self._require("need_start")
        self._record("start", None, cycle, "frontend", "start")
        self._phase = "address"

    def observe_byte(self, value, *, cycle):
        value = _byte(value)
        if self._phase == "address":
            self._require("address")
            expected = (ADDRESS << 1) | int(self._write_seen)
            if value != expected:
                raise SessionError("address does not match the bounded write/read fixture")
            entry = "receive" if self._write_seen else "start"
            self._record("address", value, cycle, "public_rx", entry)
            self._phase = "reply_ready" if self._write_seen else "write_data"
            return
        self._require("write_data")
        event = self._record("write", value, cycle, "public_rx", "receive")
        for _, model in self._active():
            model.write(value)
        states = self.states()
        if len({state for _, state in states}) > 1 and self.first_internal_divergence is None:
            self.first_internal_divergence = StateDivergence(event.index, states)
        self._write_seen = True
        self._phase = "boundary"

    def observe_boundary(self, flag, *, cycle):
        self._require("boundary")
        if type(flag) is not int or flag not in (0, 1):
            raise ValueError("boundary flag must be RX bit zero")
        if flag:
            self._record("stop", None, cycle, "frontend_rx_flag", "boundary")
            for _, model in self._active():
                model.stop()
        self._record("start", None, cycle, "frontend_rx_flag", "boundary")
        self._phase = "address"

    def prepare_reply(self):
        self._require("reply_ready")
        if self._proposal is None:
            self._proposal = ReplyProposal(
                self._history[-1].index,
                tuple((name, model.reply()) for name, model in self._active()))
            if self._proposal.divergent:
                self.first_reply_divergence = self._proposal
        return self._proposal

    def select(self, name):
        """Commit before TX launch; changing a committed choice always fails."""
        if self.aborted:
            raise SessionError("aborted session cannot select a model")
        if self.selected is not None:
            if name != self.selected:
                raise SessionError("selection is committed; retired model cannot regain control")
            return self._selected_value
        proposal = self.prepare_reply()
        candidates = dict(proposal.candidates)
        if name not in candidates:
            raise SessionError("model is not an active reply candidate")
        self._selected = name
        self._selected_value = candidates[name]
        self._retired = tuple(other for other in self._models if other != name)
        return self._selected_value

    def mark_launched(self):
        self._require("reply_ready")
        if self.selected is None:
            raise SessionError("a reply must be selected before launch")
        self.launched = True
        self._phase = "response"

    def observe_master_ack(self, bit, *, cycle):
        self._require("response")
        if type(bit) is not int or bit != 1:
            raise SessionError("the bounded one-byte read must end with controller NACK")
        self._record("nack", bit, cycle, "public_rx", "transmit")
        self._phase = "need_stop"

    def observe_stop(self, *, cycle):
        self._require("need_stop")
        self._record("stop", None, cycle, "frontend", "final_stop")
        for _, model in self._active():
            model.stop()
        self._phase = "complete"

    def abort(self, reason, *, cycle, source):
        """Record an abort without inventing a bus STOP or committing pending data."""
        if self.completed or self.aborted:
            raise SessionError("session is already finished")
        if not isinstance(reason, str) or not reason or source not in (
                "host_stop", "reset", "watchdog", "host_abort"):
            raise ValueError("abort requires a reason and a supported abort source")
        self._record("abort", None, cycle, source, "host_status")
        self.abort_reason = reason
        self.aborted = True
        self._phase = "aborted"
