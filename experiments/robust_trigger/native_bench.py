# SPDX-License-Identifier: Apache-2.0
"""Continuous trigger execution, isolated prefix, then unchanged native peer.

The prefix is resolved-wire qualification traffic, NOT MCP-generated replies.
An MCP peer is constructed once before loading, kept bus-isolated through the
prefix, and connected at an idle bus without reset or state restoration. The
same fixture is used for both implementations. Native computation consumes no
simulation time; reads and IRQ queries each receive 5 us of explicit idle.
"""
import copy
import json
import os
from pathlib import Path

import cocotb
from cocotb.triggers import Timer
from cocotb.utils import get_sim_time

from experiments.mcp23017_autonomous.bench import NativeLines
from experiments.mcp23017_autonomous.peer import Controller, Mcp23017
from experiments.robust_trigger.stimulus import generate


def now():
    return int(get_sim_time(unit="ps"))


class Ports:
    """Public-port loader only; no reads of internal RTL state."""
    def __init__(self, dut, implementation):
        self.dut, self.implementation = dut, implementation
        self.half = 25000 if implementation == "ours" else 10000
        self.request = self.host_bits = 0
        dut.clk.value = 0
        dut.rst_n.value = 0
        dut.ena.value = 1
        dut.ui_in.value = 0
        dut.uio_in.value = 0xB0 if implementation == "ours" else 11

    def drive_idle(self):
        self.dut.uio_in.value = (0xB0 | self.host_bits) if self.implementation == "ours" else 11

    async def cycle(self, count=1):
        for _ in range(count):
            self.dut.clk.value = 0
            self.drive_idle()
            await Timer(self.half, unit="ps")
            self.dut.clk.value = 1
            await Timer(self.half, unit="ps")

    async def host(self, command, value):
        if self.implementation == "ours":
            self.dut.ui_in.value = value
            self.host_bits = command << 1 | self.request
            await self.cycle()
            self.request ^= 1
            self.host_bits = command << 1 | self.request
        else:
            self.request ^= 1
            self.dut.ui_in.value = self.request << 7 | command << 4 | value
        for _ in range(30):
            await self.cycle()
            ack = (int(self.dut.uio_out.value) >> 3) & 1 if self.implementation == "ours" else (int(self.dut.uo_out.value) >> 4) & 1
            if ack == self.request:
                return
        raise AssertionError("public loader timeout")

    async def write(self, address, value):
        await self.host(0, address & 15)
        await self.host(1, address >> 4)
        await self.host(2, value & 15)
        await self.host(3, value >> 4)

    async def load(self, program):
        await self.cycle(6)
        self.dut.rst_n.value = 1
        await self.cycle(5)
        if self.implementation == "ours":
            await self.host(3, 2)
            await self.host(0, 0)
            for word in program["engines"][0]["words"]:
                await self.host(1, word & 255)
                await self.host(2, word >> 8)
            await self.host(3, 1)
        else:
            for index, engine in enumerate(program["engines"]):
                base = index * 128
                await self.write(base, 0)
                for register, value in engine["register_writes"]:
                    await self.write(base + register, value)
                await self.write(base + 2, 0)
                for word in engine["words"]:
                    for register, shift in ((3, 0), (4, 8), (5, 16)):
                        await self.write(base + register, (word >> shift) & 255)
            await self.write(program["arm"]["address"], program["arm"]["value"])
        self.arm_command_end_ps = now()
        self.dut.clk.value = 0
        await Timer(1, unit="ps")


class Simulation:
    def __init__(self, ports, spec, target):
        self.ports, self.dut, self.spec, self.target = ports, ports.dut, spec, target
        self.controller = None
        self.connected = False
        self.prefix_drive = 3
        self.sda = self.scl = self.irq_n = 1
        self.gpa0 = 0
        self.controller_epoch_ps = ports.arm_command_end_ps + 1
        self.next_edge = now() + ports.half
        self.next_controller = None
        self.host_data = int(self.dut.ui_in.value)
        self.host_bits = ports.host_bits
        self.pin_rows, self.transfers = [], []
        self.last_record = None
        self.armed_ps = None
        self.prefix_begin_ps = self.handoff_ps = None
        self.model_initial = copy.deepcopy(vars(target))
        self.model_at_handoff = None

    def status(self):
        status = int(self.dut.uo_out.value)
        if self.ports.implementation == "ours":
            return dict(running=(status >> 4) & 1, paused=((status >> 4) & 1) & ((status >> 5) & 1),
                        done=(1 - ((status >> 4) & 1)) & ((status >> 5) & 1),
                        fault=(status >> 6) & 1, error=(status >> 7) & 1)
        return dict(combined_fault=(status >> 7) & 1)

    def settle(self, record=False):
        shift = 4 if self.ports.implementation == "ours" else 0
        self.output = (int(self.dut.uio_out.value) >> shift) & 15
        self.enable = (int(self.dut.uio_oe.value) >> shift) & 15
        assert not self.enable & 11, "trigger drove SDA, SCL, or IRQ"
        drive = self.controller.drive if self.connected and self.controller is not None else (3 if self.connected else self.prefix_drive)
        self.scl = (drive >> 1) & 1
        self.sda = (drive & 1) & int(not (self.connected and self.target.sda_low))
        if self.enable & 4:
            self.gpa0 = (self.output >> 2) & 1
            self.target.input(self.gpa0, now())
        if self.connected:
            self.target.bus(self.sda, self.scl, now())
            self.sda = (drive & 1) & int(not self.target.sda_low)
            self.target.settled(self.sda, self.scl)
        self.irq_n = int(not self.target.irq_low)
        value = self.sda | self.scl << 1 | self.gpa0 << 2 | self.irq_n << 3
        self.dut.uio_in.value = (value << 4 | self.host_bits) if shift else value
        assert int(self.dut.ui_in.value) == self.host_data, "host changed after arm"
        assert int(self.dut.rst_n.value) == int(self.dut.ena.value) == 1
        if record and self.enable == 4 and self.armed_ps is None:
            assert self.gpa0 == 0
            self.armed_ps = now()
        if record and self.armed_ps is not None:
            self.record()

    def record(self, force=False):
        if self.armed_ps is None:
            return
        drive = self.controller.drive if self.connected and self.controller is not None else (3 if self.connected else self.prefix_drive)
        row = dict(sda=self.sda, scl=self.scl, gpa0=self.gpa0, event=self.gpa0, irq_n=self.irq_n,
            ui_in=int(self.dut.ui_in.value), uio_in=int(self.dut.uio_in.value),
            uo_out=int(self.dut.uo_out.value), uio_out=int(self.dut.uio_out.value),
            uio_oe=int(self.dut.uio_oe.value), rst_n=int(self.dut.rst_n.value), ena=int(self.dut.ena.value),
            output_mask=self.enable, output_value=self.output,
            host=self.host_bits if self.ports.implementation == "ours" else self.host_data,
            controller_drive=drive, peer_sda_low=int(self.connected and self.target.sda_low),
            peer_irq_low=int(self.target.irq_low), peer_connected=int(self.connected))
        if force or row != self.last_record:
            record = dict(t_ps=now(), **row)
            if self.pin_rows and self.pin_rows[-1]["t_ps"] == now():
                self.pin_rows[-1] = record
            else:
                self.pin_rows.append(record)
            self.last_record = row

    async def until(self, deadline):
        while True:
            event_time = min(self.next_edge, self.next_controller if self.next_controller is not None else deadline + 1)
            if event_time > deadline:
                if now() < deadline:
                    await Timer(deadline - now(), unit="ps")
                return
            if now() < event_time:
                await Timer(event_time - now(), unit="ps")
            if self.next_controller == event_time:
                self.controller.step(self.sda, self.scl)
                self.next_controller += 50000
            self.settle()
            if self.next_edge == event_time:
                self.dut.clk.value = 1 - int(self.dut.clk.value)
                self.next_edge += self.ports.half
            await Timer(1, unit="ps")
            self.settle()
            await Timer(1, unit="ps")
            self.settle(record=True)
            status = self.status()
            assert not any(status.get(k, 0) for k in ("fault", "error", "done", "paused", "combined_fault")), status

    async def duration(self, duration):
        await self.until(now() + duration)

    async def prefix(self, recipe):
        await self.duration(5000000)
        assert self.armed_ps is not None and self.gpa0 == 0
        self.prefix_begin_ps = now()
        stimulus_spec = dict(id=self.spec["id"], prefix=self.spec["prefix"], recipe="mcp",
            half_period_ps=self.spec["half_period_clocks"] * 50000,
            phase_ps=self.spec["phase_ns"] * 1000, target_present=False)
        generated = generate(stimulus_spec, recipe)
        for t, value in generated["events"][1:]:
            await self.until(self.prefix_begin_ps + t)
            self.prefix_drive = value & 3
            self.settle()
            await Timer(1, unit="ps")
            self.settle(record=True)
        await self.until(self.prefix_begin_ps + generated["duration_ps"])
        assert self.sda == self.scl == self.irq_n == 1 and self.gpa0 == 0
        assert vars(self.target) == self.model_initial, "isolated peer state changed during prefix"
        self.record(force=True)
        self.model_at_handoff = copy.deepcopy(vars(self.target))
        await Timer(1, unit="ps")
        self.connected = True
        self.settle()
        await Timer(1, unit="ps")
        self.handoff_ps = now()
        self.settle(record=True)
        self.record(force=True)
        self.prefix_rows = copy.deepcopy(self.pin_rows)

    async def transfer(self, request):
        assert self.controller is None or self.controller.done
        assert request["register"] in (0x06, 0x08, 0x0E, 0x10, 0x12)
        await self.duration(5000000)
        begin = now()
        self.controller = Controller(request["register"], self.spec["half_period_clocks"])
        # Apply source phase once on a fixed clock epoch. Adding it to now()
        # would apply the prefix's phase a second time and can cancel 25 ns
        # modulo the 50 ns controller grid. This ceiling also permits one
        # immediate tick when now() is already exactly on the requested grid.
        phase = self.spec["phase_ns"] * 1000
        self.next_controller = now() + ((self.controller_epoch_ps + phase - now()) % 50000)
        first_controller_tick_ps = self.next_controller
        for _ in range(20000):
            await self.duration(50000)
            if self.controller.done:
                break
        else:
            raise AssertionError("controller transfer exceeded fixed bound")
        self.next_controller = None
        assert len(self.controller.read_bytes) == 2 and self.controller.acks == [0, 0, 0]
        self.transfers.append(dict(request=request, begin_ps=begin, end_ps=now(),
            first_controller_tick_ps=first_controller_tick_ps,
            sampled_bytes=list(self.controller.read_bytes), acks=list(self.controller.acks)))
        a, b = self.controller.read_bytes
        return a | b << 8


@cocotb.test()
async def robust_native_matrix(dut):
    output = Path(os.environ["ROBUST_NATIVE_OUTPUT"])
    run = json.loads((output / "matrix.json").read_text())
    observations = []
    for spec in run["cases"]:
        target = Mcp23017()  # Exactly once per case, before loading or arming.
        ports = Ports(dut, run["implementation"])
        await ports.load(run["program"])
        sim = Simulation(ports, spec, target)
        native, ipc, final, failure, stderr = None, [], None, None, ""
        try:
            await sim.prefix(run["recipe"])
            native = NativeLines([str(output / "native" / spec["variant"] / "handler")])
            for _ in range(80):
                row = native.read()
                ipc.append(dict(t_ps=now(), direction="request", payload=row))
                if row["kind"] == "read":
                    value = await sim.transfer(row)
                    native.reply(value)
                    ipc.append(dict(t_ps=now(), direction="reply", payload=value))
                elif row["kind"] == "irq_query":
                    await sim.duration(5000000)
                    pending = int(sim.target.irq_low)
                    native.reply(pending)
                    ipc.append(dict(t_ps=now(), direction="reply", payload=pending))
                elif row["kind"] == "summary":
                    final = row
                    native.process.wait(timeout=5)
                    assert native.process.returncode == 0
                    break
                elif row["kind"] not in ("notification", "return", "read_result"):
                    raise AssertionError("unknown native record: " + repr(row))
            else:
                raise AssertionError("native record budget exceeded")
            assert final is not None
        except Exception as error:
            failure = repr(error)
        finally:
            if native is not None:
                stderr = native.close()
            sim.record(force=True)
            observed = dict(spec=spec, begin_ps=sim.armed_ps, armed_ps=sim.armed_ps,
                arm_command_end_ps=ports.arm_command_end_ps, end_ps=now(),
                controller_epoch_ps=sim.controller_epoch_ps,
                prefix_begin_ps=sim.prefix_begin_ps, handoff_ps=sim.handoff_ps,
                pin_rows=sim.pin_rows, prefix_rows=getattr(sim, "prefix_rows", []),
                native_rows=[r for r in sim.pin_rows if sim.handoff_ps is not None and r["t_ps"] >= sim.handoff_ps],
                native_ipc=ipc, native_final=final, transfers=sim.transfers, peer_events=sim.target.events,
                native_returncode=native.process.returncode if native else None, native_stderr=stderr,
                failure=failure, end_status=sim.status(), model_initial=sim.model_initial,
                model_at_handoff=sim.model_at_handoff)
            observations.append(observed)
            (output / "observations.json").write_text(json.dumps(observations, indent=2) + "\n")
        print("ROBUST_NATIVE_OBSERVED " + spec["id"] + " " + (failure or "complete"), flush=True)
    assert len(observations) == 84
    assert all(case["failure"] is None for case in observations), "Retained matrix contains execution failures"
