#!/usr/bin/env python3
"""Bounded, executable current-core probe for the TMP117 investigation.

This is a serial-edge receiver with a fixed deadline, not a TMP117 or I2C
implementation.  The deadline is deliberately short (153.25 us at 20 MHz).
The generated program uses the real ISA and ProgramMachine, with no host
actions, new registers, opcodes, RTL, or private timer callbacks.

Run from the repository root:
    python3 -m experiments.tmp117_core_probe
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from tools.program_timing import ProgramMachine
from tools.protocol_program import (
    Assembler, count, direction, in_bit, out, pause, set_pin, wait, wait_pin,
)


ROOT = Path(__file__).resolve().parents[1]
SDA, SCL, ALERT = 0, 1, 2
CORE_PERIOD_NS = 50
ITERATIONS = 255
POLL_CLOCKS = 12
# OUT, DIR, COUNT, JPIN, JMP execute before the first polling iteration.
DEADLINE = 5 + ITERATIONS * POLL_CLOCKS
UNITS = 2  # Include external transitions coincident with and between core edges.


def polling_program():
    """PC holds SCL phase; COUNT holds time; RX receives a rolling data byte.

    Every path from one phase test to the next consumes exactly 12 clocks:
    JPIN (1), INBIT or WAIT0 (1), WAIT8 (9), LOOP/JMP (1).  The branch can
    therefore service input without changing the deadline.  Four equal-length
    exits assert ALERT, retaining the phase in their destination PC.  After
    the alert, reception continues; there is a two-clock scheduling gap once.
    """
    p = Assembler()
    p.emit(out(0), direction(0), count(ITERATIONS))
    p.branch("jpin", "initial_high", SCL, 1)
    p.branch("jmp", "pre_low")
    p.label("initial_high")
    p.branch("jmp", "pre_high")
    for phase, changed, next_phase, acquire in (
        ("low", "rise", "high", True),
        ("high", "fall", "low", False),
    ):
        p.label("pre_" + phase)
        p.branch("jpin", "pre_" + changed, SCL, int(phase == "low"))
        p.emit(wait(0), wait(8))
        p.branch("loop", "pre_" + phase)
        p.emit(set_pin(ALERT, 1, enable=True))
        p.branch("jmp", "post_" + phase)
        p.label("pre_" + changed)
        p.emit(in_bit(SDA) if acquire else wait(0), wait(8))
        p.branch("loop", "pre_" + next_phase)
        p.emit(set_pin(ALERT, 1, enable=True))
        p.branch("jmp", "post_" + next_phase)
    for phase, changed, next_phase, acquire in (
        ("low", "rise", "high", True),
        ("high", "fall", "low", False),
    ):
        p.label("post_" + phase)
        p.branch("jpin", "post_" + changed, SCL, int(phase == "low"))
        p.emit(wait(0), wait(8))
        p.branch("jmp", "post_" + phase)
        p.label("post_" + changed)
        p.emit(in_bit(SDA) if acquire else wait(0), wait(8))
        p.branch("jmp", "post_" + next_phase)
    return p.finish()


def blocking_program():
    """Negative control only: an instruction due before ALERT blocks on SCL.

    This asserts exactly at DEADLINE if SCL is already high.  Holding SCL low
    shows why this particular WAITPIN placement fails.  It is deliberately
    not presented as the best possible program; polling_program is that
    counterargument for this bounded receiver/deadline task.
    """
    return [out(0), direction(0), wait(DEADLINE - 4), wait_pin(SCL, 1),
            set_pin(ALERT, 1, enable=True), pause()]


def serial_waveform(phase_units=0, payload=0xA6, stall=None,
                    high_clocks=100, low_clocks=100, bits=32):
    """SDA changes at falling edges; SCL starts low, then clocks MSB first.

    `stall` extends the low phase immediately before bit 15.  There is no
    START, address, ACK, register pointer, or STOP in this receiver probe.
    """
    data = [(payload >> (7 - (i % 8))) & 1 for i in range(bits)]
    initial = 12 | data[0]  # ALERT/P3 pulled up; SCL low.
    raw, changes, rises = initial, [], []
    rise = 100 * UNITS + phase_units
    for index, value in enumerate(data):
        if index == 15 and stall is not None:
            rise += stall * UNITS
        raw = 12 | (1 << SCL) | value
        changes.append((rise, raw))
        fall = rise + high_clocks * UNITS
        rises.append(dict(time_units=rise, fall_units=fall, value=value))
        following = data[index + 1] if index + 1 < bits else 1
        raw = 12 | following
        changes.append((fall, raw))
        rise = fall + low_clocks * UNITS
    return dict(initial=initial, changes=changes, rises=rises,
                end_clock=(changes[-1][0] + UNITS - 1) // UNITS + 40)


def run(words, waveform):
    core = ProgramMachine(words, initial_inputs=waveform["initial"])
    raw, cursor = waveform["initial"], 0
    captures, alerts, unsafe_drive, scl_at_deadline = [], [], False, None
    previous_alert = 1
    for clock in range(waveform["end_clock"] + 1):
        while (cursor < len(waveform["changes"]) and
               waveform["changes"][cursor][0] <= clock * UNITS):
            raw = waveform["changes"][cursor][1]
            cursor += 1
        eligible = (core.running and not core.paused and not core.wait and
                    core.watchdog != 1 and 0 <= core.pc < len(core.code))
        op = core.code[core.pc][0] if eligible else None
        sampled = core.sync  # Exact old second stage used by the instruction.
        core.step(raw & ~(core.direction & ~core.output))
        if clock == DEADLINE:
            scl_at_deadline = (raw >> SCL) & 1
        if op == 9:
            captures.append(dict(clock=clock, value=sampled & 1,
                                 sampled_scl=(sampled >> SCL) & 1))
        alert = 0 if core.direction & (1 << ALERT) else 1
        if alert != previous_alert:
            alerts.append(dict(clock=clock, value=alert))
        previous_alert = alert
        unsafe_drive |= bool(core.direction & ~(1 << ALERT))
        unsafe_drive |= bool(core.direction & core.output)
    expected = [edge["value"] for edge in waveform["rises"]]
    observed = [sample["value"] for sample in captures]
    rolling = 0
    for bit in expected:
        rolling = ((rolling << 1) | bit) & 255
    latency_units = ([sample["clock"] * UNITS - edge["time_units"]
                      for sample, edge in zip(captures, waveform["rises"])]
                     if len(captures) == len(expected) else [])
    one_per_high = (len(captures) == len(expected) and
                    all(edge["time_units"] <= sample["clock"] * UNITS < edge["fall_units"]
                        for sample, edge in zip(captures, waveform["rises"])))
    return dict(
        alerts=alerts, expected_rising_edges=len(expected), captured_bits=len(captures),
        captures=captures, data_correct=observed == expected,
        rx=core.rx, expected_rx=rolling, rx_correct=core.rx == rolling,
        sample_high=all(sample["sampled_scl"] == 1 for sample in captures),
        one_capture_per_physical_high=one_per_high, scl_at_deadline=scl_at_deadline,
        capture_latency_units=latency_units,
        captured_before_deadline=sum(s["clock"] < DEADLINE for s in captures),
        captured_after_deadline=sum(s["clock"] > DEADLINE for s in captures),
        safe_open_drain=not unsafe_drive, fault=core.fault, running=core.running,
        paused=core.paused,
    )


def requirements(result):
    return dict(
        deadline=result["alerts"] == [dict(clock=DEADLINE, value=0)],
        data=(result["data_correct"] and result["rx_correct"] and result["sample_high"]
              and result["one_capture_per_physical_high"]),
        running_without_fault=result["running"] and not result["fault"] and not result["paused"],
        open_drain=result["safe_open_drain"],
    )


def compact(result):
    return {key: value for key, value in result.items()
            if key not in ("captures", "capture_latency_units")}


def constant_waveform(scl):
    return dict(initial=13 | (scl << SCL), changes=[], rises=[], end_clock=DEADLINE + 100)


def source_hashes():
    paths = ("experiments/tmp117_core_probe.py", "tools/program_timing.py",
             "tools/spi_timing_contract.py", "tools/protocol_program.py")
    return {path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest() for path in paths}


def evaluate():
    program = polling_program()
    failures, cases, extrema = [], 0, []
    sample_case = None
    # Every integer bus-phase offset within a 200-clock bit period, plus each
    # corresponding half-clock offset, for two nonconstant data words.
    for payload in (0xA6, 0x59):
        for phase in range(400):
            waveform = serial_waveform(phase, payload)
            result = run(program.words, waveform)
            verdict = requirements(result)
            cases += 1
            if not all(verdict.values()) and len(failures) < 5:
                failures.append(dict(payload=payload, phase_units=phase,
                                     requirements=verdict, result=compact(result)))
            extrema.extend(result["capture_latency_units"])
            if payload == 0xA6 and phase == 0:
                sample_case = compact(result)
    idle = {}
    for scl in (0, 1):
        result = run(program.words, constant_waveform(scl))
        idle[str(scl)] = dict(requirements=requirements(result), result=compact(result))
    stall_results = []
    for phase in range(24):
        waveform = serial_waveform(phase_units=phase, stall=600)
        result = run(program.words, waveform)
        verdict = requirements(result)
        verdict["deadline_during_scl_low"] = result["scl_at_deadline"] == 0
        stall_results.append(dict(phase_units=phase, requirements=verdict, result=compact(result)))
    blocking = {}
    for name, waveform in (
        ("idle_high", constant_waveform(1)),
        ("held_low", constant_waveform(0)),
        ("low_then_resumed", dict(initial=13, changes=[((DEADLINE + 300) * UNITS, 15)],
                                  rises=[], end_clock=DEADLINE + 400)),
    ):
        blocking[name] = compact(run(blocking_program(), waveform))
    # Negative control: one fewer clock in the no-rise path destroys the
    # phase-independent countdown.  This checks that timing tests can fail.
    mutant = list(program.words)
    mutant[program.labels["pre_low"] + 2] = wait(7)
    mutant_result = run(mutant, serial_waveform())
    # A deliberately unsupported fast waveform verifies that the receiver is
    # bounded rather than an edge queue. Keep the first reproducible miss.
    fast_counterexample = None
    for phase in range(24):
        result = run(program.words, serial_waveform(phase, high_clocks=2, low_clocks=10))
        if not result["data_correct"]:
            fast_counterexample = dict(high_clocks=2, low_clocks=10, phase_units=phase,
                                       result=compact(result))
            break
    passed = (not failures and all(all(row["requirements"].values()) for row in idle.values())
              and all(all(row["requirements"].values()) for row in stall_results)
              and blocking["idle_high"]["alerts"] == [dict(clock=DEADLINE, value=0)]
              and blocking["held_low"]["alerts"] == []
              and blocking["low_then_resumed"]["alerts"] == [dict(clock=DEADLINE + 303, value=0)]
              and not requirements(mutant_result)["deadline"] and fast_counterexample is not None)
    return dict(
        schema_version=1, passed=passed, kind="current ISA digital-model bounded capability probe",
        claim="A branch-balanced polling program can capture serial data and meet a fixed ALERT deadline while SCL is low, without a separate timer extension.",
        does_not_establish=[
            "TMP117 emulation, I2C target framing, ACKs, register pointer, 16-bit register bank, or read-clear behavior",
            "A real TMP117 conversion-duration program; this probe uses a 153.25 us synthetic deadline",
            "A complete 64-word sensor program or impossibility of one",
            "Pad timing, metastability bounds, RTL execution, ASIC area, novelty, or competition selection",
        ],
        contract=dict(core_hz=20_000_000, core_period_ns=CORE_PERIOD_NS,
                      deadline_clock=DEADLINE, deadline_us=DEADLINE * CORE_PERIOD_NS / 1000,
                      countdown_iterations=ITERATIONS, poll_clocks=POLL_CLOCKS,
                      nominal_scl_high_clocks=100, nominal_scl_low_clocks=100,
                      nominal_bus_hz=100_000, pins=dict(sda=0, scl=1, alert=2),
                      synchronization="Instruction consumes old second-stage sync; two raw sampling edges precede use.",
                      coincidence="External transition precedes the core edge; half-clock phases cover noncoincident transitions.",
                      payload_contract="SDA stable from preceding SCL fall through the high phase; no START/STOP/ACK framing.",
                      initial_state="SCL is settled before execution; initial phase is learned before polling starts.",
                      host_actions_during_run=0),
        program=dict(words=len(program.words), capacity_words=64,
                     hex_words=[f"{word:04x}" for word in program.words], labels=program.labels,
                     state_used=["PC encodes prior SCL phase and pre/post deadline phase",
                                 "8-bit COUNT decremented once per 12-clock iteration",
                                 "8-bit RX holds most recently captured eight bits",
                                 "existing WAIT counter for 9-clock fixed padding",
                                 "P2 output latch zero and output-enable for active-low ALERT"],
                     no_added_state=True, watchdog_used=False, tx_used=False,
                     post_alert_scheduling_gap_clocks=2),
        phase_sweep=dict(cases=cases, payloads=[0xA6, 0x59], phase_units=list(range(400)),
                         units_per_core_clock=UNITS, failures=failures,
                         min_capture_latency_clocks=min(extrema) / UNITS,
                         max_capture_latency_clocks=max(extrema) / UNITS,
                         representative=sample_case),
        idle=idle, stall=dict(added_low_clocks=600, cases=len(stall_results), results=stall_results),
        waitpin_negative_control=dict(words=len(blocking_program()), results=blocking),
        unbalanced_negative_control=dict(change="pre_low WAIT8 changed to WAIT7", result=compact(mutant_result),
                                         deadline_check_rejects=not requirements(mutant_result)["deadline"]),
        unsupported_fast_counterexample=fast_counterexample,
        conclusion="The independent-deadline gap cannot be inferred from WAITPIN alone. Full sensor framing, read-clear state and realistic conversion duration remain unimplemented, rather than proven impossible.",
        sources_sha256=source_hashes(),
    )


def main():
    report = evaluate()
    target = ROOT / "results/tmp117_core_probe.json"
    target.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(dict(passed=report["passed"], words=report["program"]["words"],
                          deadline_us=report["contract"]["deadline_us"],
                          phase_cases=report["phase_sweep"]["cases"],
                          stall_cases=report["stall"]["cases"], result=str(target))))
    if not report["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
