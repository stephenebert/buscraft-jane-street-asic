#!/usr/bin/env python3
"""Bounded full-duration serial receiver/deadline probe on the unchanged ISA.

This uses a dedicated, otherwise unconnected P3 output/input feedback pad as
a timer marker.  TX holds an eight-step unary prescaler, COUNT its inner loop,
and RX the rolling received byte.  It does not implement I2C transactions,
transmit replies, TMP117 registers, read-clear, or a sensor conversion.  The
310000-clock deadline has the duration of the selected sensor experiment.

The useful contract is 50 kHz serial data: at least 200 core clocks in each
SCL phase.  A 100 kHz counterexample is recorded instead of claiming that
rate.  P3 and TX are unavailable for other work while this program runs.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from experiments.tmp117_core_probe import serial_waveform
from tools.program_timing import ProgramMachine
from tools.protocol_program import (
    Assembler, count, direction, in_bit, load, out, set_pin, shift, wait,
)


ROOT = Path(__file__).resolve().parents[1]
DEADLINE = 310000
SDA, SCL, ALERT, MARKER = 0, 1, 2, 3
PHASES = (0, 1, 350, 799)  # Half-clock units; four representatives, not a sweep.
PAYLOADS = (0xA6, 0x59, 0x81)


def program():
    """57 words, with 153-clock polling cells and an eight-period timer.

    Each period has 253 cells and a 41-clock outer transition.  SHIFT emits
    successive TX bits to P3: seven zeros, then one.  WAIT2 lets that output
    traverse the input synchronizer before JPIN tests it.  The last outer
    path is five clocks shorter to offset the initialization preceding the
    first polling cell.  ALERT consequently changes at clock 310000 when
    the initial OUT retires at clock zero.

    PC preserves the last SCL phase through an outer transition.  After the
    deadline, the same two-phase receiver continues without a countdown.
    P3 is a push-pull scratch output; ALERT alone uses an open-drain enable.
    """
    p = Assembler()
    p.emit(out(0), direction(1 << MARKER), load(0x80), count(253))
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
        p.emit(wait(0), wait(149))
        p.branch("loop", "pre_" + phase)
        p.branch("jmp", "outer_" + phase)
        p.label("pre_" + changed)
        p.emit(in_bit(SDA) if acquire else wait(0), wait(149))
        p.branch("loop", "pre_" + next_phase)
        p.branch("jmp", "outer_" + next_phase)
    for phase in ("low", "high"):
        p.label("outer_" + phase)
        p.emit(shift(MARKER), wait(2))
        p.branch("jpin", "finish_" + phase, MARKER, 1)
        p.emit(count(253), wait(32))
        p.branch("jmp", "pre_" + phase)
        p.label("finish_" + phase)
        p.emit(wait(28), set_pin(ALERT, 1, enable=True))
        p.branch("jmp", "post_" + phase)
    for phase, changed, next_phase, acquire in (
        ("low", "rise", "high", True),
        ("high", "fall", "low", False),
    ):
        p.label("post_" + phase)
        p.branch("jpin", "post_" + changed, SCL, int(phase == "low"))
        p.emit(wait(0), wait(149))
        p.branch("jmp", "post_" + phase)
        p.label("post_" + changed)
        p.emit(in_bit(SDA) if acquire else wait(0), wait(149))
        p.branch("jmp", "post_" + next_phase)
    return p.finish()


def static_waveform(scl):
    return dict(initial=13 | (scl << SCL), changes=[], rises=[],
                end_clock=DEADLINE + 250)


def run(words, waveform):
    core = ProgramMachine(words, initial_inputs=waveform["initial"])
    raw, cursor = waveform["initial"], 0
    captures, alerts, marker_changes = [], [], []
    unsafe = False
    previous_alert, previous_marker = 1, 1
    scl_at_deadline = None
    for clock in range(waveform["end_clock"] + 1):
        while (cursor < len(waveform["changes"])
               and waveform["changes"][cursor][0] <= clock * 2):
            raw = waveform["changes"][cursor][1]
            cursor += 1
        eligible = (core.running and not core.paused and not core.wait
                    and core.watchdog != 1 and 0 <= core.pc < len(core.code))
        op = core.code[core.pc][0] if eligible else None
        sampled = core.sync
        # SDA/SCL are controller inputs; P3 is exclusively the target's scratch
        # output, with its resolved pad fed back through the normal input path.
        resolved = (raw & ~core.direction) | (core.output & core.direction)
        core.step(resolved)
        if op == 9:
            captures.append(dict(clock=clock, value=sampled & 1,
                                 sampled_scl=(sampled >> SCL) & 1))
        if clock == DEADLINE:
            scl_at_deadline = (raw >> SCL) & 1
        alert = 0 if core.direction & (1 << ALERT) else 1
        marker = ((core.output >> MARKER) & 1
                  if core.direction & (1 << MARKER) else 1)
        if alert != previous_alert:
            alerts.append(dict(clock=clock, level=alert))
        if marker != previous_marker:
            marker_changes.append(dict(clock=clock, level=marker))
        previous_alert, previous_marker = alert, marker
        unsafe |= bool(core.direction & ~((1 << ALERT) | (1 << MARKER)))
        unsafe |= bool(core.direction & core.output & (1 << ALERT))
    expected = [edge["value"] for edge in waveform["rises"]]
    observed = [sample["value"] for sample in captures]
    rolling = 0
    for value in expected:
        rolling = ((rolling << 1) | value) & 255
    one_per_high = (len(captures) == len(expected)
                    and all(edge["time_units"] <= sample["clock"] * 2 < edge["fall_units"]
                            for sample, edge in zip(captures, waveform["rises"])))
    latencies = ([sample["clock"] * 2 - edge["time_units"]
                  for sample, edge in zip(captures, waveform["rises"])]
                 if len(captures) == len(expected) else [])
    return dict(alerts=alerts, marker_changes=marker_changes,
                expected_bits=len(expected), captured_bits=len(captures),
                data_correct=observed == expected, final_rx=core.rx,
                expected_rx=rolling, rx_correct=core.rx == rolling,
                one_capture_per_physical_high=one_per_high,
                samples_high=all(sample["sampled_scl"] for sample in captures),
                captured_before_deadline=sum(sample["clock"] < DEADLINE for sample in captures),
                captured_after_deadline=sum(sample["clock"] > DEADLINE for sample in captures),
                min_capture_latency_clocks=min(latencies) / 2 if latencies else None,
                max_capture_latency_clocks=max(latencies) / 2 if latencies else None,
                scl_at_deadline=scl_at_deadline, safe_pin_ownership=not unsafe,
                fault=core.fault, running=core.running, paused=core.paused,
                core_clocks=waveform["end_clock"] + 1)


def requirements(row):
    return dict(deadline=row["alerts"] == [dict(clock=DEADLINE, level=0)],
                capture=(row["data_correct"] and row["rx_correct"]
                         and row["one_capture_per_physical_high"] and row["samples_high"]),
                running_without_fault=row["running"] and not row["fault"] and not row["paused"],
                ownership=row["safe_pin_ownership"])


def evaluate():
    compiled = program()
    cases = []
    for payload in PAYLOADS:
        for phase in PHASES:
            wave = serial_waveform(phase, payload, high_clocks=200,
                                   low_clocks=200, bits=900)
            row = run(compiled.words, wave)
            cases.append(dict(payload=payload, phase_units=phase,
                              requirements=requirements(row), result=row))
    stalls = []
    for phase, payload in ((0, 0xA6), (799, 0x59)):
        wave = serial_waveform(phase, payload, stall=310100,
                               high_clocks=200, low_clocks=200, bits=900)
        row = run(compiled.words, wave)
        verdict = requirements(row)
        verdict["deadline_during_scl_low"] = row["scl_at_deadline"] == 0
        verdict["data_on_both_sides_of_deadline"] = (
            row["captured_before_deadline"] > 0 and row["captured_after_deadline"] > 0)
        stalls.append(dict(phase_units=phase, payload=payload, added_low_clocks=310100,
                           requirements=verdict, result=row))
    idle = {}
    for scl in (0, 1):
        row = run(compiled.words, static_waveform(scl))
        idle[str(scl)] = dict(requirements=requirements(row), result=row)
    mutant = list(compiled.words)
    mutant[compiled.labels["pre_low"] + 2] = wait(148)
    mutation_result = run(mutant, serial_waveform(0, 0xA6, high_clocks=200,
                                                low_clocks=200, bits=900))
    fast_result = run(compiled.words, serial_waveform(0, 0xA6, high_clocks=100,
                                                    low_clocks=100, bits=1700))
    all_rows = cases + stalls + list(idle.values())
    passed = (len(compiled.words) == 57
              and all(all(row["requirements"].values()) for row in all_rows)
              and not requirements(mutation_result)["deadline"]
              and not requirements(fast_result)["capture"])
    paths = ("experiments/tmp117_long_timer_probe.py", "experiments/tmp117_core_probe.py",
             "tools/program_timing.py", "tools/spi_timing_contract.py", "tools/protocol_program.py")
    return dict(
        schema=1, passed=passed,
        scope="Unchanged-ISA Python model: 15.5 ms deadline plus a bounded 50 kHz serial receiver",
        contract=dict(core_hz=20000000, deadline_clock=DEADLINE, deadline_ms=15.5,
                      serial_high_clocks=200, serial_low_clocks=200, serial_hz=50000,
                      phase_units_per_core_clock=2, phase_cases=list(PHASES),
                      initial_scl="Settled high or low; waveform data begins after initialization",
                      pins=dict(sda=SDA, scl=SCL, active_low_alert=ALERT,
                                dedicated_push_pull_timer_feedback=MARKER),
                      pin3="No external driver; normal output-pad/input-synchronizer feedback",
                      host_actions_after_start=0, added_registers=0, new_opcodes=0),
        program=dict(words=len(compiled.words), capacity=64, labels=compiled.labels,
                     hex_words=[f"{word:04x}" for word in compiled.words],
                     resources=["COUNT253 decremented once per balanced153-clock polling cell",
                                "TX0x80 unary prescaler shifted toP3 every253 cells",
                                "RX rolling input byte", "PC preserves SCL phase",
                                "P3 scratch output/input feedback", "P2 open-drain ALERT"],
                     period_clocks=253 * 153 + 41, periods=8,
                     initialization_offset_clocks=5, last_period_trim_clocks=5),
        summary=dict(nominal_cases=len(cases), stalled_cases=len(stalls), idle_cases=len(idle),
                     negative_controls=2,
                     simulated_core_clocks=sum(row["result"]["core_clocks"] for row in all_rows)
                     + mutation_result["core_clocks"] + fast_result["core_clocks"]),
        nominal_cases=cases, stalled_cases=stalls, idle_cases=idle,
        timing_mutation=dict(change="pre_low WAIT149 changed toWAIT148",
                             rejected_by_deadline_check=not requirements(mutation_result)["deadline"],
                             result=mutation_result),
        unsupported_100khz=dict(high_clocks=100, low_clocks=100,
                               rejected_by_capture_check=not requirements(fast_result)["capture"],
                               result=fast_result),
        limitations=[
            "No I2C START/address/ACK/STOP, 16-bit sensor result, configuration or read-clear",
            "TX is timer state and cannot simultaneously supply a reply byte",
            "P3 is dedicated scratch feedback and is unavailable for other state or protocols",
            "Nominal success is four phase representatives and three payloads, not an exhaustive timing proof",
            "100 kHz data capture fails this construction; no 100 kHz capability claim",
            "Python ISA execution only; no RTL replay, pad-timing, mapped-area or originality claim",
        ],
        conclusion="A full-duration autonomous deadline does not by itself require an added hardware timer. This bounded receiver still does not compose the complete TMP117 workload.",
        source_sha256={path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest() for path in paths},
    )


def main():
    report = evaluate()
    path = ROOT / "results/tmp117_long_timer_probe.json"
    path.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(dict(passed=report["passed"], words=report["program"]["words"],
                          **report["summary"], result=str(path)), indent=2))
    if not report["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
