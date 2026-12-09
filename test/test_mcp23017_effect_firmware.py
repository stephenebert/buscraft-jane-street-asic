"""Public-pin feasibility checks; no private RTL state is inspected.

This is a bounded 16-bit register read, not a complete MCP23017 model. P3 is
explicit debugger policy and bus stretching outside streaming bytes is
instrumentation. The source-grounded application is checked separately.
"""

import json
import os
from pathlib import Path

import cocotb

from experiments.mcp23017_effect_firmware import firmware, MAX_CLEAR_CYCLES
from test_eeprom_breakpoint import Controller, Host, WireObserver, wait_until
from test_programmable_output import Pins


class TwoByteController(Controller):
    """Use the existing controller's edge scheduler for a two-byte random read."""

    def __init__(self, half_period):
        self.policy = 0
        self.half_period = half_period
        # Existing constructor checks read_len=1 before calling virtual _read.
        super().__init__(dict(addr=0x20, tx=[0x10], op="write_read", read_len=1))
        self.request["read_len"] = 2

    def _add(self, value, count=100, wait_scl=False, kind=None):
        super()._add(value, self.half_period, wait_scl, kind)

    def _read(self):
        for byte_index in range(2):
            for _ in range(8):
                self._add(1)
                self._add(3, wait_scl=True, kind="sample_read")
            self._add(byte_index)  # ACK byte 0; NACK byte 1.
            self._add(byte_index | 2, wait_scl=True)
            self._add(1)

    def step(self, pins):
        super().step(pins)
        pins.set_external((pins.external_value & 3) | (self.policy << 3), 11)


def check_effect_trace(record):
    """Assess public edge/output observations, not the firmware instruction list."""
    assert record["bytes"] == [1, 0], record
    assert record["master_acks"] == [0, 1], record
    assert record["target_acks"] == [0, 0, 0], record
    assert record["wire_segments"] == [
        dict(bytes=[0x40, 0x10], acks=[0, 0]),
        dict(bytes=[0x41, 1, 0], acks=[0, 0, 1]),
    ], record
    assert not record["violations"], record["violations"]
    clear_indices = [i for i, selected in enumerate(record["clear_bytes"]) if selected]
    expected_count = bool(clear_indices)
    assert len(record["clear_cycles"]) == expected_count, record
    for index, response in enumerate(record["responses"]):
        rises, falls = response["rises"], response["falls"]
        assert len(rises) == len(falls) == 9, response
        assert len(response["held"]) == 0, response
        expected_irq = int(bool(clear_indices and index > clear_indices[0]))
        assert response["pause_irq"] == expected_irq, response
        assert response["hold_rises"] == 0, response
        assert response["enable_losses"] == 0, response
        if clear_indices and index == clear_indices[0]:
            elapsed = record["clear_cycles"][0] - falls[7]
            assert 0 < elapsed <= MAX_CLEAR_CYCLES, elapsed
            assert record["clear_cycles"][0] < rises[8], record


async def run_case(dut, program, spec):
    pins = Pins(dut)
    pins.set_external(3, 11)
    await pins.reset()
    await pins.load(program.words)
    await pins.start(program.words, model=False)
    await pins.advance_to_pause()
    host = Host(pins, program)
    await host.routine("irq_assert")
    assert pins.direction == 4 and pins.resolved_pins() & 4 == 0
    controller = None
    observer = WireObserver()
    trace = []
    previous = pins.resolved_pins()
    active_response = None
    responses, clear_cycles = [], []

    def observe(stage):
        nonlocal previous
        value = pins.resolved_pins()
        observer.observe(pins, stage)
        trace.append(dict(cycle=pins.cycles, stage=stage, value=value,
                          output=pins.protocol_output, direction=pins.direction,
                          controller=pins.external_value))
        if not previous & 4 and value & 4:
            clear_cycles.append(pins.cycles)
        if active_response is not None:
            if not previous & 2 and value & 2:
                active_response["rises"].append(pins.cycles)
            if previous & 2 and not value & 2:
                active_response["falls"].append(pins.cycles)
            if not pins.direction & 4:
                active_response["enable_losses"] += 1
            if active_response["rises"] and len(active_response["falls"]) < 9:
                if pins.direction & 2:
                    active_response["held"].append(pins.cycles)
        assert pins.direction & 4, "IRQ enable lost during bus operation"
        previous = value

    def peer(unused):
        observe("rtl")
        if controller is not None:
            controller.step(pins)
        observe("controller")

    pins.peer = peer
    await host.launch("start")
    controller = TwoByteController(spec["half_period"])
    await pins.advance_to_pause()
    assert await host.snapshot("write_address") == 0x40
    await host.routine("ack")
    await host.routine("receive")
    assert await host.snapshot("register") == 0x10
    await host.routine("ack")
    await host.routine("boundary")
    await host.routine("receive")
    assert await host.snapshot("read_address") == 0x41
    await host.routine("ack")
    master_acks = []
    for index, byte in enumerate((1, 0)):
        controller.policy = int(spec["clear_bytes"][index])
        pins.set_external((pins.external_value & 3) | controller.policy << 3, 11)
        response = dict(index=index, rises=[], falls=[], held=[], enable_losses=0,
                        pause_irq=int(bool(pins.resolved_pins() & 4)), hold_rises=0)
        previous_rises = observer.rises
        await pins.cycle(spec["delay"])
        response["hold_rises"] = observer.rises - previous_rises
        assert pins.direction & 3 == 2
        active_response = response
        await host.routine("transmit", byte)
        active_response = None
        master_acks.append((await host.snapshot("master_ack_%d" % index)) & 1)
        responses.append(response)
    await host.routine("final_stop")
    await wait_until(pins, lambda: controller.done)
    assert pins.direction == 4
    result = dict(spec, bytes=controller.read_bytes, master_acks=master_acks,
                  target_acks=controller.acks, clear_cycles=clear_cycles,
                  responses=responses, violations=observer.violations,
                  wire_segments=[dict(bytes=s["bytes"], acks=s["acks"])
                                 for s in observer.segments], trace=trace)
    check_effect_trace(result)
    return result


@cocotb.test()
async def mcp23017_effect_public_pin_gate(dut):
    output = Path(os.environ["MCP23017_EFFECT_OUTPUT"])
    output.parent.mkdir(parents=True, exist_ok=True)
    program = firmware()
    report = dict(status="incomplete", firmware=dict(words=program.words,
                  labels=program.labels, word_count=len(program.words)), cases=[])
    assert len(program.words) <= 64
    try:
        for name, selected in (("clear_a", [True, False]),
                               ("clear_b", [False, True]),
                               ("preserve", [False, False])):
            for delay in (0, 4096):
                for half in (100, 40):
                    spec = dict(name=name, clear_bytes=selected, delay=delay,
                                half_period=half)
                    report["cases"].append(await run_case(dut, program, spec))
                    output.write_text(json.dumps(report, indent=2) + "\n")
        # Deliberately corrupt measured traces: oracle must reject a clear at
        # the next byte's end and a missing clear despite identical data bytes.
        import copy
        first = report["cases"][0]
        mutations = []
        for mutation in ("late_clear", "missing_clear"):
            bad = copy.deepcopy(first)
            bad["clear_cycles"] = ([bad["responses"][1]["falls"][7]]
                                   if mutation == "late_clear" else [])
            try:
                check_effect_trace(bad)
            except AssertionError:
                mutations.append(dict(name=mutation, rejected=True))
            else:
                raise AssertionError("trace oracle accepted " + mutation)
        report.update(status="passed", negative_oracle_checks=mutations)
    finally:
        output.write_text(json.dumps(report, indent=2) + "\n")
