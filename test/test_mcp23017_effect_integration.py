"""Exact Linux read requests serviced through public programmable-ASIC pins.

Two-byte register reads, one configured GPIO input, explicit controller timing.
The host supplies model selection; the loaded firmware applies the IRQ effect.
This is neither a Linux-kernel execution nor an uninstrumented MCP23017 clone.
"""

import dataclasses
import json
import os
from pathlib import Path
import select
import subprocess

import cocotb

from experiments.mcp23017_effect_firmware import firmware
from experiments.mcp23017_effect_model import Mcp23017Session, StaleProposalError
from test_eeprom_breakpoint import Controller, Host, WireObserver, plain, wait_until
from test_programmable_output import Pins


class Controller2(Controller):
    """Same ordinary controller, with ACK after A and NACK after B."""

    def __init__(self, request):
        super().__init__(dict(addr=0x20, tx=[request["register"]],
                              op="write_read", read_len=1))
        self.request = request
        self.policy = 0

    def _read(self):
        for byte in range(2):
            for _ in range(8):
                self._add(1)
                self._add(3, wait_scl=True, kind="sample_read")
            ack_sda = int(byte == 1)
            self._add(ack_sda)
            self._add(ack_sda | 2, wait_scl=True)
            self._add(1)

    def _next(self, pins):
        super()._next(pins)
        pins.set_external((pins.external_value & 3) | (self.policy << 3), 11)

    def choose(self, pins, clear):
        self.policy = int(clear)
        pins.set_external((pins.external_value & 3) | (self.policy << 3), 11)


class NativeLines:
    """Unbuffered pipe reader; retains multiple flushed lines in one OS read."""

    def __init__(self, command):
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        self.buffer = b""

    def read(self):
        while b"\n" not in self.buffer:
            ready, _, _ = select.select([self.process.stdout], [], [], 5)
            assert ready, "native read path stalled"
            chunk = os.read(self.process.stdout.fileno(), 65536)
            assert chunk, "native read path ended without final record"
            self.buffer += chunk
        line, self.buffer = self.buffer.split(b"\n", 1)
        return json.loads(line)

    def reply(self, values):
        self.process.stdin.write((" ".join(map(str, values)) + "\n").encode())

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        stderr = self.process.stderr.read().decode()
        for stream in (self.process.stdin, self.process.stdout, self.process.stderr):
            stream.close()
        return stderr


class EffectTransfer:
    def __init__(self, pins, program, spec):
        self.pins, self.program, self.spec = pins, program, spec
        self.host = Host(pins, program)
        self.wire = WireObserver()
        personalities = ((spec["selected"],) if spec["mode"] == "fixed" else
                         ("read_clears_irq", "nonclearing_mock"))
        self.session = Mcp23017Session(personalities=personalities, max_hold_cycles=4096)
        self.controller = None
        self.controllers, self.responses, self.transfers = [], [], []
        self.irq_edges, self.effect_edges, self.pin_changes = [], [], []
        self.active = None
        self.previous = pins.resolved_pins()
        self.last_pin_record = None
        self.expected_irq = 1
        self.irq_deadline = None
        self.initializing = False
        self.rejection = None

    def observe(self, stage):
        p = self.pins
        value = p.resolved_pins()
        old_scl, scl = self.previous & 2, value & 2
        old_irq, irq = (self.previous >> 2) & 1, (value >> 2) & 1
        record = (value, p.protocol_output, p.direction, p.external_value)
        if record != self.last_pin_record:
            self.pin_changes.append(dict(cycle=p.cycles, stage=stage,
                resolved=value, output=p.protocol_output, enable=p.direction,
                external=p.external_value, mask=p.external_mask))
            self.last_pin_record = record
        if old_irq != irq:
            self.irq_edges.append(dict(cycle=p.cycles, level=irq, initializing=self.initializing))
        if self.active is not None:
            active, grant = self.active, self.active["grant"]
            if not old_scl and scl and active["bits"] < 8:
                self.session.observed_data_bit(grant, value & 1, p.cycles)
                active["bits"] += 1
            elif old_scl and not scl and active["bits"] == 8:
                self.session.observe_terminal_edge(grant, p.cycles, "falling")
                effect = self.session.commit_byte(grant, p.cycles, active["byte_index"])
                self.expected_irq = effect.irq_level_after
                self.irq_deadline = (p.cycles + 12 if
                    effect.irq_before and not effect.irq_after else None)
                self.effect_edges.append(dict(cycle=p.cycles, effect=plain(effect),
                                              grant=plain(grant)))
                self.active = None
        if not self.initializing:
            assert p.direction & 4, "IRQ output was accidentally released by a bus DIR command"
            if irq != self.expected_irq:
                assert (self.irq_deadline is not None and p.cycles <= self.irq_deadline
                        and irq == 0 and self.expected_irq == 1), (
                            "unexpected or late IRQ effect", p.cycles, irq, self.expected_irq)
            else:
                # Once high is observed, another low pulse cannot reuse the grace window.
                self.irq_deadline = None
        self.previous = value

    def peer(self, pins):
        self.wire.observe(pins, "rtl")
        self.observe("rtl")
        if self.controller is not None:
            self.controller.step(pins)
        self.wire.observe(pins, "controller")
        self.observe("controller")

    async def inject(self):
        # The modeled GPIO change is staged into the engine during setup.
        # There is no physical GP input pin or input-to-IRQ latency claim.
        self.initializing = True
        await self.host.routine("irq_assert")
        self.session.observe_input(1, self.pins.cycles)
        self.expected_irq = 0
        self.irq_deadline = None
        self.initializing = False
        assert not self.pins.resolved_pins() & 4

    async def receive(self, label):
        await self.host.routine("receive")
        return await self.host.snapshot(label)

    async def ack(self):
        await self.host.routine("ack")

    async def transmit(self, byte_index):
        p = self.pins
        proposal = self.session.prepare_byte(p.cycles)
        response = dict(proposal=plain(proposal), data_divergent=proposal.data_divergent,
                        effect_divergent=proposal.effect_divergent, start_cycle=p.cycles)
        self.responses.append(response)
        self.wire.open_response("read", p.cycles)
        if proposal.divergent:
            assert not proposal.data_divergent and proposal.effect_divergent
            held_rises = self.wire.rises
            held_commits = len(self.session.commits)
            delay = self.spec["delay"]
            await p.cycle(delay)
            assert self.wire.rises == held_rises
            if self.spec.get("control") == "stale":
                self.session.observe_input(0, p.cycles)
                await p.cycle(10)
                self.session.observe_input(1, p.cycles)
                try:
                    self.session.authorize(proposal, self.spec["selected"], p.cycles)
                except StaleProposalError as error:
                    self.rejection = str(error)
                    response["stale_rejection"] = self.rejection
                    assert self.wire.rises == held_rises
                    assert not p.resolved_pins() & 4
                    assert not self.wire.violations, self.wire.violations
                    assert len(self.session.commits) == held_commits
                    assert self.active is None
                    raise ExpectedStale(self.rejection)
                raise AssertionError("stale effect was authorized")
        selected = self.spec["selected"] if proposal.divergent else None
        grant = self.session.authorize(proposal, selected, p.cycles)
        response["grant"] = plain(grant)
        clear = grant.effect.irq_before and not grant.effect.irq_after
        self.controller.choose(p, clear)

        def launch():
            self.session.launch_byte(grant, p.cycles)
            self.active = dict(grant=grant, bits=0, byte_index=byte_index)
            self.wire.authorize(p.cycles)
            response["launch_cycle"] = p.cycles

        await self.host.launch("transmit", grant.value, before_resume=launch)
        await p.advance_to_pause(20000)
        assert self.active is None, "program paused before data effect boundary"
        ack = (await self.host.snapshot("master_ack")) & 1
        assert ack == byte_index, (ack, byte_index)
        assert (p.resolved_pins() >> 2) & 1 == self.session.irq_level
        self.wire.close_response()

    async def transfer(self, request):
        p = self.pins
        assert request["count"] == 2 and request["register"] % 2 == 0
        assert self.controller is None or self.controller.done
        first_segment = len(self.wire.segments)
        stop_count = sum(e["event"] == "stop" for e in self.wire.events)
        await self.host.launch("start")
        self.controller = Controller2(request)
        self.controllers.append(self.controller)
        await p.advance_to_pause(20000)
        assert await self.host.snapshot("address_write") == 0x40
        await self.ack()
        register = await self.receive("register")
        assert register == request["register"]
        await self.ack()
        await self.host.routine("boundary")
        assert await self.receive("address_read") == 0x41
        await self.ack()
        self.session.begin_read(register, p.cycles)
        for byte_index in range(2):
            await self.transmit(byte_index)
        await self.host.routine("final_stop")
        await wait_until(p, lambda: self.controller.done)
        assert sum(e["event"] == "stop" for e in self.wire.events) == stop_count + 1
        assert p.direction & 3 == 0
        self.session.finish_read(p.cycles)
        wire = self.wire.segments[first_segment:]
        data = self.controller.read_bytes
        assert len(data) == 2
        assert len(wire) == 2
        assert wire[0]["bytes"] == [0x40, register] and wire[0]["acks"] == [0, 0]
        assert wire[1]["bytes"] == [0x41] + data and wire[1]["acks"] == [0, 0, 1]
        assert not self.wire.violations, self.wire.violations
        result = dict(request=request, sampled_bytes=list(data),
                      irq_pending=int(not ((p.resolved_pins() >> 2) & 1)), wire=plain(wire))
        self.transfers.append(result)
        return list(data) + [result["irq_pending"]]

    def trace(self):
        return dict(responses=self.responses, transfers=self.transfers,
            irq_edges=self.irq_edges, effect_edges=self.effect_edges,
            pin_changes=self.pin_changes, model_history=plain(self.session.history),
            wire_events=self.wire.events, wire_violations=self.wire.violations,
            host_events=self.host.events,
            controller_events=[c.events for c in self.controllers],
            rejection=self.rejection)


class ExpectedStale(Exception):
    pass


@cocotb.test()
async def diagnostic_read_effect_public_pins(dut):
    output = Path(os.environ["MCP_EFFECT_OUTPUT"])
    plan = json.loads((output / "plan.json").read_text())
    executable = output / "native" / "native_debugfs"
    (output / "traces").mkdir()
    rows = []
    for spec in plan["cases"]:
        pins = Pins(dut)
        pins.set_external(3, 11)
        await pins.reset()
        program = firmware()
        await pins.load(program.words)
        await pins.start(program.words, model=False)
        await pins.advance_to_pause(1000)
        experiment = EffectTransfer(pins, program, spec)
        pins.peer = experiment.peer
        begin = pins.cycles
        native = NativeLines([str(executable), spec["driver"], spec["dump"],
                              spec["event"], "stdio", spec["selected"]])
        ipc, final, failure, rejected = [], None, None, False
        try:
            for _ in range(256):
                row = native.read()
                ipc.append(dict(cycle=pins.cycles, direction="request", payload=row))
                if row["kind"] == "input_event":
                    await experiment.inject()
                elif row["kind"] == "bus_read_request":
                    values = await experiment.transfer(row)
                    native.reply(values)
                    ipc.append(dict(cycle=pins.cycles, direction="reply", payload=values))
                elif row["kind"] == "summary":
                    final = row
                    native.process.wait(timeout=5)
                    assert native.process.returncode == 0
                    break
            else:
                raise AssertionError("native request budget exceeded")
        except ExpectedStale:
            rejected = True
        except Exception as error:
            failure = repr(error)
        finally:
            stderr = native.close()
            trace = experiment.trace()
            trace.update(native_ipc=ipc, native_final=final, failure=failure,
                         native_stderr=stderr, native_returncode=native.process.returncode,
                         expected_rejection=rejected)
            path = output / "traces" / (spec["id"] + ".json")
            path.write_text(json.dumps(plain(trace), indent=2) + "\n")
            rows.append(dict(spec=spec, trace=str(path.relative_to(output)), final=final,
                failure=failure, expected_rejection=rejected, elapsed_cycles=pins.cycles-begin))
            (output / "observations.json").write_text(json.dumps(rows, indent=2)+"\n")
            pins.peer = None
            await pins.command(3, 0)
        assert failure is None, failure
        print("MCP_EFFECT_OBSERVED " + spec["id"], flush=True)
