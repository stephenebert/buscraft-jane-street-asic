"""Bounded first-disagreement workflow through public loader and resolved pins.

The controller and wire decoder do not consult the instruction model, host
peripheral models, or internal RTL signals. No simulation is run on import.
"""

import dataclasses
import hashlib
import json
import os
from pathlib import Path

import cocotb

from test_programmable_output import Pins
from experiments.semantic_breakpoint import (
    ImmediateRegister, PairedSession, ReplyProposal, StopCommitRegister, firmware,
)


PERSONALITIES = ("immediate", "stop_commit")
POLARITIES = (("forward", 0x35, 0xCA), ("reverse", 0xCA, 0x35))
DELAYS = (0, 128, 4096)
CONTROL_IDS = (
    "late_switch_immediate", "late_switch_stop_commit", "watchdog_no_choice",
    "host_stop_before_launch", "reset_during_hold", "early_response_rejected",
)


def case_specs():
    result = []
    for polarity, initial, written in POLARITIES:
        for selected in PERSONALITIES:
            for delay in DELAYS:
                result.append(dict(id="paired_%s_%s_%d" % (polarity, selected, delay),
                                   kind="primary", mode="paired", polarity=polarity,
                                   initial=initial, written=written, selected=selected,
                                   delay=delay, boundary="restart", control=None))
    for polarity, initial, written in POLARITIES:
        for selected in PERSONALITIES:
            for boundary in ("restart", "stop"):
                result.append(dict(id="fixed_%s_%s_%s" % (polarity, selected, boundary),
                                   kind="primary", mode="fixed", polarity=polarity,
                                   initial=initial, written=written, selected=selected,
                                   delay=0, boundary=boundary, control=None))
    for polarity, initial, written in POLARITIES:
        result.append(dict(id="paired_%s_stop" % polarity, kind="primary",
                           mode="paired", polarity=polarity, initial=initial,
                           written=written, selected="immediate", delay=0,
                           boundary="stop", control=None))
    for control in CONTROL_IDS:
        selected = "stop_commit" if control == "late_switch_stop_commit" else "immediate"
        result.append(dict(id=control, kind="control", mode="paired", polarity="forward",
                           initial=0x35, written=0xCA, selected=selected, delay=0,
                           boundary="restart", control=control))
    return result


CASE_IDS = tuple(spec["id"] for spec in case_specs())


def plain(value):
    if dataclasses.is_dataclass(value):
        return plain(dataclasses.asdict(value))
    if isinstance(value, dict):
        return {str(key): plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    return value


def reverse_byte(value):
    return int(format(value, "08b")[::-1], 2)


class ConventionalSession:
    """Ordinary fixed callbacks, independent of paired comparison/selection code."""

    def __init__(self, initial, name):
        self.name = name
        self.model = (ImmediateRegister if name == "immediate" else StopCommitRegister)(initial)
        self.history = []
        self.byte_number = 0
        self.selected = None
        self.retired = ()
        self.aborted = False
        self.first_internal_divergence = self.first_reply_divergence = None

    def _record(self, event, cycle, value=None):
        self.history.append(dict(event=event, cycle=cycle, value=value,
                                 source="conventional_callback"))

    def observe_start(self, *, cycle):
        self._record("start", cycle)

    def observe_byte(self, value, *, cycle):
        self._record("byte", cycle, value)
        if self.byte_number == 1:
            self.model.write(value)
        self.byte_number += 1

    def observe_boundary(self, flag, *, cycle):
        if flag:
            self.model.stop()
            self._record("stop", cycle)
        self._record("start", cycle)

    def prepare_reply(self):
        return ReplyProposal(len(self.history) - 1, ((self.name, self.model.reply()),))

    def select(self, name):
        assert name == self.name
        self.selected = self.name
        return self.model.reply()

    def mark_launched(self):
        pass

    def observe_master_ack(self, bit, *, cycle):
        assert bit == 1
        self._record("nack", cycle, bit)

    def observe_stop(self, *, cycle):
        self.model.stop()
        self._record("stop", cycle)

    def states(self):
        return ((self.name, self.model.snapshot()),)


class Controller:
    """Fixed transaction script with every high phase waiting for resolved SCL."""

    def __init__(self, written, stop_before_read):
        self.actions = []
        self.index = -1
        self.remaining = 0
        self.wait_scl = False
        self.done = False
        self.started = False
        self.events = []
        self._start()
        self._write(0xA4)
        self._write(written)
        if stop_before_read:
            self._stop(idle=320)
            self._start()
        else:
            self._restart()
        self._write(0xA5)
        self._read()
        self._stop(idle=100)

    def _add(self, value, count=100, wait_scl=False, label=None):
        self.actions.append((value, count, wait_scl, label))

    def _start(self):
        self._add(3, wait_scl=True)
        self._add(2, label="start")
        self._add(0)

    def _restart(self):
        self._add(1)
        self._add(3, wait_scl=True)
        self._add(2, label="repeated_start")
        self._add(0)

    def _stop(self, idle):
        self._add(0)
        self._add(2, wait_scl=True)
        self._add(3, count=idle, label="stop")

    def _write(self, value):
        for bit in range(7, -1, -1):
            sda = (value >> bit) & 1
            self._add(sda)
            self._add(sda | 2, wait_scl=True)
        self._add(1)
        self._add(3, wait_scl=True)
        self._add(1)

    def _read(self):
        for unused in range(8):
            self._add(1)
            self._add(3, wait_scl=True)
        self._add(1)
        self._add(3, wait_scl=True)  # The sole read byte is NACKed.
        self._add(1)

    def step(self, pins):
        if self.done:
            return
        if not self.started:
            self.started = True
            self._next(pins)
            return
        if self.wait_scl and not (pins.resolved_pins() & 2):
            return
        self.remaining -= 1
        if self.remaining == 0:
            self._next(pins)

    def _next(self, pins):
        self.index += 1
        if self.index == len(self.actions):
            self.done = True
            self.events.append(dict(cycle=pins.cycles, action="completed"))
            return
        value, self.remaining, self.wait_scl, label = self.actions[self.index]
        pins.set_external(value, 3)
        self.events.append(dict(cycle=pins.cycles, action=label or "phase",
                                index=self.index, drive=value,
                                duration=self.remaining, wait_scl=self.wait_scl))


class WireObserver:
    """Independent I2C edge decoder; knows no expected bytes or model state."""

    def __init__(self):
        self.previous = 3
        self.last_record = None
        self.transitions = []
        self.events = []
        self.segments = []
        self.current = None
        self.bits = []
        self.rises = 0
        self.selection_committed = False
        self.decision_open = False
        self.first_response_cycle = None
        self.last_sda_change = None
        self.sample_setups = []
        self.violations = []

    def observe(self, pins, stage):
        value = pins.resolved_pins() & 3
        output, enable = pins.protocol_output & 3, pins.direction & 3
        assert not (output & enable), "target drove an open-drain line high"
        record = (value, output, enable, pins.external_value & 3,
                  self.selection_committed, self.decision_open)
        if record != self.last_record:
            self.transitions.append(dict(cycle=pins.cycles, stage=stage,
                                         resolved=value, target_output=output,
                                         target_enable=enable,
                                         controller_drive=pins.external_value & 3,
                                         selected=self.selection_committed,
                                         decision_open=self.decision_open))
            self.last_record = record
        if self.decision_open and not self.selection_committed:
            if enable & 1:
                self._violate(pins, "response SDA driven before selection")
            if value & 2:
                self._violate(pins, "response clock released before selection")
        previous = self.previous
        old_sda, old_scl = previous & 1, previous & 2
        sda, scl = value & 1, value & 2
        if old_sda != sda:
            self.last_sda_change = pins.cycles
        if old_scl and scl and old_sda != sda:
            if sda == 0:
                if self.current is not None:
                    self.current["trailing_boundary_bits"] = list(self.bits)
                self.current = dict(start_cycle=pins.cycles, bytes=[], acks=[],
                                    byte_cycles=[], trailing_boundary_bits=[])
                self.segments.append(self.current)
                self.bits = []
                self.events.append(dict(cycle=pins.cycles, event="start"))
            else:
                if self.current is not None:
                    self.current["trailing_boundary_bits"] = list(self.bits)
                    self.current["stop_cycle"] = pins.cycles
                self.events.append(dict(cycle=pins.cycles, event="stop"))
                self.current, self.bits = None, []
        elif not old_scl and scl:
            self.rises += 1
            if self.current is not None:
                setup = (None if self.last_sda_change is None else
                         pins.cycles - self.last_sda_change)
                self.sample_setups.append(dict(cycle=pins.cycles, clocks=setup,
                                               segment=len(self.segments) - 1,
                                               byte_index=len(self.current["bytes"]),
                                               bit_index=len(self.bits)))
                if setup is not None and setup < 6:
                    self._violate(pins, "SDA setup below six core clocks at SCL rise")
                if (len(self.current["bytes"]) == 1 and not self.bits
                        and self.current["bytes"][0] & 1
                        and self.first_response_cycle is None):
                    self.first_response_cycle = pins.cycles
                    self.events.append(dict(cycle=pins.cycles, event="first_response_bit",
                                            bit=sda, selected=self.selection_committed))
                    if not self.selection_committed:
                        self._violate(pins, "response bit sampled before selection")
                self.bits.append(sda)
                if len(self.bits) == 9:
                    byte = 0
                    for bit in self.bits[:8]:
                        byte = byte * 2 + bit
                    self.current["bytes"].append(byte)
                    self.current["acks"].append(self.bits[8])
                    self.current["byte_cycles"].append(pins.cycles)
                    self.events.append(dict(cycle=pins.cycles, event="byte",
                                            value=byte, ack=self.bits[8]))
                    self.bits = []
        self.previous = value

    def _violate(self, pins, reason):
        if not any(item["reason"] == reason for item in self.violations):
            self.violations.append(dict(cycle=pins.cycles, reason=reason))


class Host:
    def __init__(self, pins, program, observer):
        self.pins, self.program, self.observer = pins, program, observer
        self.events = []

    async def command(self, code, value):
        before = self.pins.cycles
        await self.pins.command(code, value)
        status = self.pins.status()
        self.events.append(dict(event="command", start=before, cycle=self.pins.cycles,
                                command=code, value=value, status=status))
        assert not status["error"], status
        return status

    async def staged(self, register, value):
        await self.command(1, value)
        await self.command(3, register)

    async def launch(self, name, value=None):
        assert self.pins.status()["paused"], self.pins.status()
        if value is not None:
            await self.staged(6, reverse_byte(value))
        await self.staged(7, self.program.labels[name])
        await self.command(3, 5)
        self.events.append(dict(event="routine_launch", cycle=self.pins.cycles, name=name))

    async def routine(self, name, value=None):
        await self.launch(name, value)
        await self.pins.advance_to_pause(40000)
        self.events.append(dict(event="routine_pause", cycle=self.pins.cycles, name=name))

    async def snapshot(self, label):
        value = await self.pins.read_rx()
        self.events.append(dict(event="public_rx", cycle=self.pins.cycles,
                                label=label, value=value))
        return value


async def wait_until(pins, condition, limit=50000):
    for unused in range(limit):
        if condition():
            return
        await pins.cycle()
    raise AssertionError("declared wait bound exceeded")


def assert_success_wire(observer, spec, expected):
    assert not observer.violations, observer.violations
    assert len(observer.segments) == 2, observer.segments
    write, read = observer.segments
    assert write["bytes"] == [0xA4, spec["written"]], write
    assert write["acks"] == [0, 0], write
    assert read["bytes"] == [0xA5, expected], read
    assert read["acks"] == [0, 1], read
    assert "stop_cycle" in read, "transaction has no observed final STOP"
    assert ("stop_cycle" in write) == (spec["boundary"] == "stop")
    assert sum(item["event"] == "start" for item in observer.events) == 2
    assert sum(item["event"] == "stop" for item in observer.events) == (
        2 if spec["boundary"] == "stop" else 1)
    assert write["trailing_boundary_bits"] == ([0] if spec["boundary"] == "stop" else [1])
    assert read["trailing_boundary_bits"] == [0]


async def run_case(dut, spec, program, trace_path):
    pins = Pins(dut)
    pins.input_override = None
    pins.set_external(3, 3)
    await pins.reset()
    await pins.load(program.words)
    await pins.start(program.words, model=False)
    observer = WireObserver()
    controller = Controller(spec["written"], spec["boundary"] == "stop")
    host = Host(pins, program, observer)
    session = (ConventionalSession(spec["initial"], spec["selected"])
               if spec["mode"] == "fixed" else PairedSession(spec["initial"]))
    begin = pins.cycles

    def peer(current):
        observer.observe(current, "rtl")
        controller.step(current)
        observer.observe(current, "controller")

    await pins.advance_to_pause(1000)  # Initial LIMIT/park precedes the START waiter.
    await host.launch("start")
    pins.peer = peer
    await pins.advance_to_pause(10000)
    address = await host.snapshot("write_address")
    assert address == 0xA4
    session.observe_start(cycle=pins.cycles)
    session.observe_byte(address, cycle=pins.cycles)
    await host.routine("ack")
    await host.routine("receive")
    written = await host.snapshot("written_byte")
    assert written == spec["written"]
    session.observe_byte(written, cycle=pins.cycles)
    await host.routine("ack")
    await host.routine("boundary")
    boundary = (await host.snapshot("boundary_stop_flag")) & 1
    assert boundary == (spec["boundary"] == "stop")
    session.observe_boundary(boundary, cycle=pins.cycles)
    await host.routine("receive")
    address = await host.snapshot("read_address")
    assert address == 0xA5
    session.observe_byte(address, cycle=pins.cycles)
    await host.routine("ack")
    assert pins.resolved_pins() & 3 == 1
    assert pins.direction & 3 == 2
    observer.decision_open = True
    proposal = session.prepare_reply()
    proposal_record = plain(proposal)
    proposal_record["divergent"] = proposal.divergent
    host.events.append(dict(event="reply_proposal", cycle=pins.cycles,
                            proposal=proposal_record))
    assert proposal.divergent == (spec["mode"] == "paired" and spec["boundary"] == "restart")
    rises_at_hold = observer.rises
    hold_begin = pins.cycles
    await pins.cycle(spec["delay"])
    assert observer.rises == rises_at_hold, "controller advanced during decision delay"
    assert not observer.violations
    control = spec["control"]
    aborted = control in ("watchdog_no_choice", "host_stop_before_launch", "reset_during_hold")
    expected_rejection = False
    late_rejection = None
    selected_byte = None

    if control == "watchdog_no_choice":
        # No internal counter is consulted: observe the public fault output.
        await wait_until(pins, lambda: bool(pins.status()["fault"]), 40000)
        session.abort("no host selection", cycle=pins.cycles, source="watchdog")
        assert pins.direction & 3 == 0
        observer.decision_open = False
    elif control == "host_stop_before_launch":
        # Loading TX is not model selection or a physical bus STOP.
        await host.staged(6, reverse_byte(spec["written"]))
        stops_before = sum(event["event"] == "stop" for event in observer.events)
        await host.command(3, 0)
        session.abort("host stopped before launch", cycle=pins.cycles, source="host_stop")
        assert sum(event["event"] == "stop" for event in observer.events) == stops_before
        assert pins.direction & 3 == 0
        observer.decision_open = False
    elif control == "reset_during_hold":
        # Reset assertion is observed through public enables on the next tick.
        pins.dut.rst_n.value = 0
        pins.request = pins.command_code = pins.data = 0
        host.events.append(dict(event="reset_asserted", cycle=pins.cycles))
        await pins.cycle()
        session.abort("reset while deciding", cycle=pins.cycles, source="reset")
        assert pins.direction & 3 == 0
        observer.decision_open = False
        pins.dut.rst_n.value = 1
        host.events.append(dict(event="reset_released", cycle=pins.cycles))
        await pins.cycle(3)
    else:
        if control != "early_response_rejected":
            selected_byte = session.select(spec["selected"])
            observer.selection_committed = True
            host.events.append(dict(event="selection_committed", cycle=pins.cycles,
                                    personality=spec["selected"], byte=selected_byte))
        else:
            # Deliberately violate selection-before-launch; the pin oracle must catch it.
            selected_byte = spec["written"]
        await host.launch("transmit", selected_byte)
        if control != "early_response_rejected":
            session.mark_launched()
        if control and control.startswith("late_switch_"):
            await wait_until(pins, lambda: observer.first_response_cycle is not None, 1000)
            alternate = "stop_commit" if spec["selected"] == "immediate" else "immediate"
            try:
                session.select(alternate)
            except (ValueError, RuntimeError) as error:
                late_rejection = str(error)
            assert late_rejection, "retired personality regained control"
            assert session.selected == spec["selected"]
            host.events.append(dict(event="late_switch_refused", cycle=pins.cycles,
                                    attempted=alternate, reason=late_rejection))
        await pins.advance_to_pause(5000)
        nack = (await host.snapshot("controller_nack")) & 1
        assert nack == 1
        if control != "early_response_rejected":
            session.observe_master_ack(nack, cycle=pins.cycles)
        observer.decision_open = False
        await host.routine("final_stop")
        if control != "early_response_rejected":
            session.observe_stop(cycle=pins.cycles)
        else:
            assert observer.violations, "early response mutation escaped the wire oracle"
            expected_rejection = True

    # In every session observe the scripted controller's actual final STOP and
    # completion before cleanup. Abort is still not a successful reply/recovery.
    await wait_until(pins, lambda: controller.done, 5000)
    assert any(event["event"] == "stop" for event in observer.events)
    end_status = pins.status()
    if not aborted and not expected_rejection:
        expected = (spec["written"] if spec["boundary"] == "stop"
                    or spec["selected"] == "immediate" else spec["initial"])
        assert selected_byte == expected
        assert_success_wire(observer, spec, expected)
        assert end_status["paused"] and not end_status["fault"] and not end_status["error"]
        assert pins.direction & 3 == 0
        assert not session.aborted
    if aborted:
        assert session.aborted and pins.direction & 3 == 0
        assert not observer.selection_committed
    record = dict(spec, passed=True, outcome="aborted" if aborted else
                  "expected_rejection" if expected_rejection else "completed",
                  expected_rejection=expected_rejection,
                  rejection_reasons=observer.violations if expected_rejection else [],
                  late_switch_rejection=late_rejection, proposal=proposal_record,
                  selected_byte=selected_byte, selection=plain(session.selected),
                  retired=plain(session.retired), states=plain(session.states()),
                  first_internal_divergence=plain(session.first_internal_divergence),
                  first_reply_divergence=plain(session.first_reply_divergence),
                  begin_cycle=begin, elapsed_clocks=pins.cycles - begin,
                  hold_begin=hold_begin, decision_delay=spec["delay"],
                  controller_completed=controller.done,
                  controller_reset_count=0, wire=observer.segments,
                  minimum_sda_setup_clocks=min(item["clocks"] for item in observer.sample_setups
                                               if item["clocks"] is not None),
                  end_status=end_status, released=not bool(pins.direction & 3),
                  public_rx=[event for event in host.events if event["event"] == "public_rx"],
                  trace="traces/" + trace_path.name,
                  program_sha256=hashlib.sha256(json.dumps(list(program.words)).encode()).hexdigest())
    trace = dict(case_id=spec["id"], transitions=observer.transitions,
                 wire_events=observer.events, wire_violations=observer.violations,
                 sample_setups=observer.sample_setups,
                 controller_events=controller.events, host_events=host.events,
                 model_history=plain(session.history))
    trace_path.write_text(json.dumps(plain(trace), indent=2) + "\n")
    # Cleanup happens strictly after the recorded completed/aborted session.
    pins.peer = None
    await pins.command(3, 0)
    return record


@cocotb.test()
async def semantic_breakpoint_public_pin_gate(dut):
    output = Path(os.environ["SEMANTIC_BREAKPOINT_OUTPUT"])
    output.parent.mkdir(parents=True, exist_ok=True)
    trace_dir = output.parent / "traces"
    trace_dir.mkdir(exist_ok=True)
    assert not output.exists(), "refuse to overwrite prior completed evidence"
    program = firmware()
    assert len(program.words) <= 64
    cases = []
    for spec in case_specs():
        path = trace_dir / (spec["id"] + ".json")
        assert not path.exists(), "refuse to overwrite prior case evidence"
        cases.append(await run_case(dut, spec, program, path))
    assert tuple(case["id"] for case in cases) == CASE_IDS
    assert sum(case["kind"] == "primary" for case in cases) == 22
    assert sum(case["kind"] == "control" for case in cases) == 6
    lookup = {case["id"]: case for case in cases}
    comparisons = []
    for case in cases:
        if case["kind"] != "primary" or case["mode"] != "paired":
            continue
        baseline_id = "fixed_%s_%s_%s" % (case["polarity"], case["selected"], case["boundary"])
        baseline = lookup[baseline_id]
        observed = [(segment["bytes"], segment["acks"]) for segment in case["wire"]]
        reference = [(segment["bytes"], segment["acks"]) for segment in baseline["wire"]]
        assert observed == reference, (case["id"], baseline_id)
        comparisons.append(dict(paired=case["id"], fixed=baseline_id, equal=True))
    result = dict(status="passed", cases=cases,
                  firmware=dict(words=list(program.words), labels=dict(program.labels)),
                  comparisons=comparisons,
                  scope="Unchanged RTL, public host loader/readback, independent resolved-pin controller and decoder; constructed byte-register semantics.",
                  limits=["Digital simulation only; no analog timing or physical interoperability.",
                          "Scripted bounded host selection; no human response-time claim.",
                          "Abort means output release and failed session, not peripheral rollback or controller recovery.",
                          "No originality, performance or special-hardware claim follows from passing."])
    output.write_text(json.dumps(plain(result), indent=2) + "\n")
