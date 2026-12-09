# SPDX-License-Identifier: Apache-2.0
"""Guest-kernel I2C RPC -> real public-pin RTL -> independent digital MCP.

The UNIX socket is QEMU's virtio-serial character channel. Only explicit bus
transfers, loader cycles and 5 us query idles advance simulation time; waiting
for guest/kernel/IPC work advances no chip time. This is not a real-time board
model. The 52.416 ms watchdog therefore bounds simulated execution time only.
"""
import hashlib
import json
import os
from pathlib import Path
import socket

import cocotb
from cocotb.triggers import Timer
from cocotb.utils import get_sim_time

from experiments.linux_integration.peer import Controller, Mcp23017
from experiments.transaction_lifetime.program import firmware as trigger_firmware
from tools.protocol_program import Assembler, direction, limit, out, set_pin
from tools.hardware_profile import profile, LEGACY, FLEX, ROUTING, logical_to_physical, physical_to_logical


def now():
    return int(get_sim_time(unit="ps"))


def stimulus_program(condition):
    if condition == "late":
        program = trigger_firmware(dict(id="mcp", address=32, pointer=14,
            data_byte=1, fall_in_byte=3, output_pin=2, output_level=1))
        assert len(program.words) == 64
        return program
    if condition not in ("none", "before"):
        raise ValueError("condition must be none, before or late")
    code = Assembler()
    code.emit(out(0), direction(4), limit(4095))
    if condition == "before":
        code.emit(set_pin(2, 1))
    code.label("park")
    code.branch("jmp", "park")
    return code.finish()


class Simulation:
    def __init__(self, dut, output, half_period_clocks=100, phase_ns=0,
                 hardware_profile=LEGACY, engine=0, clock_period_ns=50):
        if type(clock_period_ns) is not int or clock_period_ns not in (25, 50):
            raise ValueError("supported project clock periods are 25 and 50 ns")
        if phase_ns not in (0, clock_period_ns / 2):
            raise ValueError("controller phase must be a project clock edge")
        self.clock_period_ps = clock_period_ns * 1000
        self.idle_clocks = 5000000 // self.clock_period_ps
        self.clock_observation = dict(rises=0, first_ps=None, last_ps=None,
                                      minimum_period_ps=None, maximum_period_ps=None)
        self.profile = profile(hardware_profile, engine)
        self.hardware_profile, self.engine = hardware_profile, engine
        self.pin_shift = self.profile["pin_shift"]
        # This fixture deliberately exercises a cross-bank mapping with only the event output writable.
        # Explicitly release the stopped peer's P1 reservation before claiming
        # that physical event wire. The peer remains stopped throughout.
        self.pin_mapping = (engine*4+2,engine*4,5-engine*4,engine*4+3) if hardware_profile == ROUTING else self.profile['pin_mapping']
        self.writable_mask = 4 if hardware_profile == ROUTING else 15
        self.route_readback = self.peer_route_readback = None
        self.dut, self.output = dut, output
        self.half_period_clocks, self.phase_ns = half_period_clocks, phase_ns
        self.target, self.controller = Mcp23017(), None
        self.pin_rows, self.transfers, self.rpc = [], [], []
        self.last_record = None
        self.sda = self.scl = self.irq_n = 1
        self.gpa0 = self.host_data = self.host_bits = self.request = 0
        self.armed = False
        self.condition = self.armed_ps = self.arm_completed_ps = None
        self.program_words = []
        self.guest_summary = self.failure = None
        self.finished = False
        self.model_initial = self.target.state()
        dut.clk.value = 0
        dut.rst_n.value = 0
        dut.ena.value = 1
        dut.ui_in.value = 0
        dut.uio_in.value = logical_to_physical(0xb, self.pin_mapping)

    def status(self):
        value = int(self.dut.uo_out.value)
        if self.hardware_profile != LEGACY:
            # No readback transaction during autonomous execution. Public UO
            # combines done/paused and error/fault; fail on either indication.
            running = int(bool(value & 32))
            terminal = int(bool(value & 64))
            return dict(running=running, paused=running & terminal,
                        done=(1-running) & terminal, fault=int(bool(value & 128)),
                        error=int(bool(value & 128)))
        return dict(running=(value >> 4) & 1,
            paused=((value >> 4) & 1) & ((value >> 5) & 1),
            done=(1 - ((value >> 4) & 1)) & ((value >> 5) & 1),
            fault=(value >> 6) & 1, error=(value >> 7) & 1)

    def settle(self):
        output = physical_to_logical(int(self.dut.uio_out.value), self.pin_mapping)
        enable = physical_to_logical(int(self.dut.uio_oe.value), self.pin_mapping)
        if self.hardware_profile != LEGACY:
            allowed = (logical_to_physical(self.writable_mask,self.pin_mapping)
                       if self.hardware_profile == ROUTING else 15 << self.pin_shift)
            if int(self.dut.uio_oe.value) & ~allowed:
                raise AssertionError("ASIC drove outside declared physical output ownership")
        if enable & 11:
            raise AssertionError("stimulus ASIC drove SDA, SCL or IRQ")
        drive = self.controller.drive if self.controller is not None else 3
        self.scl = drive >> 1 & 1
        self.sda = (drive & 1) & int(not self.target.sda_low)
        if enable & 4:
            self.gpa0 = output >> 2 & 1
            self.target.input(self.gpa0, now())
        self.target.bus(self.sda, self.scl, now())
        self.sda = (drive & 1) & int(not self.target.sda_low)
        self.target.settled(self.sda, self.scl)
        self.irq_n = int(not self.target.irq_low)
        self.dut.uio_in.value = logical_to_physical(self.sda | self.scl << 1 | self.gpa0 << 2 |
                                 self.irq_n << 3, self.pin_mapping) | (
                                     self.host_bits if self.hardware_profile == LEGACY else 0)
        if self.armed and int(self.dut.ui_in.value) != self.host_data:
            raise AssertionError("unrecorded loader data change")

    def record(self, force=False):
        drive = self.controller.drive if self.controller is not None else 3
        row = dict(sda=self.sda, scl=self.scl, gpa0=self.gpa0, event=self.gpa0,
            irq_n=self.irq_n, ui_in=int(self.dut.ui_in.value),
            uio_in=int(self.dut.uio_in.value), uo_out=int(self.dut.uo_out.value),
            uio_out=int(self.dut.uio_out.value), uio_oe=int(self.dut.uio_oe.value),
            rst_n=int(self.dut.rst_n.value), ena=int(self.dut.ena.value),
            output_mask=physical_to_logical(int(self.dut.uio_oe.value), self.pin_mapping),
            output_value=physical_to_logical(int(self.dut.uio_out.value), self.pin_mapping),
            host=self.host_bits if self.hardware_profile == LEGACY else self.host_data, controller_drive=drive,
            peer_sda_low=int(self.target.sda_low), peer_irq_low=int(self.target.irq_low),
            armed=int(self.armed))
        if force or row != self.last_record:
            if self.pin_rows and self.pin_rows[-1]["t_ps"] == now():
                self.pin_rows[-1] = dict(t_ps=now(), **row)
            else:
                self.pin_rows.append(dict(t_ps=now(), **row))
            self.last_record = row

    async def cycle(self, count=1):
        for _ in range(count):
            for phase in (0, self.clock_period_ps / 2000):
                if phase == self.phase_ns and self.controller is not None:
                    self.controller.step(self.sda, self.scl)
                self.settle()
                self.dut.clk.value = int(phase != 0)
                await Timer(1, unit="ps")
                self.settle()
                await Timer(1, unit="ps")
                self.record()
                await Timer(self.clock_period_ps // 2 - 2, unit="ps")
            if self.armed:
                status = self.status()
                if any(status[name] for name in ("fault", "error", "paused", "done")):
                    raise AssertionError("armed ASIC fault: " + repr(status))

    async def initialize(self):
        cocotb.start_soon(self.observe_clock())
        # Let asynchronous reset settle before first reading public outputs.
        await Timer(1, unit="ps")
        await self.cycle(6)
        self.dut.rst_n.value = 1
        await self.cycle(5)
        if self.hardware_profile == ROUTING:
            await self.configure_routes()

    async def observe_clock(self):
        """Observe actual DUT edges independently of the cycle generator."""
        from cocotb.triggers import RisingEdge
        while True:
            await RisingEdge(self.dut.clk)
            stamp = now()
            observation = self.clock_observation
            if observation['last_ps'] is not None:
                period = stamp - observation['last_ps']
                low, high = observation['minimum_period_ps'], observation['maximum_period_ps']
                observation['minimum_period_ps'] = period if low is None else min(low, period)
                observation['maximum_period_ps'] = period if high is None else max(high, period)
            else:
                observation['first_ps'] = stamp
            observation['last_ps'] = stamp
            observation['rises'] += 1

    async def configure_routes(self):
        # Startup reset has stopped both engines. Release the peer's P1 output
        # reservation explicitly before claiming its wire for the event.
        peer=1-self.engine
        await self.host(3,0,engine=peer)
        self.peer_route_readback=await self.configure_engine_routes(peer,tuple(peer*4+p for p in range(4)),13)
        self.route_readback=await self.configure_engine_routes(self.engine,self.pin_mapping,self.writable_mask)

    async def configure_engine_routes(self,engine,mapping,writable_mask):
        for logical, physical in enumerate(mapping):
            await self.host(1, physical | (8 if writable_mask & (1<<logical) else 0),engine=engine)
            if self.status()['running']:
                raise AssertionError('routing requires stopped selected engine')
            await self.host(3, 0x10+logical,engine=engine)
        await self.host(3, 0x14,engine=engine)
        values=[]
        for logical in range(4):
            await self.host_frame(3, logical+2,engine=engine)
            values.append((int(self.dut.uo_out.value)>>1)&15)
        expected=[physical | (8 if writable_mask & (1<<logical) else 0) for logical,physical in enumerate(mapping)]
        if values != expected:
            raise AssertionError('routing readback mismatch')
        return values

    async def host(self, command, value, engine=None):
        if self.armed:
            raise AssertionError("host command after arming")
        if self.hardware_profile != LEGACY:
            for transport, nibble in ((0, value & 15), (1, value >> 4), (2, command)):
                await self.host_frame(transport, nibble,engine=engine)
            return
        self.host_data = value
        self.dut.ui_in.value = value
        self.host_bits = command << 1 | self.request
        await self.cycle()
        self.request ^= 1
        self.host_bits = command << 1 | self.request
        for _ in range(30):
            await self.cycle()
            if int(self.dut.uio_out.value) >> 3 & 1 == self.request:
                if self.status()["error"]:
                    raise AssertionError("loader rejected command")
                return
        raise AssertionError("public loader timeout")

    async def host_frame(self, transport, nibble, engine=None):
        # One shared REQ owner; field setup precedes each toggle. The async
        # fixture implements the public framing independently of host.Link.
        fields = (nibble << 4) | ((self.engine if engine is None else engine) << 3) | (transport << 1)
        self.host_data = fields | self.request
        self.dut.ui_in.value = self.host_data
        await self.cycle(2)
        self.request ^= 1
        self.host_data = fields | self.request
        self.dut.ui_in.value = self.host_data
        for _ in range(30):
            await self.cycle()
            if int(self.dut.uo_out.value) & 1 == self.request:
                if self.status()["error"]:
                    raise AssertionError("candidate loader rejected command")
                return
        raise AssertionError("candidate public loader timeout")

    async def arm(self, condition):
        if self.armed or self.condition is not None:
            raise AssertionError("exactly one arm per guest boot")
        if self.sda != 1 or self.scl != 1 or self.target.irq_low:
            raise AssertionError("arming requires idle bus and clear IRQ")
        # Require the actual driver setup to enable GPA0, not a preconfigured
        # model. Other input interrupt enables are outside this application.
        if self.target._word(4) != 1 or not self.target._word(0) & 1 or self.target._word(8) & 1:
            raise AssertionError("kernel did not configure GPA0 input-change interrupt")
        self.condition = condition
        program = stimulus_program(condition)
        self.program_words = list(program.words)
        await self.host(3, 2)  # CLEAR
        await self.host(0, 0)
        for word in self.program_words:
            await self.host(1, word & 255)
            await self.host(2, word >> 8)
        self.armed_ps = now()
        await self.host(3, 1)  # START; ACK may follow first instructions.
        self.armed = True
        self.arm_completed_ps = now()
        await self.cycle(100)
        expected = int(condition == "before")
        if self.gpa0 != expected or int(self.target.irq_low) != expected:
            raise AssertionError("unexpected initial pin/IRQ after arm")

    async def transfer(self, messages):
        controller = Controller(messages, self.half_period_clocks)
        if self.controller is not None and not self.controller.done:
            raise AssertionError("overlapping I2C transfer")
        await self.cycle(self.idle_clocks)
        begin = now()
        self.controller = controller
        bound = len(controller.actions) * self.half_period_clocks + 10
        for _ in range(bound):
            await self.cycle()
            if controller.done:
                break
        else:
            raise AssertionError("I2C transfer exceeded declared clock budget")
        result = dict(messages=messages, begin_ps=begin, end_ps=now(),
                      sampled_bytes=controller.read_data, acks=controller.acks,
                      armed=self.armed, irq=int(self.target.irq_low))
        self.transfers.append(result)
        return controller.read_data

    def save(self):
        self.record(force=True)
        payload = dict(schema="linux-rtl-observations-v1", condition=self.condition,
            hardware_profile=self.hardware_profile, engine=self.engine,
            pin_mapping=list(self.pin_mapping), writable_mask=self.writable_mask, route_readback=self.route_readback, peer_route_readback=self.peer_route_readback,
            finished=self.finished, failure=self.failure,
            armed_ps=self.armed_ps, arm_completed_ps=self.arm_completed_ps,
            end_ps=now(), core_period_ps=self.clock_period_ps,
            clock_observation=dict(self.clock_observation),
            bus_half_period_clocks=self.half_period_clocks, phase_ns=self.phase_ns,
            program_words=self.program_words,
            program_sha256=hashlib.sha256(bytes().join(word.to_bytes(2, "big")
                                  for word in self.program_words)).hexdigest(),
            pin_rows=self.pin_rows, transfers=self.transfers, rpc=self.rpc,
            peer_events=self.target.events, model_initial=self.model_initial,
            model_final=self.target.state(), guest_summary=self.guest_summary,
            end_status=self.status(), limits=[
                "Full guest execution must be evidenced separately by kernel/guest logs.",
                "Ideal digital bounded MCP model; no analog or physical result.",
                "Guest computation/IPC advance no RTL time; transfers and 5 us idles do.",
                "Watchdog counts simulation clocks, not guest wall time.",
                "Model sees I2C bytes and actual RTL P2, never a driver revision."])
        (self.output / "observations.json").write_text(json.dumps(payload, indent=2) + "\n")


@cocotb.test()
async def linux_kernel_bridge(dut):
    output = Path(os.environ["LINUX_OUTPUT"])
    output.mkdir(parents=True, exist_ok=True)
    path = Path(os.environ["LINUX_BRIDGE_SOCKET"])
    if path.exists():
        raise RuntimeError("refusing existing socket")
    sim = Simulation(dut, output,
        half_period_clocks=int(os.environ.get("LINUX_HALF_PERIOD_CLOCKS", "100")),
        phase_ns=int(os.environ.get("LINUX_PHASE_NS", "0")),
        hardware_profile=os.environ.get("LINUX_HARDWARE_PROFILE", LEGACY),
        engine=int(os.environ.get("LINUX_ENGINE", "0")))
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.settimeout(float(os.environ.get("LINUX_RPC_TIMEOUT", "180")))
    connection = None
    try:
        await sim.initialize()
        server.bind(str(path))
        server.listen(1)
        (output / "socket-ready.json").write_text(json.dumps(dict(socket=str(path), t_ps=now())) + "\n")
        connection, _ = server.accept()
        connection.settimeout(float(os.environ.get("LINUX_RPC_TIMEOUT", "180")))
        buffer = b""
        last_id = -1
        for _ in range(1024):
            while b"\n" not in buffer:
                received = connection.recv(65536)
                if not received:
                    raise EOFError("guest disconnected before finish")
                buffer += received
                if len(buffer) > 1024 * 1024:
                    raise ValueError("RPC input exceeds limit")
            raw, buffer = buffer.split(b"\n", 1)
            request = json.loads(raw)
            identifier = request.get("id")
            if type(identifier) is not int or identifier <= last_id:
                raise ValueError("RPC id must strictly increase")
            last_id = identifier
            sim.rpc.append(dict(t_ps=now(), direction="request", payload=request))
            operation = request.get("op")
            if operation == "xfer":
                data = await sim.transfer(request["msgs"])
                response = dict(id=identifier, status=len(data), data=data,
                                irq=int(sim.target.irq_low))
            elif operation == "arm":
                await sim.arm(request["condition"])
                response = dict(id=identifier, status=0, irq=int(sim.target.irq_low))
            elif operation == "irq":
                await sim.cycle(100)
                response = dict(id=identifier, status=0, irq=int(sim.target.irq_low))
            elif operation == "finish":
                if not sim.armed:
                    raise ValueError("cannot finish an unarmed case")
                sim.guest_summary = request.get("summary")
                sim.finished = True
                response = dict(id=identifier, status=0, irq=int(sim.target.irq_low))
            else:
                raise ValueError("unknown RPC operation")
            sim.rpc.append(dict(t_ps=now(), direction="reply", payload=response))
            sim.save()
            connection.sendall((json.dumps(response, separators=(",", ":")) + "\n").encode())
            if sim.finished:
                break
        else:
            raise RuntimeError("RPC request count exceeded bound")
    except BaseException as error:
        sim.failure = repr(error)
        raise
    finally:
        sim.save()
        if connection is not None:
            connection.close()
        server.close()
        if path.exists():
            path.unlink()
    assert sim.finished and sim.failure is None
