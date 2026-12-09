"""Bounded direct-bit provenance and an independent semantic-event replay.

An input origin names the input pin and the most recent *consumed synchronous*
CS/SCK epoch. It is not an IN-instruction number, an analog sample identity, or
a control-dependency label. CS is pin3, active low; SCK is pin2, rising edge.
On coincident CS assertion and SCK rise, the new frame receives edge number 1.
No SCK edges count while CS is high. Frame 0/edge 0 denote the initial epoch.

Both counters have eight bits. An attempted wrap invalidates the entire debug
capture and freezes its provenance and trace; protocol execution continues.
The common capture-valid status must accompany either form of readout. A reset
starts a new capture session, so it clears the trace rather than encoding a
reset record. Host register writes/resume are unsupported by this model and
are rejected if state changes between wrapped steps.

The sidecar and event replay independently implement the label operations.
They share the immutable record formats, not their state-update routines.
Trace sizes count packed semantic records, not Python object sizes. The common
valid bit, record count/framing and readout hardware are outside that payload
count and must be included separately in any implementation comparison.
"""

from typing import NamedTuple, Optional


class Origin(NamedTuple):
    kind: str
    frame: Optional[int] = None
    edge: Optional[int] = None
    pin: Optional[int] = None
    inverted: bool = False
    value: Optional[int] = None


# Eight record types fit in three bits. Payloads contain only the information
# needed to reconstruct direct-bit origins, never cycles, PCs or raw values.
EVENT_BITS = {
    "IN": 22,       # type3 + frame8 + edge8 + pin2 + shift-direction1
    "COPY": 4,      # type3 + reverse1
    "SHIFT": 7,     # type3 + pin2 + output-enable1 + invert1
    "LOAD": 11,     # type3 + immediate8
    "OUT": 7,      # type3 + output4
    "DIR": 7,      # type3 + output-enable4
    "SET": 7,      # type3 + pin2 + output-enable1 + value1
    "RELEASE": 3,  # type3; HALT/fault releases all output enables
}


def trace_storage_bits(events):
    """Return typed-record payload bits; common capture/header bits excluded."""
    return sum(EVENT_BITS[event[0]] for event in events)


def _constant(value):
    return Origin("constant", value=value)


def _machine_state(core):
    """Detect unsupported host intervention rather than silently losing it."""
    return (core.pc, core.rx, core.tx, core.count, core.wait, core.watchdog,
            core.output, core.direction, core.running, core.paused, core.fault,
            core.meta, core.sync, tuple(core.code))


class Shadow:
    """Observe one ProgramMachine using ``step(core, resolved_raw_pins)``.

    RX/TX labels and output/OE labels are indexed least-significant bit first.
    A constant's value records its originating literal bit; ``inverted`` records
    any subsequent OUT inversion. Thus constant1/inverted=True denotes zero.
    ``snapshot`` returns the four query vectors only. Check ``valid`` before
    interpreting them; after overflow they remain the last valid snapshot.
    """

    def __init__(self, initial_output=1, initial_sync=10):
        self.reset(initial_output, initial_sync)

    def reset(self, initial_output=1, initial_sync=10):
        if (type(initial_output) is not int or not 0 <= initial_output <= 15
                or type(initial_sync) is not int or not 0 <= initial_sync <= 15):
            raise ValueError("initial output and sync must be four-bit integers")
        self.initial_output = initial_output
        self.initial_sync = initial_sync
        self.rx = [_constant(0) for _ in range(8)]
        self.tx = [_constant(0) for _ in range(8)]
        self.output = [_constant((initial_output >> bit) & 1) for bit in range(4)]
        self.oe = [_constant(0) for _ in range(4)]
        self.frame = self.edge = 0
        self.previous_sync = initial_sync
        self.valid = True
        self.overflow = None
        self.events = []
        self._last_machine_state = None

    @property
    def trace_bits(self):
        return trace_storage_bits(self.events)

    def snapshot(self):
        return {name: tuple(getattr(self, name))
                for name in ("rx", "tx", "output", "oe")}

    def _epochs(self, consumed):
        cs_assert = bool(self.previous_sync & 8) and not consumed & 8
        sck_rise = not self.previous_sync & 4 and bool(consumed & 4)
        if cs_assert:
            if self.frame == 255:
                self.valid, self.overflow = False, "frame"
                return
            self.frame += 1
            self.edge = 0
        if not consumed & 8 and sck_rise:
            if self.edge == 255:
                self.valid, self.overflow = False, "edge"
                return
            self.edge += 1

    def step(self, core, raw):
        if type(raw) is not int or not 0 <= raw <= 15:
            raise ValueError("raw pins must be a four-bit integer")
        before = _machine_state(core)
        if self._last_machine_state is not None:
            if before != self._last_machine_state:
                raise ValueError("host/state intervention is unsupported; start a new capture with reset")
        elif (core.rx, core.tx, core.output, core.direction, core.meta, core.sync) != (
                0, 0, self.initial_output, 0, self.initial_sync, self.initial_sync):
            raise ValueError("capture must begin at the declared initial machine state")

        consumed = core.sync
        executable = (core.running and core.watchdog != 1 and not core.paused
                      and not core.wait and 0 <= core.pc < len(core.code))
        op, arg = core.code[core.pc] if executable else (None, None)
        was_running, was_fault = core.running, core.fault
        if self.valid:
            self._epochs(consumed)
        self.previous_sync = consumed
        core.step(raw)
        self._last_machine_state = _machine_state(core)
        if not self.valid:
            return

        # Fault/HALT takes priority over an instruction's normal effects.
        if (was_running and not core.running) or (not was_fault and core.fault):
            self.oe = [_constant(0) for _ in range(4)]
            self.events.append(("RELEASE",))
            return
        if not executable or core.fault:
            return
        if op == 9:
            pin, right = arg & 3, bool(arg & 4)
            origin = Origin("pin", self.frame, self.edge, pin)
            self.rx = self.rx[1:] + [origin] if right else [origin] + self.rx[:7]
            self.events.append(("IN", self.frame, self.edge, pin, right))
        elif op == 4:
            if arg in (0x100, 0x300):
                reverse = arg == 0x300
                self.tx = list(reversed(self.rx)) if reverse else list(self.rx)
                self.events.append(("COPY", reverse))
            else:
                self.tx = [_constant((arg >> bit) & 1) for bit in range(8)]
                self.events.append(("LOAD", arg))
        elif op == 5:
            pin, to_oe, invert = arg & 3, bool(arg & 4), bool(arg & 8)
            origin = self.tx[0]
            if invert:
                origin = origin._replace(inverted=not origin.inverted)
            (self.oe if to_oe else self.output)[pin] = origin
            self.tx = self.tx[1:] + [_constant(0)]
            self.events.append(("SHIFT", pin, to_oe, invert))
        elif op == 1:
            self.output = [_constant((arg >> bit) & 1) for bit in range(4)]
            self.events.append(("OUT", arg))
        elif op == 11:
            self.oe = [_constant((arg >> bit) & 1) for bit in range(4)]
            self.events.append(("DIR", arg))
        elif op == 15:
            pin, to_oe, value = arg & 3, bool(arg & 8), (arg >> 2) & 1
            (self.oe if to_oe else self.output)[pin] = _constant(value)
            self.events.append(("SET", pin, to_oe, value))


def replay(events, initial_output=1):
    """Reconstruct the query from compact semantic records, without Shadow.

    The event producer's capture-valid flag is required separately: this log
    intentionally contains no clock/frame events which did not feed an IN.
    The replay cannot certify that unlogged counter activity did not overflow.
    """
    if type(initial_output) is not int or not 0 <= initial_output <= 15:
        raise ValueError("initial output must be a four-bit integer")
    rx = [Origin("constant", value=0) for _ in range(8)]
    tx = [Origin("constant", value=0) for _ in range(8)]
    output = [Origin("constant", value=(initial_output >> i) & 1) for i in range(4)]
    oe = [Origin("constant", value=0) for _ in range(4)]
    for event in events:
        kind = event[0]
        if kind == "IN":
            if len(event) != 5:
                raise ValueError("bad IN record")
            _, frame, edge, pin, right = event
            if not (0 <= frame <= 255 and 0 <= edge <= 255 and 0 <= pin <= 3
                    and right in (False, True)):
                raise ValueError("unencodable IN record")
            source = Origin("pin", frame, edge, pin)
            previous = tuple(rx)
            for bit in range(8):
                if right:
                    rx[bit] = source if bit == 7 else previous[bit + 1]
                else:
                    rx[bit] = source if bit == 0 else previous[bit - 1]
        elif kind == "COPY":
            if len(event) != 2 or event[1] not in (False, True):
                raise ValueError("bad COPY record")
            tx = [rx[7 - bit if event[1] else bit] for bit in range(8)]
        elif kind == "SHIFT":
            if len(event) != 4:
                raise ValueError("bad SHIFT record")
            _, pin, to_oe, invert = event
            if not (0 <= pin <= 3 and to_oe in (False, True) and invert in (False, True)):
                raise ValueError("unencodable SHIFT record")
            source = tx[0]
            emitted = Origin(source.kind, source.frame, source.edge, source.pin,
                             source.inverted != bool(invert), source.value)
            if to_oe:
                oe[pin] = emitted
            else:
                output[pin] = emitted
            tx = [tx[bit + 1] if bit < 7 else Origin("constant", value=0)
                  for bit in range(8)]
        elif kind in ("LOAD", "OUT", "DIR"):
            width = 8 if kind == "LOAD" else 4
            if len(event) != 2 or not 0 <= event[1] < (1 << width):
                raise ValueError("unencodable literal record")
            labels = [Origin("constant", value=(event[1] >> bit) & 1)
                      for bit in range(width)]
            if kind == "LOAD":
                tx = labels
            elif kind == "OUT":
                output = labels
            else:
                oe = labels
        elif kind == "SET":
            if len(event) != 4:
                raise ValueError("bad SET record")
            _, pin, to_oe, value = event
            if not (0 <= pin <= 3 and to_oe in (False, True) and value in (0, 1)):
                raise ValueError("unencodable SET record")
            if to_oe:
                oe[pin] = Origin("constant", value=value)
            else:
                output[pin] = Origin("constant", value=value)
        elif kind == "RELEASE":
            if len(event) != 1:
                raise ValueError("bad RELEASE record")
            oe = [Origin("constant", value=0) for _ in range(4)]
        else:
            raise ValueError("unsupported trace record: " + str(kind))
    return {"rx": tuple(rx), "tx": tuple(tx), "output": tuple(output), "oe": tuple(oe)}


def controls():
    """Small standalone edge, operation and lifecycle controls; no application sweep."""
    import sys
    from pathlib import Path
    root = str(Path(__file__).resolve().parents[1])
    if root not in sys.path:
        sys.path.insert(0, root)
    from tools.program_timing import ProgramMachine

    checks = []

    def check(name, condition):
        if not condition:
            raise AssertionError(name)
        checks.append(name)

    def drive(words, raw, count=None):
        core, shadow = ProgramMachine(words, initial_inputs=10), Shadow()
        for index in range(len(words) if count is None else count):
            shadow.step(core, raw[index] if isinstance(raw, list) else raw)
            check("replay_after_step_%d" % index, replay(shadow.events) == shadow.snapshot())
        return core, shadow

    _, shadow = drive([0x2000, 0x2000, 0x9000, 0x9001, 0x4100, 0x4300, 0xD000], 7)
    check("same_cycle_cs_assert_sck_rise", shadow.frame == shadow.edge == 1)
    check("input_pin_and_repeated_edge_identity", shadow.rx[:2] == [
        Origin("pin", 1, 1, 1), Origin("pin", 1, 1, 0)])
    check("copy_and_reverse", shadow.tx[6:] == [Origin("pin", 1, 1, 0), Origin("pin", 1, 1, 1)])
    _, right = drive([0x2000, 0x2000, 0x9004, 0xD000], 7)
    check("right_shift_input", right.rx[7] == Origin("pin", 1, 1, 0)
          and all(origin == _constant(0) for origin in right.rx[:7]))

    core = ProgramMachine([0x4001, 0x5008, 0x4001, 0x5005, 0x100A,
                           0xF005, 0xF00A, 0xB00F, 0x0000], initial_inputs=10)
    literal = Shadow()
    for index in range(9):
        literal.step(core, 10)
        check("literal_replay_%d" % index, replay(literal.events) == literal.snapshot())
        if index == 1:
            check("constant_inversion", literal.output[0] == Origin("constant", inverted=True, value=1)
                  and core.output & 1 == 0)
        if index == 3:
            check("shift_to_output_enable", literal.oe[1] == _constant(1) and core.direction == 2)
        if index == 6:
            check("set_output_and_output_enable", literal.output[1] == _constant(1)
                  and literal.oe[2] == _constant(0))
    check("halt_release", not core.running and all(o == _constant(0) for o in literal.oe))
    core, fault = drive([0xB00F, 0x7000], 10)
    check("fault_release", core.fault and all(o == _constant(0) for o in fault.oe))

    core, edge_overflow = ProgramMachine([0x3000], initial_inputs=10), Shadow()
    for level in [2] * 3 + sum(([6] * 3 + [2] * 3 for _ in range(256)), []):
        edge_overflow.step(core, level)
    check("edge_overflow_invalidates_without_alias", not edge_overflow.valid
          and edge_overflow.overflow == "edge" and edge_overflow.edge == 255 and core.running)
    core, frame_overflow = ProgramMachine([0x3000], initial_inputs=10), Shadow()
    for level in sum(([2] * 3 + [10] * 3 for _ in range(256)), []):
        frame_overflow.step(core, level)
    check("frame_overflow_invalidates_without_alias", not frame_overflow.valid
          and frame_overflow.overflow == "frame" and frame_overflow.frame == 255 and core.running)
    frame_overflow.reset()
    check("reset_new_capture", frame_overflow.valid and frame_overflow.frame == frame_overflow.edge == 0
          and not frame_overflow.events and frame_overflow.snapshot() == replay([]))
    core, intervention = drive([0xD000], 10)
    core.tx = 1
    try:
        intervention.step(core, 10)
    except ValueError:
        check("host_write_rejected", True)
    else:
        raise AssertionError("host write silently accepted")
    check("trace_payload_accounting", trace_storage_bits([
        ("IN", 1, 1, 0, False), ("COPY", False), ("SHIFT", 0, False, False),
        ("LOAD", 0), ("OUT", 0), ("DIR", 0), ("SET", 0, False, 0), ("RELEASE",)]) == 68)
    return {"passed": True, "checks": checks, "check_count": len(checks),
            "scope": "Standalone semantic controls; no RTL, public-loader or physical-timing claim"}


if __name__ == "__main__":
    import json
    print(json.dumps(controls(), indent=2))
