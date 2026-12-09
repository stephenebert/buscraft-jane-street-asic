"""Run the portable C host against RTL pins and explicit digital MCU peers."""
import ctypes
import json
import os
from pathlib import Path

import cocotb
from cocotb.task import bridge, resume
from cocotb.utils import get_sim_time

from test_programmable_output import Pins
from test_protocol_io import DebugPeer


class Controller:
    """A digital controller plus an ACK-only peripheral, with resolved SCL waits.

    No MCU instructions execute here. Its phase/marker implement the declared
    application contract; the deliberately faulty mode reports at buffer load.
    """
    HALF = 100  # 5 us at 20 MHz, nominal 100 kHz wire clock.

    def __init__(self, faulty=False):
        self.faulty = faulty
        self.phase = 1
        self.marker = False
        self.triggered = False
        self.state = "idle"
        self.low = 0
        self.index = 0
        self.remaining = 0
        self.bits = [(0x84 >> i) & 1 for i in range(7, -1, -1)] + [0]
        self.bits += [(0xA5 >> i) & 1 for i in range(7, -1, -1)] + [0]
        self.observed = []
        self.stop_cycle = self.hold_release_cycle = None
        self.was_held = False
        self.hold_rises = 0
        self.last_scl = 1
        self.last_sda = 1

    def trigger(self):
        assert not self.triggered
        self.triggered = True
        self.phase = 2
        self.marker = False
        self.state = "start"
        self.low = 1
        self.remaining = self.HALF

    def tick(self, pins, debug):
        scl = (pins.resolved_pins() >> 1) & 1
        sda = pins.resolved_pins() & 1
        holding = bool(pins.direction & 2)
        if holding:
            self.was_held = True
            assert self.index == 17, (self.state, self.index)
            assert not scl
        elif self.was_held and self.hold_release_cycle is None:
            self.hold_release_cycle = pins.cycles
        if not self.last_scl and scl and self.state in ("rise", "high"):
            self.observed.append(sda)
            if holding:
                self.hold_rises += 1
        if (self.state == "complete" and scl and self.last_scl and
                not self.last_sda and sda):
            self.stop_cycle = pins.cycles
        self.last_scl = scl
        self.last_sda = sda
        if self.state == "idle":
            return
        if self.state == "complete":
            if not debug.halted:
                self.phase, self.marker = 3, True
            return
        if self.remaining:
            self.remaining -= 1
            return
        if self.state == "start":
            self.state = "low"
            self.low = 2 | (0 if self.bits[self.index] else 1)
            self.remaining = self.HALF
        elif self.state == "low":
            self.low &= 1
            self.state = "rise"
        elif self.state == "rise":
            if scl:  # The engine's output enable can keep this low indefinitely.
                self.state, self.remaining = "high", self.HALF
        elif self.state == "high":
            self.index += 1
            if self.index == len(self.bits):
                self.low = 3
                self.state, self.remaining = "stop_low", self.HALF
            else:
                self.low = 2 | (0 if self.bits[self.index] else 1)
                self.state, self.remaining = "low", self.HALF
                if self.index == 9 and self.faulty:
                    self.phase, self.marker = 3, True
        elif self.state == "stop_low":
            self.low = 1
            self.state = "stop_rise"
        elif self.state == "stop_rise":
            if scl:
                self.state, self.remaining = "stop_high", self.HALF
        elif self.state == "stop_high":
            self.low = 0
            self.state = "complete"


class FullDebugPeer(DebugPeer):
    """Existing wire decoder extended for SWJ activation and eight idle clocks."""
    def __init__(self, controller, corrupt_after_halt=False):
        super().__init__()
        self.controller = controller
        self.corrupt_after_halt = corrupt_after_halt
        self.cycle = 0
        self.halt_events = []

    def memory_read(self):
        assert self.csw == 0x23000002
        if self.tar == 0xE0042000:
            return 0x20030410
        if self.tar == 0x20000000:
            self.reads.append((self.tar, self.halted, self.controller.phase))
            return self.controller.phase
        return super().memory_read()

    def read_request(self):
        if self.request == (False, True, 0):
            return 0x1BA01477
        return super().read_request()

    def write_request(self, value):
        super().write_request(value)
        if self.request == (True, False, 12) and self.tar == 0xE000EDF0:
            self.halt_events.append((self.cycle, self.halted))
            if self.halted and self.corrupt_after_halt:
                self.parity_once = True
                self.corrupt_after_halt = False

    def rising(self, pins, level, host_drives):
        old = self.state
        if old == "swj_select":
            assert host_drives
            self.bits.append(level)
            if len(self.bits) == 16:
                assert sum(bit << n for n, bit in enumerate(self.bits)) == 0xE79E
                self.bits = []
                self.reset_ones = 0
                self.state = "second_reset"
            return
        if old == "second_reset":
            assert host_drives and level == 1
            self.reset_ones += 1
            if self.reset_ones == 51:
                self.state, self.idle_left = "activation_idle", 8
            return
        if old == "idle":
            assert host_drives and level == 0
            self.idle_left -= 1
            if self.idle_left == 0:
                self.state = "request"
            return
        super().rising(pins, level, host_drives)
        if old == "reset" and self.state == "activation_idle":
            self.state = "swj_select"
        if old == "ack" and self.state == "turn_host" and self.ack != 1:
            self.after_turn = "idle"
        if self.state == "idle":
            self.idle_left = 8

    def __call__(self, pins):
        self.cycle = pins.cycles
        self.controller.tick(pins, self)
        self.bus_low = self.controller.low
        super().__call__(pins)


NOW = ctypes.CFUNCTYPE(ctypes.c_uint64, ctypes.c_void_p)
DELAY = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32)
READ = ctypes.CFUNCTYPE(ctypes.c_uint32, ctypes.c_void_p)
WRITE = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32)


class Hal(ctypes.Structure):
    _fields_ = [("context", ctypes.c_void_p), ("now_us", NOW),
                ("delay_us", DELAY), ("read_gpio", READ), ("write_gpio", WRITE)]


class Harness:
    def __init__(self, dut, faulty=False, corrupt_after_halt=False):
        self.pins = Pins(dut)
        self.controller = Controller(faulty)
        self.peer = FullDebugPeer(self.controller, corrupt_after_halt)
        self.pins.peer = self.peer
        self.outputs = 0
        self.gpio_snapshot = 0
        self.clock_us = int(get_sim_time(unit="us"))
        self.callback_errors = []
        self.library = ctypes.CDLL(os.environ["C_HOST_LIBRARY"])
        self.library.rtl_host_run.argtypes = [Hal]
        self.library.rtl_host_run.restype = ctypes.c_int
        self.library.rtl_host_field.argtypes = [ctypes.c_uint]
        self.library.rtl_host_field.restype = ctypes.c_uint

        # Hold these objects alive for the full native call.
        self.callbacks = (NOW(lambda _: self.clock_us),
                          DELAY(self.safe_delay), READ(self.safe_read),
                          WRITE(self.safe_write))
        self.hal = Hal(None, *self.callbacks)

    def safe_delay(self, _, us):
        try:
            self.delay(us)
        except BaseException as exc:
            self.callback_errors.append(exc)

    def safe_read(self, _):
        if self.callback_errors:
            return 1 << 18  # Let the C host abort after a callback assertion.
        # The bridge runs no simulator concurrently with native code. Inputs
        # cannot change until delay/write resumes it, which refreshes this.
        return self.gpio_snapshot

    def safe_write(self, _, mask, value):
        try:
            self.write(mask, value)
        except BaseException as exc:
            self.callback_errors.append(exc)

    @resume
    async def delay(self, us):
        await self.pins.cycle(us * 20)
        self.clock_us = int(get_sim_time(unit="us"))
        self.refresh_inputs()

    def refresh_inputs(self):
        self.gpio_snapshot = (self.outputs | (self.pins.status()["ack"] << 11)
                              | (int(self.pins.dut.uo_out.value) << 12)
                              | (int(self.controller.marker) << 22))

    @resume
    async def write(self, mask, value):
        old = self.outputs
        self.outputs = (old & ~mask) | (value & mask)
        self.pins.data = self.outputs & 255
        self.pins.command_code = (self.outputs >> 9) & 3
        self.pins.request = (self.outputs >> 8) & 1
        self.pins.dut.rst_n.value = (self.outputs >> 20) & 1
        if self.outputs & (1 << 21) and not old & (1 << 21):
            self.controller.trigger()
        self.pins._drive_inputs()
        # One complete GPIO-write clock keeps the DUT clock exactly20MHz.
        # It is a declared host HAL cost, not a measured Pico instruction cost.
        await self.pins.cycle()
        self.clock_us = int(get_sim_time(unit="us"))
        self.refresh_inputs()

    @bridge
    def run(self):
        result = self.library.rtl_host_run(self.hal)
        if self.callback_errors:
            raise self.callback_errors[0]
        return result

    def report(self):
        keys = ["error", "commands", "transfers", "held_phase", "resumed",
                "hold_released", "application_mismatch",
                "completion_before_release", "target_may_be_halted"]
        return {key: self.library.rtl_host_field(i) for i, key in enumerate(keys)}


def save_case(name, report, h):
    path = Path(os.environ.get("C_HOST_REPORT_DIR", "build")) / (name + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"scenario": name, "host": report,
                               "core_cycles": h.pins.cycles,
                               "i2c_rising_edges": len(h.controller.observed),
                               "hold_release_cycle": h.controller.hold_release_cycle,
                               "stop_cycle": h.controller.stop_cycle,
                               "halt_events": h.peer.halt_events,
                               "status": "passed"}, indent=2) + "\n")


async def check_success(dut, faulty):
    h = Harness(dut, faulty=faulty)
    result = await h.run()
    report = h.report()
    dut._log.info("C host against RTL: %s", json.dumps(report, sort_keys=True))
    assert result == 1 and report["error"] == 0, report
    assert report["held_phase"] == (3 if faulty else 2)
    assert bool(report["application_mismatch"]) == faulty
    assert bool(report["completion_before_release"]) == faulty
    assert report["resumed"] and report["hold_released"]
    assert not report["target_may_be_halted"]
    await h.pins.cycle(1000)
    c = h.controller
    assert c.was_held and c.hold_rises == 0 and c.stop_cycle is not None
    assert c.observed == c.bits, (c.observed, c.bits)
    assert c.marker and c.phase == 3
    halt, resume_event = h.peer.halt_events[-2:]
    assert halt[1] and not resume_event[1]
    assert halt[0] < resume_event[0] < c.hold_release_cycle < c.stop_cycle
    assert any(halted and phase == (3 if faulty else 2)
               for _, halted, phase in h.peer.reads)
    assert h.pins.direction == 0
    save_case("early_completion" if faulty else "correct", report, h)


@cocotb.test()
async def c_host_correct_target(dut):
    await check_success(dut, False)


@cocotb.test()
async def c_host_exposes_early_completion(dut):
    await check_success(dut, True)


@cocotb.test()
async def c_host_bad_parity_resets_engine(dut):
    h = Harness(dut, corrupt_after_halt=True)
    result = await h.run()
    report = h.report()
    dut._log.info("C host parity failure against RTL: %s", json.dumps(report, sort_keys=True))
    assert result == 0 and report["error"] == 9, report  # PH_SWD_PARITY
    assert h.peer.halted and report["target_may_be_halted"]
    assert not report["resumed"] and not report["hold_released"]
    assert h.controller.was_held
    assert int(dut.rst_n.value) == 0
    assert int(dut.uio_oe.value) == 0
    await h.pins.cycle(2)
    assert int(dut.uio_out.value) == int(dut.uo_out.value) == 0
    save_case("bad_parity", report, h)
