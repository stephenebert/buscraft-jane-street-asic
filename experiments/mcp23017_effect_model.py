"""Bounded MCP23017 read effects for the destructive diagnostic-read case.

This is not a complete MCP23017 or I2C implementation. BANK=0, sequential
two-byte reads, pin-change interrupt mode, active-low Port A IRQ, and only
GPA0 enabled are fixed. Port B cannot interrupt. Writes, default comparison,
polarity inversion, multiple simultaneous sources and electrical effects are
outside the model. The nonclearing personality is an inadequate mock.

The bus observer supplies sampled data bits and the independently identified
falling edge ending the final data bit (DS20001952C Figure 1-7, delay 51).
Selection is staged before data emission; its effect is
committed at that observed edge, never at a later host callback. The physical
frontend's IRQ propagation delay is checked separately. Input must remain
stable from successful launch through the byte-terminal edge. Input events
during a debugger hold invalidate proposals even if response bytes agree.
"""

from dataclasses import dataclass
from typing import Optional, Tuple


READ_CLEARS_IRQ = "read_clears_irq"
NONCLEARING_MOCK = "nonclearing_mock"
PERSONALITIES = (READ_CLEARS_IRQ, NONCLEARING_MOCK)
INTF, INTCAP, GPIO = 0x0E, 0x10, 0x12


class SessionError(ValueError):
    pass


class StaleProposalError(SessionError):
    pass


def _cycle(value):
    if type(value) is not int or value < 0:
        raise ValueError("expected a nonnegative integer core cycle")
    return value


def _bit(value):
    if type(value) is not int or value not in (0, 1):
        raise ValueError("expected an integer bit")
    return value


@dataclass(frozen=True)
class CommitBoundary:
    register: int
    byte_index: int
    edge: str
    kind: str = "last_data_bit"


@dataclass(frozen=True)
class Effect:
    response: int
    irq_before: bool
    irq_after: bool
    consumed_event: Optional[int]
    boundary: CommitBoundary

    @property
    def irq_level_before(self):
        return int(not self.irq_before)

    @property
    def irq_level_after(self):
        return int(not self.irq_after)


@dataclass(frozen=True)
class InputEvent:
    generation: int
    level: int
    cycle: int


@dataclass(frozen=True)
class Proposal:
    identifier: int
    revision: int
    event_generation: int
    cycle: int
    expires_at: int
    candidates: Tuple[Tuple[str, Effect], ...]

    @property
    def data_divergent(self):
        return len({effect.response for _, effect in self.candidates}) > 1

    @property
    def effect_divergent(self):
        return len({(effect.irq_before, effect.irq_after, effect.consumed_event,
                     effect.boundary) for _, effect in self.candidates}) > 1

    @property
    def divergent(self):
        return self.data_divergent or self.effect_divergent


@dataclass(frozen=True)
class Grant:
    identifier: int
    proposal_id: int
    revision: int
    event_generation: int
    cycle: int
    expires_at: int
    personality: Optional[str]
    basis: str
    effect: Effect

    @property
    def value(self):
        return self.effect.response


@dataclass(frozen=True)
class Commit:
    cycle: int
    basis: str
    personality: Optional[str]
    effect: Effect


class Mcp23017Model:
    """One enabled input and one latched first event, with no event queue.

    A later GPA0 transition while an IRQ is pending does not overwrite its
    first capture. It still increments the event generation, because choosing
    a read effect before that transition must not silently consume it.
    """

    def __init__(self, personality):
        if personality not in PERSONALITIES:
            raise ValueError("unknown MCP23017 personality")
        self.personality = personality
        self.gpio = self.capture = self.event_generation = 0
        self.pending_event = None

    @property
    def irq_pending(self):
        return self.pending_event is not None

    def observe_input(self, level):
        level = _bit(level)
        if level == self.gpio:
            return False
        self.gpio = level
        self.event_generation += 1
        if not self.irq_pending:
            self.capture = level
            self.pending_event = self.event_generation
        return True

    def response(self, address):
        # All pins are configured as inputs, only GPA0 is interrupt-enabled.
        if address in (0x00, 0x01):
            return 0xFF
        if address == 0x04:
            return 1
        if address == INTF:
            return int(self.irq_pending)
        if address == INTCAP:
            return self.capture
        if address == GPIO:
            return self.gpio
        if 0 <= address <= 0x15:
            return 0
        raise SessionError("register outside BANK=0 bounded map")

    def propose(self, boundary):
        address = boundary.register + boundary.byte_index
        clears = (self.personality == READ_CLEARS_IRQ and
                  address in (INTCAP, GPIO) and self.irq_pending)
        return Effect(self.response(address), self.irq_pending,
                      self.irq_pending and not clears,
                      self.pending_event if clears else None, boundary)

    def commit(self, effect):
        if self.propose(effect.boundary) != effect:
            raise StaleProposalError("external effect changed before commit")
        if effect.consumed_event is not None:
            self.pending_event = None


class Mcp23017Session:
    """Paired comparison or an equally capable singleton fixed-model adapter.

    Absolute cycle observations must be monotonic. Time does not freeze during
    a hold: grants expire after max_hold_cycles, even without another input.
    Event generation is a freshness guard, not a compared internal-state hash.
    An agreed proposal commits both models. A differing proposal needs a named
    selection; alternatives retire only when the selected effect commits.
    """

    def __init__(self, personalities=PERSONALITIES, max_hold_cycles=4096,
                 terminal_edge="falling"):
        names = tuple(personalities)
        if (not names or len(set(names)) != len(names) or
                any(name not in PERSONALITIES for name in names)):
            raise ValueError("choose distinct supported personalities")
        if type(max_hold_cycles) is not int or max_hold_cycles <= 0:
            raise ValueError("hold bound must be positive integer core cycles")
        if terminal_edge != "falling":
            raise ValueError("this MCP23017 contract commits at the final data falling edge")
        self._models = {name: Mcp23017Model(name) for name in names}
        self.max_hold_cycles = max_hold_cycles
        self.terminal_edge = terminal_edge
        self._cycle = self._serial = self._revision = 0
        self._register = None
        self._byte_index = 0
        self._proposal = self._grant = None
        self._launch_cycle = self._terminal_cycle = None
        self._bits = ()
        self._history = self._commits = ()
        self.selected = None
        self.retired = ()
        self.first_effect_divergence = self.first_data_divergence = None
        self.aborted = False
        self.abort_reason = None

    @property
    def history(self):
        return self._history

    @property
    def commits(self):
        return self._commits

    @property
    def event_generation(self):
        return len(self._history)

    @property
    def byte_index(self):
        return self._byte_index

    @property
    def irq_pending(self):
        values = {model.irq_pending for _, model in self._active()}
        if len(values) != 1:
            raise SessionError("active models disagree before a mediated effect")
        return values.pop()

    @property
    def irq_level(self):
        return int(not self.irq_pending)

    def _active(self):
        if self.selected is None:
            return tuple(self._models.items())
        return ((self.selected, self._models[self.selected]),)

    def advance(self, cycle):
        cycle = _cycle(cycle)
        if cycle < self._cycle:
            raise SessionError("observation moves device time backwards")
        self._cycle = cycle

    def _live(self):
        if self.aborted:
            raise SessionError("aborted session cannot perform a read")

    def observe_input(self, level, cycle):
        self._live()
        level = _bit(level)
        self.advance(cycle)
        changed = [model.observe_input(level) for _, model in self._active()]
        if any(changed):
            self._history += (InputEvent(self.event_generation + 1, level, cycle),)
        return bool(any(changed))

    def begin_read(self, register, cycle):
        self._live()
        if type(register) is not int or register not in range(0, 0x15, 2):
            raise SessionError("read requires an even BANK=0 16-bit register")
        if self._register is not None:
            raise SessionError("previous two-byte read has not finished")
        self.advance(cycle)
        self._register, self._byte_index = register, 0
        self._revision += 1

    def _candidates(self):
        if self._register is None or self._byte_index not in (0, 1):
            raise SessionError("no pending byte in a two-byte register read")
        boundary = CommitBoundary(self._register, self._byte_index, self.terminal_edge)
        return tuple((name, model.propose(boundary)) for name, model in self._active())

    def prepare_byte(self, cycle):
        self._live()
        if self._grant is not None:
            raise SessionError("discard the staged grant before making a new proposal")
        self.advance(cycle)
        self._serial += 1
        self._proposal = Proposal(self._serial, self._revision, self.event_generation,
                                  cycle, cycle + self.max_hold_cycles, self._candidates())
        if self._proposal.effect_divergent and self.first_effect_divergence is None:
            self.first_effect_divergence = self._proposal
        if self._proposal.data_divergent and self.first_data_divergence is None:
            self.first_data_divergence = self._proposal
        return self._proposal

    def _fresh(self, item, cycle):
        self._live()
        self.advance(cycle)
        if item.revision != self._revision or item.event_generation != self.event_generation:
            raise StaleProposalError("read or input event generation changed")
        if cycle >= item.expires_at:
            raise StaleProposalError("bounded response hold expired")

    def authorize(self, proposal, name_or_none, cycle):
        if not isinstance(proposal, Proposal) or proposal is not self._proposal:
            raise StaleProposalError("proposal is not the current pending response")
        if self._grant is not None:
            raise SessionError("response is already authorized")
        self._fresh(proposal, cycle)
        current = self._candidates()
        if current != proposal.candidates:
            raise StaleProposalError("proposed external response or effect changed")
        choices = dict(current)
        if proposal.divergent:
            if name_or_none not in choices:
                raise SessionError("effect disagreement requires an active personality")
            personality, basis = name_or_none, "selected"
        elif len(current) == 1:
            if name_or_none not in (None, current[0][0]):
                raise SessionError("fixed continuation cannot select a retired personality")
            personality = current[0][0]
            basis = "selected" if self.selected is not None else "fixed"
        else:
            if name_or_none is not None:
                raise SessionError("equal external proposals do not retire a model")
            personality, basis = None, "agreed"
        effect = choices[personality] if personality is not None else current[0][1]
        self._serial += 1
        self._grant = Grant(self._serial, proposal.identifier, self._revision,
                            proposal.event_generation, cycle, proposal.expires_at,
                            personality, basis, effect)
        return self._grant

    def _check_grant(self, grant, cycle):
        if not isinstance(grant, Grant) or grant is not self._grant:
            raise StaleProposalError("grant was consumed or is not this byte's grant")
        self._fresh(grant, cycle)
        current = dict(self._candidates())
        effects = (current[grant.personality],) if grant.personality else tuple(current.values())
        if any(effect != grant.effect for effect in effects):
            raise StaleProposalError("staged external effect changed")

    def launch_byte(self, grant, cycle):
        self._check_grant(grant, cycle)
        if self._launch_cycle is not None:
            raise SessionError("byte was already launched")
        self._launch_cycle = cycle

    def observed_data_bit(self, grant, bit, cycle):
        bit = _bit(bit)
        self._check_grant(grant, cycle)
        if self._launch_cycle is None or self._terminal_cycle is not None:
            raise SessionError("data edge outside a launched byte")
        if len(self._bits) >= 8:
            raise SessionError("more than eight data bits before commit")
        if cycle <= (self._bits[-1][1] if self._bits else self._launch_cycle):
            raise SessionError("data sampling edges are not strictly ordered")
        if bit != ((grant.value >> (7 - len(self._bits))) & 1):
            raise SessionError("observed public data differs from staged byte")
        self._bits += ((bit, cycle),)

    def observe_terminal_edge(self, grant, cycle, edge):
        self._check_grant(grant, cycle)
        if self._launch_cycle is None or len(self._bits) != 8:
            raise SessionError("byte-terminal edge occurred before eight sampled bits")
        if self._terminal_cycle is not None:
            raise SessionError("byte-terminal edge already observed")
        if edge != grant.effect.boundary.edge:
            raise SessionError("wrong edge for the declared commit boundary")
        last_rise = self._bits[-1][1]
        if cycle <= last_rise:
            raise SessionError("terminal edge does not follow the final sampled data bit")
        self._terminal_cycle = cycle

    def commit_byte(self, grant, cycle, byte_index):
        self._check_grant(grant, cycle)
        if type(byte_index) is not int or byte_index != self._byte_index:
            raise SessionError("effect belongs to a different port byte")
        if self._terminal_cycle is None or cycle != self._terminal_cycle:
            raise SessionError("effect must commit at the observed byte-terminal edge")
        targets = ((grant.personality, self._models[grant.personality]),) if grant.personality else self._active()
        for _, model in targets:
            model.commit(grant.effect)
        if grant.basis == "selected" and self.selected is None:
            self.selected = grant.personality
            self.retired = tuple(name for name in self._models if name != self.selected)
        self._commits += (Commit(cycle, grant.basis, grant.personality, grant.effect),)
        self._byte_index += 1
        self._revision += 1
        self._clear_pending()
        return grant.effect

    def _clear_pending(self):
        self._proposal = self._grant = None
        self._launch_cycle = self._terminal_cycle = None
        self._bits = ()

    def discard_pending(self, cycle):
        self._live()
        self.advance(cycle)
        if self._launch_cycle is not None:
            raise SessionError("an emitted byte requires abort, not reselection")
        self._clear_pending()
        self._revision += 1

    def finish_read(self, cycle):
        self._live()
        self.advance(cycle)
        if self._register is None or self._byte_index != 2:
            raise SessionError("a 16-bit read must commit both port bytes")
        self._register = None
        self._revision += 1

    def abort(self, reason, cycle):
        self._live()
        if not isinstance(reason, str) or not reason:
            raise ValueError("abort needs a reason")
        self.advance(cycle)
        self.aborted, self.abort_reason = True, reason
        self._clear_pending()
