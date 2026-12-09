"""Native old/fixed EEPROM driver requests through unchanged public RTL pins.

The controller samples resolved ACKs and read bits. Device callbacks consume
public RX snapshots and confirmed wire boundaries. No simulation runs on import.
"""

import dataclasses
import json
import os
from pathlib import Path
import select
import subprocess

import cocotb

from test_programmable_output import Pins
from experiments.eeprom_breakpoint import EepromSession, StaleProposalError, firmware


CLOCKS_PER_MS = 20000
ADDRESS = 0x50


def plain(value):
    if dataclasses.is_dataclass(value):
        return plain(dataclasses.asdict(value))
    if isinstance(value, dict):
        return {str(key): plain(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [plain(item) for item in value]
    return value


def case_specs():
    cases = []
    for driver in ("old", "fixed"):
        for selected in ("instant", "busy"):
            for delay in (0, 4096):
                cases.append(dict(id="paired_%s_%s_%d" % (driver, selected, delay),
                                  kind="primary", mode="paired", driver=driver,
                                  selected=selected, delay=delay, sleep_ms=5,
                                  control=None))
    for driver in ("old", "fixed"):
        for selected in ("instant", "busy"):
            cases.append(dict(id="fixed_%s_%s" % (driver, selected), kind="primary",
                              mode="fixed", driver=driver, selected=selected,
                              delay=0, sleep_ms=5, control=None))
    for driver in ("old", "fixed"):
        cases.append(dict(id="normal_sleep_" + driver, kind="control", mode="paired",
                          driver=driver, selected="busy", delay=0, sleep_ms=1,
                          control="normal_sleep"))
    for name in ("stuck_busy_fixed", "ready_before_read_fixed", "early_ack_rejected",
                 "stale_choice_rejected"):
        cases.append(dict(id=name, kind="control", mode="paired", driver="fixed",
                          selected="busy", delay=40000 if name == "stale_choice_rejected" else 0,
                          sleep_ms=5, control=name))
    return cases


CASE_IDS = tuple(case["id"] for case in case_specs())


class Controller:
    """One HAL request; address NACK branches using the actual sampled wire."""

    def __init__(self, request):
        self.request = request
        self.actions = []
        self.index = -1
        self.remaining = 0
        self.wait_scl = False
        self.action_kind = None
        self.started = self.done = self.nacked = False
        self.acks, self.read_bits, self.read_bytes, self.events = [], [], [], []
        self._start()
        self._write(request["addr"] << 1)
        for value in request["tx"]:
            self._write(value)
        if request["op"] == "write_read":
            assert request["read_len"] == 1, "bounded one-byte random read"
            self._restart()
            self._write((request["addr"] << 1) | 1)
            self._read()
        else:
            assert request["op"] == "write"
        self._stop()

    def _add(self, value, count=100, wait_scl=False, kind=None):
        self.actions.append((value, count, wait_scl, kind))

    def _start(self):
        self._add(3, wait_scl=True)
        self._add(2, kind="start")
        self._add(0)

    def _restart(self):
        self._add(1)
        self._add(3, wait_scl=True)
        self._add(2, kind="repeated_start")
        self._add(0)

    def _stop(self):
        self._add(0)
        self._add(2, wait_scl=True)
        self._add(3, kind="stop")

    def _write(self, value):
        assert type(value) is int and 0 <= value <= 255
        for bit in range(7, -1, -1):
            sda = (value >> bit) & 1
            self._add(sda)
            self._add(sda | 2, wait_scl=True)
        self._add(1)
        self._add(3, wait_scl=True, kind="sample_ack")
        self._add(1)

    def _read(self):
        for unused in range(8):
            self._add(1)
            self._add(3, wait_scl=True, kind="sample_read")
        self._add(1)
        self._add(3, wait_scl=True)  # Controller NACKs its only requested byte.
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
        if self.remaining:
            return
        if self.action_kind == "sample_ack":
            bit = pins.resolved_pins() & 1
            self.acks.append(bit)
            self.events.append(dict(cycle=pins.cycles, event="sample_ack", bit=bit))
            if bit:
                self.nacked = True
                # No unsent byte from the HAL request may survive a wire NACK.
                self.actions = self.actions[:self.index + 1]
                self._add(1)
                self._stop()
        elif self.action_kind == "sample_read":
            bit = pins.resolved_pins() & 1
            self.read_bits.append(bit)
            self.events.append(dict(cycle=pins.cycles, event="sample_read", bit=bit))
            if len(self.read_bits) % 8 == 0:
                value = 0
                for item in self.read_bits[-8:]:
                    value = value * 2 + item
                self.read_bytes.append(value)
        self._next(pins)

    def _next(self, pins):
        self.index += 1
        if self.index == len(self.actions):
            self.done = True
            self.events.append(dict(cycle=pins.cycles, event="completed"))
            return
        value, self.remaining, self.wait_scl, self.action_kind = self.actions[self.index]
        pins.set_external(value, 3)
        self.events.append(dict(cycle=pins.cycles, event=self.action_kind or "phase",
                                drive=value, duration=self.remaining, wait_scl=self.wait_scl))


class WireObserver:
    """Independent edge decoder with a guard on each target response window."""

    def __init__(self):
        self.previous = 3
        self.last_record = None
        self.current = None
        self.bits = []
        self.last_sda_change = None
        self.last_scl_fall = None
        self.segments, self.events, self.transitions = [], [], []
        self.setups, self.target_holds, self.violations = [], [], []
        self.response = None
        self.rises = 0

    def open_response(self, kind, cycle):
        assert self.response is None
        self.response = dict(kind=kind, opened=cycle, authorized=False)
        self.events.append(dict(event="response_window", cycle=cycle, kind=kind))

    def authorize(self, cycle):
        assert self.response is not None and not self.response["authorized"]
        self.response["authorized"] = True
        self.events.append(dict(event="response_authorized", cycle=cycle,
                                kind=self.response["kind"]))

    def close_response(self):
        self.response = None

    def observe(self, pins, stage):
        value = pins.resolved_pins() & 3
        output, enable = pins.protocol_output & 3, pins.direction & 3
        assert not (output & enable), "target drove an open-drain line high"
        previous_enable = None if self.last_record is None else self.last_record[2]
        pending = self.response is not None and not self.response["authorized"]
        record = (value, output, enable, pins.external_value & 3, pending)
        if record != self.last_record:
            self.transitions.append(dict(cycle=pins.cycles, stage=stage, resolved=value,
                                         target_output=output, target_enable=enable,
                                         controller_drive=pins.external_value & 3,
                                         awaiting_authorization=pending))
            self.last_record = record
        if pending and enable & 1:
            self._violate(pins, "target SDA driven before response authorization")
        if pending and value & 2:
            self._violate(pins, "target clock released before response authorization")
        old_sda, old_scl = self.previous & 1, self.previous & 2
        sda, scl = value & 1, value & 2
        if old_scl and not scl:
            self.last_scl_fall = pins.cycles
        if old_sda != sda:
            self.last_sda_change = pins.cycles
            if previous_enable is not None and (previous_enable ^ enable) & 1:
                hold = None if self.last_scl_fall is None else pins.cycles - self.last_scl_fall
                self.target_holds.append(dict(cycle=pins.cycles, clocks=hold))
                if scl or hold is None or hold < 6:
                    self._violate(pins, "target SDA hold below six core clocks after SCL fall")
        if old_scl and scl and old_sda != sda:
            if self.current is not None:
                self.current["trailing_boundary_bits"] = list(self.bits)
            if not sda:
                self.current = dict(start_cycle=pins.cycles, bytes=[], acks=[],
                                    byte_cycles=[], trailing_boundary_bits=[])
                self.segments.append(self.current)
                self.events.append(dict(cycle=pins.cycles, event="start"))
                self.bits = []
            else:
                if self.current is not None:
                    self.current["stop_cycle"] = pins.cycles
                self.events.append(dict(cycle=pins.cycles, event="stop"))
                self.current, self.bits = None, []
        elif not old_scl and scl:
            self.rises += 1
            if self.current is not None:
                setup = None if self.last_sda_change is None else pins.cycles - self.last_sda_change
                self.setups.append(dict(cycle=pins.cycles, clocks=setup))
                if setup is not None and setup < 6:
                    self._violate(pins, "SDA setup below six core clocks at SCL rise")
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
    def __init__(self, pins, program):
        self.pins, self.program, self.events = pins, program, []

    async def command(self, code, value):
        before = self.pins.cycles
        await self.pins.command(code, value)
        status = self.pins.status()
        self.events.append(dict(event="command", start=before, cycle=self.pins.cycles,
                                command=code, value=value, status=status))
        assert not status["error"] and not status["fault"], status

    async def staged(self, register, value):
        await self.command(1, value)
        await self.command(3, register)

    async def launch(self, name, value=None, before_resume=None):
        assert self.pins.status()["paused"], self.pins.status()
        if value is not None:
            await self.staged(6, int(format(value, "08b")[::-1], 2))
        await self.staged(7, self.program.labels[name])
        if before_resume is not None:
            before_resume()
        await self.command(3, 5)
        self.events.append(dict(event="routine_launch", cycle=self.pins.cycles, name=name))

    async def routine(self, name, value=None):
        await self.launch(name, value)
        await self.pins.advance_to_pause(20000)
        self.events.append(dict(event="routine_pause", cycle=self.pins.cycles, name=name))

    async def snapshot(self, label):
        value = await self.pins.read_rx()
        self.events.append(dict(event="public_rx", cycle=self.pins.cycles,
                                label=label, value=value))
        return value


async def wait_until(pins, condition, limit=20000):
    for unused in range(limit):
        if condition():
            return
        assert not pins.status()["fault"], "whole-session watchdog expired"
        await pins.cycle()
    raise AssertionError("declared controller completion bound exceeded")


class ExpectedRejection(Exception):
    pass


class Experiment:
    def __init__(self, pins, program, spec):
        self.pins, self.program, self.spec = pins, program, spec
        self.observer = WireObserver()
        self.host = Host(pins, program)
        personalities = ((spec["selected"],) if spec["mode"] == "fixed"
                         else ("instant", "busy"))
        self.session = EepromSession(personalities=personalities,
                                     busy_forever=spec["control"] == "stuck_busy_fixed",
                                     initial=0x35)
        self.controller = None
        self.controllers, self.transfers, self.responses = [], [], []
        self.decision_seen = False
        self.rejection_reason = None

    def peer(self, pins):
        self.observer.observe(pins, "rtl")
        if self.controller is not None:
            self.controller.step(pins)
        self.observer.observe(pins, "controller")

    def latest_boundary(self, kind):
        return next(event["cycle"] for event in reversed(self.observer.events)
                    if event["event"] == kind)

    async def receive(self, label):
        await self.host.routine("receive")
        value = await self.host.snapshot(label)
        self.session.observe_byte(value, self.pins.cycles)
        return value

    async def respond(self, kind):
        assert self.pins.direction & 3 == 2
        assert self.pins.resolved_pins() & 3 == 1
        self.observer.open_response(kind, self.pins.cycles)
        proposal = (self.session.prepare_ack(self.pins.cycles) if kind == "ack"
                    else self.session.prepare_read(self.pins.cycles))
        record = dict(cycle=self.pins.cycles, proposal=plain(proposal),
                      divergent=proposal.divergent, held_rises=self.observer.rises,
                      decision_delay=0)
        self.responses.append(record)
        selected_name = None
        if proposal.divergent:
            assert not self.decision_seen, "retired model returned to control"
            self.decision_seen = True
            assert kind == "ack", "expected first disagreement is address ACK"
            record["decision_delay"] = self.spec["delay"]
            await self.pins.cycle(self.spec["delay"])
            assert self.observer.rises == record["held_rises"], "SCL advanced in decision hold"
            assert not self.observer.violations, self.observer.violations
            if self.spec["control"] == "early_ack_rejected":
                # Mutation: use the real public frontend to launch an ungranted ACK.
                await self.host.routine("ack")
                reasons = [item["reason"] for item in self.observer.violations]
                assert "target SDA driven before response authorization" in reasons, reasons
                self.rejection_reason = "; ".join(reasons)
                raise ExpectedRejection(self.rejection_reason)
            selected_name = self.spec["selected"]
            if self.spec["control"] == "stale_choice_rejected":
                try:
                    self.session.authorize(proposal, selected_name, self.pins.cycles)
                except StaleProposalError as error:
                    self.rejection_reason = str(error)
                    assert self.rejection_reason
                    record["stale_rejection"] = self.rejection_reason
                    record["states_after_hold"] = plain(self.session.states())
                    assert self.observer.rises == record["held_rises"]
                    raise ExpectedRejection(self.rejection_reason)
                raise AssertionError("stale address response was authorized")

        grant = self.session.authorize(proposal, selected_name, self.pins.cycles)
        record["grant"] = plain(grant)
        record["authorized_cycle"] = self.pins.cycles
        record["selected"] = self.session.selected

        def launch_authorized():
            # Staging itself is not permission to put a response on the bus.
            # The model checks freshness after staging and before public RESUME.
            self.session.mark_launched(grant, self.pins.cycles)
            self.observer.authorize(self.pins.cycles)
            record["launch_cycle"] = self.pins.cycles

        if kind == "ack":
            assert grant.value in (0, 1)
            await self.host.launch("ack" if grant.value == 0 else "nack",
                                   before_resume=launch_authorized)
            await self.pins.advance_to_pause(10000)
            self.observer.close_response()
            return grant.value
        await self.host.launch("transmit", grant.value, before_resume=launch_authorized)
        await self.pins.advance_to_pause(10000)
        nack = (await self.host.snapshot("controller_nack")) & 1
        self.session.observe_master_ack(nack, self.pins.cycles)
        assert nack == 1
        self.observer.close_response()
        return grant.value

    async def finish_stop(self, previous_stops):
        await self.host.routine("final_stop")
        stops = [event for event in self.observer.events if event["event"] == "stop"]
        assert len(stops) == previous_stops + 1, "public frontend did not confirm one wire STOP"
        self.session.observe_stop(stops[-1]["cycle"])
        self.host.events.append(dict(event="confirmed_wire_stop", cycle=self.pins.cycles,
                                     wire_cycle=stops[-1]["cycle"]))
        await wait_until(self.pins, lambda: self.controller.done)
        assert self.pins.direction & 3 == 0

    async def transfer(self, request):
        assert request["addr"] == ADDRESS
        assert request["tx"] == ([3, 0xCA] if request["op"] == "write" else [3])
        assert self.controller is None or self.controller.done
        first_segment = len(self.observer.segments)
        previous_stops = sum(event["event"] == "stop" for event in self.observer.events)
        # Re-enter only the firmware routine; the core LIMIT is never restarted.
        await self.host.launch("start")
        self.controller = Controller(request)
        self.controllers.append(self.controller)
        await self.pins.advance_to_pause(20000)
        address = await self.host.snapshot("write_address")
        self.session.observe_start(self.latest_boundary("start"))
        self.session.observe_byte(address, self.pins.cycles)
        assert address == ADDRESS << 1
        address_ack = await self.respond("ack")
        if address_ack == 0:
            for index in range(len(request["tx"])):
                await self.receive("write_payload_%d" % index)
                assert await self.respond("ack") == 0
            if request["op"] == "write_read":
                await self.host.routine("boundary")
                self.session.observe_start(self.latest_boundary("start"))
                address = await self.receive("read_address")
                assert address == (ADDRESS << 1) | 1
                address_ack = await self.respond("ack")
                if address_ack == 0:
                    await self.respond("read")
        await self.finish_stop(previous_stops)
        assert not self.observer.violations, self.observer.violations
        wire = self.observer.segments[first_segment:]
        self.validate_transfer(request, self.controller, wire)
        result = -5 if self.controller.nacked else 0
        data = self.controller.read_bytes
        assert len(data) == (int(request["op"] == "write_read" and result == 0))
        record = dict(request=request, result=result, sampled_acks=list(self.controller.acks),
                      sampled_read_bytes=list(data), wire=plain(wire),
                      completed_cycle=self.pins.cycles)
        self.transfers.append(record)
        # C receives only the controller's resolved-wire observations.
        return result, data[0] if data else 0

    @staticmethod
    def validate_transfer(request, controller, segments):
        assert segments and "stop_cycle" in segments[-1]
        wire_acks = []
        for segment in segments:
            address = segment["bytes"][0]
            if not address & 1:
                wire_acks.extend(segment["acks"])
            else:
                wire_acks.append(segment["acks"][0])
        assert wire_acks == controller.acks, (wire_acks, controller.acks)
        if controller.nacked:
            assert not controller.read_bytes
            assert segments[-1]["acks"][-1] == 1
            assert segments[0]["bytes"] == [ADDRESS << 1], segments
            assert len(segments) == 1
        elif request["op"] == "write":
            assert len(segments) == 1
            assert segments[0]["bytes"] == [ADDRESS << 1] + request["tx"]
            assert segments[0]["acks"] == [0, 0, 0]
        else:
            assert len(segments) == 2
            assert "stop_cycle" not in segments[0]
            assert segments[0]["bytes"] == [ADDRESS << 1] + request["tx"]
            assert segments[0]["acks"] == [0, 0]
            assert segments[1]["bytes"] == [(ADDRESS << 1) | 1] + controller.read_bytes
            assert segments[1]["acks"] == [0, 1]
        for segment in segments:
            expected = [0] if "stop_cycle" in segment else [1]
            assert segment["trailing_boundary_bits"] == expected, segment

    def trace(self, ipc, final):
        return dict(case_id=self.spec["id"], transitions=self.observer.transitions,
                    wire_events=self.observer.events, wire_violations=self.observer.violations,
                    sample_setups=self.observer.setups, target_holds=self.observer.target_holds,
                    host_events=self.host.events,
                    controller_events=[controller.events for controller in self.controllers],
                    driver_ipc=ipc, driver_final=final, responses=plain(self.responses),
                    model_history=plain(self.session.history),
                    model_states=plain(self.session.states()))


def helper_request(process):
    ready, unused_w, unused_x = select.select([process.stdout], [], [], 5)
    assert ready, "native helper produced no request within five seconds"
    line = process.stdout.readline()
    assert line, "native helper ended before final result"
    request = json.loads(line)
    assert isinstance(request, dict) and "op" in request
    return request


def helper_reply(process, text):
    process.stdin.write(text + "\n")
    process.stdin.flush()


async def run_case(dut, spec, program, executable, trace_path):
    pins = Pins(dut)
    pins.input_override = None
    pins.set_external(3, 3)
    await pins.reset()
    await pins.load(program.words)
    await pins.start(program.words, model=False)
    begin = pins.cycles
    experiment = Experiment(pins, program, spec)
    pins.peer = experiment.peer
    await pins.advance_to_pause(1000)
    ipc, final, failure = [], None, None
    process = subprocess.Popen([str(executable)], stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               text=True, bufsize=1)
    expected_rejection = False
    try:
        for unused in range(256):
            request = helper_request(process)
            ipc.append(dict(cycle=pins.cycles, direction="request", payload=request))
            op = request["op"]
            if op == "final":
                final = request
                process.wait(timeout=5)
                assert process.returncode == 0, process.stderr.read()
                break
            if op == "time":
                response = "TIME %d" % ((pins.cycles - begin) // CLOCKS_PER_MS)
            elif op == "sleep":
                assert request["request_ms"] == 1
                start = pins.cycles
                await pins.cycle(spec["sleep_ms"] * CLOCKS_PER_MS)
                experiment.session.advance(pins.cycles)
                assert not pins.status()["fault"], "watchdog expired during scheduler sleep"
                response = "SLEEP %d" % ((pins.cycles - begin) // CLOCKS_PER_MS)
                ipc.append(dict(cycle=pins.cycles, direction="scheduler",
                                requested_ms=1, actual_clocks=pins.cycles - start))
            elif op in ("write", "write_read"):
                result, byte = await experiment.transfer(request)
                if op == "write" and spec["control"] == "ready_before_read_fixed":
                    start = pins.cycles
                    await pins.cycle(4 * CLOCKS_PER_MS)
                    experiment.session.advance(pins.cycles)
                    ipc.append(dict(cycle=pins.cycles, direction="fixture_delay",
                                    actual_clocks=pins.cycles - start,
                                    reason="allow programming before C read begins"))
                response = "IO %d %d %d" % (result, (pins.cycles - begin) // CLOCKS_PER_MS, byte)
            else:
                raise AssertionError("unexpected native helper operation: " + str(request))
            ipc.append(dict(cycle=pins.cycles, direction="reply", payload=response))
            helper_reply(process, response)
        else:
            raise AssertionError("native helper request bound exceeded")
    except ExpectedRejection as error:
        expected_rejection = True
        experiment.session.abort(str(error), pins.cycles, source="host_abort")
    except BaseException as error:
        failure = repr(error)
        raise
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        stderr = process.stderr.read()
        trace = experiment.trace(ipc, final)
        trace.update(failure=failure, helper_returncode=process.returncode, helper_stderr=stderr)
        trace_path.write_text(json.dumps(plain(trace), indent=2) + "\n")
        process.stdin.close()
        process.stdout.close()
        process.stderr.close()

    session, observer = experiment.session, experiment.observer
    end_status = pins.status()
    assert not end_status["fault"] and not end_status["error"], end_status
    assert pins.cycles - begin < 262144, "whole-case execution exceeded fixed watchdog budget"
    if expected_rejection:
        assert spec["control"] in ("early_ack_rejected", "stale_choice_rejected")
        assert final is None and experiment.rejection_reason
        outcome = "expected_rejection"
    else:
        assert final is not None and final["variant"] == spec["driver"], final
        assert final["write_ret"] == 1 and final["read_called"]
        expected_error = (spec["control"] == "stuck_busy_fixed" or
                          (spec["control"] is None and spec["selected"] == "busy"
                           and spec["driver"] == "old"))
        assert final["read_ret"] == (-5 if expected_error else 0), final
        assert final["read_byte"] == (0x35 if expected_error else 0xCA), final
        assert final["write_attempts"] == 1
        actual_reads = [transfer for transfer in experiment.transfers
                        if transfer["request"]["op"] == "write_read"]
        assert final["read_attempts"] == len(actual_reads)
        assert final["sleep_calls"] == sum(item["direction"] == "scheduler" for item in ipc)
        if spec["control"] is None:
            expected_attempts = 2 if spec["driver"] == "fixed" and spec["selected"] == "busy" else 1
            assert final["read_attempts"] == expected_attempts
            assert final["sleep_calls"] == int(spec["selected"] == "busy")
        if spec["control"] == "normal_sleep":
            assert final["read_attempts"] >= 2 and final["sleep_calls"] >= 1
        if spec["control"] == "stuck_busy_fixed":
            assert final["read_attempts"] == 2 and final["sleep_calls"] == 1
        if spec["control"] == "ready_before_read_fixed":
            assert not experiment.decision_seen and session.selected is None
            assert final["read_attempts"] == 1 and final["sleep_calls"] == 0
        if spec["mode"] == "paired" and spec["control"] != "ready_before_read_fixed":
            assert experiment.decision_seen and session.selected == spec["selected"]
        assert not observer.violations
        assert pins.direction & 3 == 0
        outcome = "driver_error" if expected_error else "completed"

    record = dict(spec, passed=True, outcome=outcome, driver_final=final,
                  rejection_reason=experiment.rejection_reason,
                  expected_rejection=expected_rejection,
                  wire=plain(observer.segments), transfers=plain(experiment.transfers),
                  source_version=spec["driver"], selected_model=session.selected,
                  retired=plain(session.retired), model_states=plain(session.states()),
                  model_history=plain(session.history), responses=plain(experiment.responses),
                  first_reply_divergence=plain(session.first_reply_divergence),
                  begin_cycle=begin, elapsed_clocks=pins.cycles - begin,
                  controller_reset_count=0, controller_completed=bool(experiment.controller.done),
                  end_status=end_status, released=not bool(pins.direction & 3),
                  minimum_sda_setup_clocks=min(item["clocks"] for item in observer.setups
                                               if item["clocks"] is not None),
                  minimum_target_sda_hold_clocks=min(item["clocks"] for item in observer.target_holds
                                                    if item["clocks"] is not None),
                  public_rx=[item for item in experiment.host.events if item["event"] == "public_rx"],
                  trace="traces/" + trace_path.name)
    # Public STOP is cleanup only after recording this completed/error/rejected case.
    pins.peer = None
    await pins.command(3, 0)
    return record


@cocotb.test()
async def eeprom_breakpoint_public_pin_gate(dut):
    output = Path(os.environ["EEPROM_BREAKPOINT_OUTPUT"])
    manifest = json.loads(Path(os.environ["EEPROM_BREAKPOINT_DRIVERS"]).read_text())
    output.parent.mkdir(parents=True, exist_ok=True)
    trace_dir = output.parent / "traces"
    trace_dir.mkdir(exist_ok=True)
    assert not output.exists(), "refuse to overwrite prior evidence"
    program = firmware()
    assert len(program.words) <= 64
    cases = []
    for spec in case_specs():
        trace_path = trace_dir / (spec["id"] + ".json")
        assert not trace_path.exists(), "refuse to overwrite earlier case trace"
        cases.append(await run_case(dut, spec, program, manifest["paths"][spec["driver"]], trace_path))
        print("EEPROM_CASE " + spec["id"] + " " + cases[-1]["outcome"], flush=True)
    assert tuple(case["id"] for case in cases) == CASE_IDS
    assert len(cases) == 18
    lookup = {case["id"]: case for case in cases}
    comparisons = []
    for case in cases:
        if case["kind"] != "primary" or case["mode"] != "paired":
            continue
        reference_id = "fixed_%s_%s" % (case["driver"], case["selected"])
        reference = lookup[reference_id]
        for key in ("write_ret", "read_ret", "read_byte", "write_attempts", "read_attempts", "sleep_calls"):
            assert case["driver_final"][key] == reference["driver_final"][key], (case["id"], key)
        wire = [(segment["bytes"], segment["acks"]) for segment in case["wire"]]
        baseline = [(segment["bytes"], segment["acks"]) for segment in reference["wire"]]
        assert wire == baseline, (case["id"], reference_id)
        comparisons.append(dict(paired=case["id"], fixed=reference_id, equal=True))
    result = dict(status="passed", cases=cases, comparisons=comparisons,
                  firmware=dict(words=list(program.words), labels=dict(program.labels)),
                  scope="Native authentic old/fixed Zephyr functions; public-pin unchanged RTL; bounded host-assisted EEPROM models.",
                  limits=["Digital simulation; no physical device or target-CPU/Zephyr kernel execution.",
                          "2 ms programming and 5 ms scheduler sleep are explicit test conditions.",
                          "Host helper dispatches firmware from declared transfer framing; models consume observed RX/boundaries.",
                          "No distinct bug-finding-power or competition-selection claim follows."])
    output.write_text(json.dumps(plain(result), indent=2) + "\n")
