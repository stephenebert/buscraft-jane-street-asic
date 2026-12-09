# SPDX-License-Identifier: Apache-2.0
"""Two unchanged flex-v3 engines: real-kernel pulse experiment plus UART.

Only explicit loader, I2C and query clocks advance DUT time. The MCP model
and Linux controller remain the retained digital fixture; neither receives
the driver variant or the predicted result.
"""
import hashlib
import json
import os
from pathlib import Path
import socket

import cocotb
from experiments.linux_integration.bench import Simulation as BaseSimulation, now
from experiments.short_pulse_linux.program import (
    firmware, uart_firmware, TRIGGER_ENGINE, TRIGGER_MAPPING, TRIGGER_WRITABLE_MASK,
    UART_ENGINE, UART_MAPPING, UART_WRITABLE_MASK, UART_PERIOD_CLOCKS, UART_PAYLOAD,
    QUERY_COUNT,
)
from tools.hardware_profile import logical_to_physical, physical_to_logical


def image_sha(words):
    return hashlib.sha256(b"".join(word.to_bytes(2, "big") for word in words)).hexdigest()


class PulseSimulation(BaseSimulation):
    def __init__(self, dut, output, **kwargs):
        super().__init__(dut, output, hardware_profile="flex-v3", engine=TRIGGER_ENGINE, **kwargs)
        self.pin_mapping = TRIGGER_MAPPING
        self.writable_mask = TRIGGER_WRITABLE_MASK
        # Environment contains placement parameters only, never the driver variant.
        self.spec = json.loads(os.environ["SHORT_PULSE_SPEC"])
        self.uart_period_clocks = 6400000 // self.clock_period_ps
        self.uart_words = uart_firmware(self.uart_period_clocks)
        self.uart_origin = self.uart_start_completed = None
        self.isolated = False

    def settle(self):
        public_output = int(self.dut.uio_out.value)
        public_enable = int(self.dut.uio_oe.value)
        allowed = (1 << TRIGGER_MAPPING[2]) | (1 << UART_MAPPING[0])
        if public_enable & ~allowed:
            raise AssertionError("ASIC drove outside declared event/UART ownership")
        output = physical_to_logical(public_output, self.pin_mapping)
        enable = physical_to_logical(public_enable, self.pin_mapping)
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
        uart_value = ((public_output >> UART_MAPPING[0]) & 1) if public_enable & (1 << UART_MAPPING[0]) else 1
        self.dut.uio_in.value = logical_to_physical(
            self.sda | self.scl << 1 | self.gpa0 << 2 | self.irq_n << 3,
            self.pin_mapping) | (uart_value << UART_MAPPING[0])
        if self.armed and int(self.dut.ui_in.value) != self.host_data:
            raise AssertionError("unrecorded loader data change")

    async def configure_routes(self):
        # Release both initial reservations before committing either new output.
        await self.host(3, 0, engine=UART_ENGINE)
        await self.configure_engine_routes(UART_ENGINE, UART_MAPPING, 0)
        await self.host(3, 0, engine=TRIGGER_ENGINE)
        await self.configure_engine_routes(TRIGGER_ENGINE, TRIGGER_MAPPING, 0)
        self.peer_route_readback = await self.configure_engine_routes(
            UART_ENGINE, UART_MAPPING, UART_WRITABLE_MASK)
        self.route_readback = await self.configure_engine_routes(
            TRIGGER_ENGINE, TRIGGER_MAPPING, TRIGGER_WRITABLE_MASK)

    async def initialize(self):
        await super().initialize()
        await self.host(3, 2, engine=UART_ENGINE)
        await self.host(0, 0, engine=UART_ENGINE)
        for word in self.uart_words:
            await self.host(1, word & 255, engine=UART_ENGINE)
            await self.host(2, word >> 8, engine=UART_ENGINE)
        self.uart_origin = now()
        self.record(force=True)
        await self.host(3, 1, engine=UART_ENGINE)
        self.uart_start_completed = now()

    async def arm(self, condition):
        if condition != "late":
            raise AssertionError("all pulse variants use the same late-arm protocol")
        if self.armed or self.condition is not None:
            raise AssertionError("exactly one arm per guest boot")
        if self.sda != 1 or self.scl != 1 or self.target.irq_low:
            raise AssertionError("arming requires idle bus and clear IRQ")
        if self.target._word(4) != 1 or not self.target._word(0) & 1 or self.target._word(8) & 1:
            raise AssertionError("kernel did not configure GPA0 input-change interrupt")
        self.condition = condition
        program = firmware(self.spec["delay_clocks"], self.spec["pulse_width_clocks"], self.spec["output_mode"],
                           clock_hz=1000000000000 // self.clock_period_ps)
        self.program_words = list(program.words)
        await self.host(3, 2)
        await self.host(0, 0)
        for word in self.program_words:
            await self.host(1, word & 255)
            await self.host(2, word >> 8)
        self.armed_ps = now()
        await self.host(3, 1)
        self.armed = True
        self.arm_completed_ps = now()
        await self.cycle(self.idle_clocks)
        if self.gpa0 or self.target.irq_low:
            raise AssertionError("event appeared before the common read prefix")

    def metadata(self):
        return dict(case_id=self.spec["id"], position=self.spec["position"],
            delay_clocks=self.spec["delay_clocks"], pulse_width_clocks=self.spec["pulse_width_clocks"],
            output_mode=self.spec["output_mode"], trigger_engine=TRIGGER_ENGINE,
            trigger_mapping=list(TRIGGER_MAPPING), trigger_writable_mask=TRIGGER_WRITABLE_MASK,
            uart_engine=UART_ENGINE, uart_mapping=list(UART_MAPPING), uart_writable_mask=UART_WRITABLE_MASK,
            uart_program_words=self.uart_words, uart_program_sha256=image_sha(self.uart_words),
            uart_start_ps=self.uart_origin, uart_start_completed_ps=self.uart_start_completed,
            uart_observation_origin_ps=self.uart_origin, uart_observation_end_ps=now(),
            uart_bit_period_clocks=self.uart_period_clocks, uart_payload_hex=UART_PAYLOAD.hex(),
            guest_query_count=QUERY_COUNT, query_quantum_clocks=self.idle_clocks, rpc_request_bound=4096,
            isolated=self.isolated)

    def save(self):
        # All transfers, arm, errors and finish are retained. Periodic IRQ-idle
        # checkpoints avoid rewriting the growing trace on every query.
        requests = [entry for entry in self.rpc if entry["direction"] == "request"]
        if (not self.finished and self.failure is None and requests
                and requests[-1]["payload"].get("op") == "irq"
                and sum(entry["payload"].get("op") == "irq" for entry in requests) % 25):
            return
        super().save()
        path = self.output / "observations.json"
        value = json.loads(path.read_text())
        value["short_pulse"] = self.metadata()
        path.write_text(json.dumps(value, indent=2) + "\n")


@cocotb.test()
async def linux_kernel_bridge(dut):
    output = Path(os.environ["LINUX_OUTPUT"])
    output.mkdir(parents=True, exist_ok=True)
    path = Path(os.environ["LINUX_BRIDGE_SOCKET"])
    if path.exists():
        raise RuntimeError("refusing existing socket")
    sim = PulseSimulation(dut, output,
        half_period_clocks=int(os.environ.get("LINUX_HALF_PERIOD_CLOCKS", "100")),
        phase_ns=float(os.environ.get("LINUX_PHASE_NS", "0")),
        clock_period_ns=int(os.environ.get("LINUX_CLOCK_PERIOD_NS", "50")))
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
        for _ in range(4096):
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
                await sim.cycle(sim.idle_clocks)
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


@cocotb.test(stage=1)
async def isolated_uart_reference(dut):
    output = Path(os.environ["LINUX_OUTPUT"])
    busy = json.loads((output / "observations.json").read_text())
    if not busy["finished"] or busy["failure"] is not None:
        raise AssertionError("cannot construct a reference for incomplete Linux evidence")
    duration = busy["end_ps"] - busy["short_pulse"]["uart_observation_origin_ps"]
    period_ps = int(os.environ.get("LINUX_CLOCK_PERIOD_NS", "50")) * 1000
    if duration <= 0 or duration % period_ps:
        raise AssertionError("busy UART duration is not an integral positive core interval")
    sim = PulseSimulation(dut, output,
        half_period_clocks=int(os.environ.get("LINUX_HALF_PERIOD_CLOCKS", "100")),
        phase_ns=float(os.environ.get("LINUX_PHASE_NS", "0")),
        clock_period_ns=int(os.environ.get("LINUX_CLOCK_PERIOD_NS", "50")))
    sim.isolated = True
    try:
        await sim.initialize()
        remaining = duration - (now() - sim.uart_origin)
        if remaining < 0 or remaining % period_ps:
            raise AssertionError("reference UART interval cannot match busy duration")
        await sim.cycle(remaining // period_ps)
        sim.finished = True
    except BaseException as error:
        sim.failure = repr(error)
        raise
    finally:
        sim.record(force=True)
        value = dict(schema="short-pulse-isolated-uart-v1", finished=sim.finished,
            failure=sim.failure, hardware_profile="flex-v3", engine=TRIGGER_ENGINE,
            pin_mapping=list(TRIGGER_MAPPING), writable_mask=TRIGGER_WRITABLE_MASK,
            origin_ps=sim.uart_origin, end_ps=now(), core_period_ps=period_ps,
            clock_observation=dict(sim.clock_observation),
            pin_rows=sim.pin_rows, program_words=sim.uart_words,
            program_sha256=image_sha(sim.uart_words), short_pulse=sim.metadata(),
            route_readback=sim.route_readback, peer_route_readback=sim.peer_route_readback)
        (output / "uart-isolated.json").write_text(json.dumps(value, indent=2) + "\n")
    assert sim.finished and sim.failure is None
