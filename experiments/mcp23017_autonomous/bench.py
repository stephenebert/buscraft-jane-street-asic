"""Unchanged native handlers, real ASIC stimulus pins, ideal digital peers.

Native IPC advances no simulated time. Every read and IRQ query receives the
same explicit 5 us idle interval. Within a transfer controller clocks have
fixed cadence, the modeled MCP never stretches SCL, and ASIC host controls
remain constant from arming to the final recorded result.
"""
import json
import os
from pathlib import Path
import select
import subprocess

import cocotb
from cocotb.triggers import Timer
from cocotb.utils import get_sim_time

from experiments.mcp23017_autonomous.peer import Controller, Mcp23017
from experiments.mcp23017_autonomous.program import firmware
from test_programmable_output import Pins


def now():
    return int(get_sim_time(unit="ps"))


class NativeLines:
    def __init__(self, command):
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        self.buffer = b""

    def read(self):
        while b"\n" not in self.buffer:
            ready, _, _ = select.select([self.process.stdout], [], [], 5)
            assert ready, "native IRQ path stalled"
            chunk = os.read(self.process.stdout.fileno(), 65536)
            assert chunk, "native IRQ path ended before summary"
            self.buffer += chunk
        line, self.buffer = self.buffer.split(b"\n", 1)
        return json.loads(line)

    def reply(self, value):
        assert type(value) is int and 0 <= value <= 65535
        self.process.stdin.write((str(value) + "\n").encode())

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


class Simulation:
    def __init__(self, pins, spec):
        self.pins, self.dut, self.spec = pins, pins.dut, spec
        self.target, self.controller = Mcp23017(), None
        self.pin_rows, self.transfers = [], []
        self.last_record = None
        self.recording = False
        self.sda = self.scl = 1
        self.gpa0, self.irq_n = 0, 1
        self.host_data = int(self.dut.ui_in.value)
        self.host_bits = int(self.dut.uio_in.value) & 15
        self.armed_ps = None

    def settle(self):
        output = int(self.dut.uio_out.value) >> 4
        enable = int(self.dut.uio_oe.value) >> 4
        assert not enable & 11, "stimulus ASIC drove SDA, SCL, or IRQ"
        drive = self.controller.drive if self.controller is not None else 3
        self.scl = (drive >> 1) & 1
        self.sda = (drive & 1) & int(not self.target.sda_low)
        # Interrupt detection starts only after the ASIC actively establishes
        # low GPA0. The preconfigured fixture's GPIO is zero before that point;
        # no high-Z power-on input value is asserted by this experiment.
        if enable & 4:
            self.gpa0 = (output >> 2) & 1
            self.target.input(self.gpa0, now())
        self.target.bus(self.sda, self.scl, now())
        self.sda = (drive & 1) & int(not self.target.sda_low)
        self.target.settled(self.sda, self.scl)
        self.irq_n = int(not self.target.irq_low)
        upper = self.sda | (self.scl << 1) | (self.gpa0 << 2) | (self.irq_n << 3)
        self.dut.uio_in.value = (upper << 4) | self.host_bits
        assert int(self.dut.ui_in.value) == self.host_data
        assert int(self.dut.rst_n.value) == int(self.dut.ena.value) == 1
        if enable & 4 and not self.recording:
            assert self.gpa0 == 0, "arming did not establish low event input"
            self.recording = True
            self.armed_ps = now()
        if self.recording:
            self.record()

    def record(self, force=False):
        drive = self.controller.drive if self.controller is not None else 3
        row = dict(sda=self.sda, scl=self.scl, gpa0=self.gpa0, irq_n=self.irq_n,
            ui_in=int(self.dut.ui_in.value),
            uio_in=((self.sda | (self.scl << 1) | (self.gpa0 << 2) | (self.irq_n << 3)) << 4) | self.host_bits,
            uio_out=int(self.dut.uio_out.value), uio_oe=int(self.dut.uio_oe.value),
            rst_n=int(self.dut.rst_n.value), ena=int(self.dut.ena.value),
            controller_drive=drive, peer_sda_low=int(self.target.sda_low),
            peer_irq_low=int(self.target.irq_low))
        if force or row != self.last_record:
            self.pin_rows.append(dict(t_ps=now(), **row))
            self.last_record = row

    async def cycle(self, count=1):
        for _ in range(count):
            for phase in (0, 25):
                if phase == self.spec["phase_ns"] and self.controller is not None:
                    self.controller.step(self.sda, self.scl)
                self.settle()
                self.dut.clk.value = int(phase == 25)
                await Timer(1, unit="ps")
                self.settle()
                await Timer(24999, unit="ps")
            status = self.pins.status()
            assert not any(status[k] for k in ("fault", "error", "paused", "done")), status

    async def transfer(self, request):
        assert self.controller is None or self.controller.done
        assert request["register"] in (0x06, 0x08, 0x0E, 0x10, 0x12)
        await self.cycle(100)
        begin = now()
        self.controller = Controller(request["register"], self.spec["half_period_clocks"])
        for _ in range(20000):
            await self.cycle()
            if self.controller.done:
                break
        else:
            raise AssertionError("controller transfer exceeded fixed bound")
        assert len(self.controller.read_bytes) == 2
        assert self.controller.acks == [0, 0, 0]
        result = dict(request=request, begin_ps=begin, end_ps=now(),
                      sampled_bytes=list(self.controller.read_bytes),
                      acks=list(self.controller.acks))
        self.transfers.append(result)
        a, b = self.controller.read_bytes
        return a | (b << 8)


@cocotb.test()
async def autonomous_irq_race(dut):
    output = Path(os.environ["AUTONOMOUS_OUTPUT"])
    plan = json.loads(Path(os.environ["AUTONOMOUS_PLAN"]).read_text())
    native_dir = Path(os.environ["AUTONOMOUS_NATIVE"])
    observations = []
    for spec in plan["cases"]:
        pins = Pins(dut)
        await pins.reset()
        program = firmware(spec["condition"], half_period_clocks=spec["half_period_clocks"])
        await pins.load(program.words)
        await pins.start(program.words, model=False)
        sim = Simulation(pins, spec)
        native, ipc, final, failure, stderr = None, [], None, None, ""
        try:
            await sim.cycle(100)
            assert sim.recording and sim.gpa0 == int(spec["condition"] == "before_handler")
            native = NativeLines([str(native_dir / spec["variant"] / "handler")])
            for _ in range(80):
                row = native.read()
                ipc.append(dict(t_ps=now(), direction="request", payload=row))
                if row["kind"] == "read":
                    value = await sim.transfer(row)
                    native.reply(value)
                    ipc.append(dict(t_ps=now(), direction="reply", payload=value))
                elif row["kind"] == "irq_query":
                    await sim.cycle(100)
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
            observed = dict(spec=spec, program_words=program.words,
                begin_ps=sim.armed_ps, armed_ps=sim.armed_ps, end_ps=now(),
                pin_rows=sim.pin_rows, native_ipc=ipc, native_final=final,
                transfers=sim.transfers, peer_events=sim.target.events,
                native_returncode=native.process.returncode if native else None,
                native_stderr=stderr, failure=failure, end_status=pins.status(),
                model_initial=dict(gpio=0, capture=0xA5, pending=0,
                    note="Explicit configured fixture seed; not a power-on default"))
            observations.append(observed)
            (output / "observations.json").write_text(json.dumps(observations, indent=2) + "\n")
        assert failure is None, (spec["id"], failure)
        print("AUTONOMOUS_IRQ_OBSERVED " + spec["id"], flush=True)
