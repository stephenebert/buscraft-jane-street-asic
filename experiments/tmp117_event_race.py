#!/usr/bin/env python3
"""Falsify a hypothetical timer-to-ALERT attachment to the 63-word reader.

THIS IS NOT AN EXISTING-CORE CAPABILITY OR A PRODUCTION RTL IMPLEMENTATION.
The program's initially armed DIR4 becomes DIR0.  A hypothetical independent
completion action then sets the existing ALERT output-enable bit once.  That
explicit model-side action has no implemented timer or instruction behind it.

At each clock, resolved physical inputs are captured from the pre-edge output
state.  Completion then sets ALERT's enable before the retiring instruction
updates that same register.  A same-edge SET-clear therefore wins.  The event
enters the input pipeline only on the following clock, and instructions see
its output feedback three clocks after completion, as in the physical-pad
feedback ordering of the existing RTL.  No retroactive input update is used.

Only the returned READY bits are compared against an independent atomic policy:
completion sets ready; each read-address ACK rising edge plus two clocks
snapshots and clears it, with completion first on a tie.  Busy configuration,
temperature changes, framing extensions, and a complete sensor are absent.
The point is to expose the race in simply attaching a timed pin update to the
existing software clear, not to claim an architecture or impossibility proof.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from experiments.tmp117_read_clear import read_clear_program
from tools.program_timing import ProgramMachine
from tools.protocol_program import direction


ROOT = Path(__file__).resolve().parents[1]
READY = 0x2000
HALF = 100
OP_NAMES = ("HALT/TRAP", "OUT", "WAIT", "JMP", "LOAD", "SHIFT", "COUNT", "LOOP",
            "WAITPIN", "INBIT", "SKIPNE", "DIR", "JPIN", "PAUSE", "LIMIT", "SET")


class Bus:
    """Pin-only controller plus an explicitly hypothetical completion action."""

    def __init__(self, words, clear_pc, offset=None, absolute_event=None):
        self.core = ProgramMachine(words, initial_inputs=15)
        self.words = words
        self.clear_pc = clear_pc
        self.offset = offset
        self.event_tick = absolute_event
        self.injected = False
        self.raw = 15
        self.tick = -1
        self.read_ack_rises = []
        self.snapshots = []
        self.trace_windows = ([] if absolute_event is None else
                              [(max(0, absolute_event - 3), absolute_event + 8)])
        self.trace = []
        self.alert_transitions = []
        self.clear_events = []
        self.ack_samples = []
        self.violations = []
        self.advance(32)

    def levels(self):
        return self.raw & ~(self.core.direction & ~self.core.output)

    def advance(self, clocks):
        for _ in range(clocks):
            self.tick += 1
            core = self.core
            # Sample PRE-edge pad values before the hypothetical output action.
            resolved_before = self.levels()
            direction_before = core.direction
            sync_before, pc_before = core.sync, core.pc
            eligible = (core.running and not core.paused and not core.wait
                        and core.watchdog != 1 and 0 <= pc_before < len(core.code))
            instruction = self.words[pc_before] if eligible else None
            completion = self.tick == self.event_tick
            if completion:
                if self.injected:
                    raise AssertionError("completion was injected twice")
                # HYPOTHETICAL shared-register action, not a legal host write or
                # an opcode of the unchanged core.  Existing instruction writes
                # below retain their normal priority after this proposed action.
                core.direction |= 4
                self.injected = True
            direction_after_event = core.direction
            core.step(resolved_before)
            if eligible and pc_before == self.clear_pc:
                self.clear_events.append(dict(tick=self.tick,
                                              ready_before_instruction=bool(direction_after_event & 4),
                                              coincident_completion=completion))
            if (direction_before ^ core.direction) & 4:
                self.alert_transitions.append(dict(tick=self.tick,
                                                  level=0 if core.direction & 4 else 1))
            if core.direction & ~5 or core.direction & core.output:
                self.violations.append(dict(tick=self.tick, reason="pin ownership"))
            if ((direction_before ^ core.direction) & 1) and self.raw & 2:
                self.violations.append(dict(tick=self.tick, reason="SDA changed during SCL high"))
            if any(start <= self.tick <= end for start, end in self.trace_windows):
                self.trace.append(dict(
                    tick=self.tick, pc_before=pc_before, pc_after=core.pc,
                    instruction_hex=f"{instruction:04x}" if instruction is not None else None,
                    instruction=OP_NAMES[instruction >> 12] if instruction is not None else None,
                    eligible=eligible, input_sync_before=sync_before,
                    sampled_alert_level=(sync_before >> 2) & 1,
                    physical_alert_level_before=(resolved_before >> 2) & 1,
                    hypothetical_completion=completion,
                    output_enable_before=direction_before,
                    output_enable_after_completion=direction_after_event,
                    output_enable_after_instruction=core.direction,
                    alert_level_after=0 if core.direction & 4 else 1,
                    clear_instruction=eligible and pc_before == self.clear_pc))

    def drive(self, sda, scl):
        self.raw = 12 | sda | (scl << 1)

    def start(self):
        self.drive(1, 0)
        self.advance(HALF)
        self.drive(1, 1)
        self.advance(HALF)
        self.drive(0, 1)
        self.advance(HALF)
        self.drive(0, 0)

    def stop(self):
        self.drive(0, 0)
        self.advance(HALF)
        self.drive(0, 1)
        self.advance(HALF)
        self.drive(1, 1)
        self.advance(HALF)

    def write(self, value, read_address=False):
        for bit in range(7, -1, -1):
            level = (value >> bit) & 1
            self.drive(level, 0)
            self.advance(HALF)
            self.drive(level, 1)
            self.advance(HALF)
        self.drive(1, 0)
        if read_address:
            # Predict the physical edge solely from this controller's schedule.
            physical_rise = self.tick + HALF + 1
            self.read_ack_rises.append(physical_rise)
            self.snapshots.append(physical_rise + 2)
            self.trace_windows.append((physical_rise - 3, physical_rise + 20))
            if len(self.read_ack_rises) == 1 and self.offset is not None:
                self.event_tick = physical_rise + self.offset
        self.advance(HALF)
        self.drive(1, 1)
        self.advance(HALF // 2)
        acknowledged = not bool(self.levels() & 1)
        self.ack_samples.append(dict(tick=self.tick, byte=value,
                                     acknowledged=acknowledged))
        if not acknowledged:
            raise AssertionError(("unexpected address/pointer NACK", value, self.tick))
        self.advance(HALF // 2)
        self.drive(1, 0)

    def read_byte(self, ack):
        value = 0
        for _ in range(8):
            self.drive(1, 0)
            self.advance(HALF)
            self.drive(1, 1)
            self.advance(HALF // 2)
            value = (value << 1) | (self.levels() & 1)
            self.advance(HALF // 2)
        self.drive(0 if ack else 1, 0)
        self.advance(HALF)
        self.drive(0 if ack else 1, 1)
        self.advance(HALF)
        self.drive(1, 0)
        return value

    def read_status(self):
        self.start()
        self.write(0x90)
        self.write(1)
        self.start()
        self.write(0x91, read_address=True)
        value = self.read_byte(True) << 8 | self.read_byte(False)
        self.stop()
        return value


def oracle_ready_bits(snapshot_ticks, completion_tick, initially_ready=False):
    """Independent event/snapshot model; no core, pin FSM, or configuration."""
    ready, pending = initially_ready, completion_tick
    result, events = [], []
    for tick in snapshot_ticks:
        if pending is not None and pending <= tick:
            ready = True
            events.append(dict(tick=pending, event="complete", ready=True))
            pending = None
        result.append(ready)
        events.append(dict(tick=tick, event="read_snapshot_clear", returned_ready=ready))
        ready = False
    return result, events


def case(words, clear_pc, name, offset=None, absolute_event=None, initially_ready=False):
    bus = Bus(words, clear_pc, offset, absolute_event)
    observed_words = [bus.read_status(), bus.read_status()]
    observed = [bool(word & READY) for word in observed_words]
    expected, oracle_events = oracle_ready_bits(bus.snapshots, bus.event_tick, initially_ready)
    healthy = (not bus.violations and bus.core.running and not bus.core.fault
               and bus.core.direction == 0
               and all(word & ~READY == 0x0404 for word in observed_words))
    if bus.event_tick is not None and not bus.injected:
        raise AssertionError("scheduled completion never occurred")
    if not healthy:
        raise AssertionError(("unhealthy framed run", name, observed_words, bus.violations))
    return dict(
        name=name, completion_offset_from_first_read_ack=offset,
        completion_tick=bus.event_tick, initially_ready=initially_ready,
        physical_read_ack_rises=bus.read_ack_rises, oracle_snapshot_ticks=bus.snapshots,
        observed_status_words=observed_words, observed_ready_bits=observed,
        expected_ready_bits=expected, matches_atomic_policy=observed == expected,
        event_lost=not any(observed) and any(expected),
        healthy_framing_and_execution=healthy, oracle_events=oracle_events,
        alert_transitions=bus.alert_transitions, software_clear_events=bus.clear_events,
        instruction_trace=bus.trace, core_clocks=bus.tick + 1,
    )


def evaluate():
    compiled = read_clear_program()
    if len(compiled.words) != 63 or compiled.words[1] != direction(4):
        raise AssertionError("read-clear source no longer has the expected 63-word fixture")
    words = list(compiled.words)
    words[1] = direction(0)
    rows = [case(words, compiled.labels["consume_ready"], f"offset-{offset}", offset=offset)
            for offset in range(9)]
    controls = [
        case(words, compiled.labels["consume_ready"], "early-completion", absolute_event=8),
        case(words, compiled.labels["consume_ready"], "late-surviving-completion", offset=16),
        case(compiled.words, compiled.labels["consume_ready"], "original-prearmed-reader",
             initially_ready=True),
    ]
    lost_offsets = [row["completion_offset_from_first_read_ack"] for row in rows if row["event_lost"]]
    matched_offsets = [row["completion_offset_from_first_read_ack"] for row in rows
                       if row["matches_atomic_policy"]]
    passed = (lost_offsets == [2, 3, 4, 5] and matched_offsets == [0, 1, 6, 7, 8]
              and all(row["matches_atomic_policy"] for row in controls))
    paths = ("experiments/tmp117_event_race.py", "experiments/tmp117_read_clear.py",
             "experiments/tmp117_isa_attempt.py", "tools/program_timing.py",
             "tools/spi_timing_contract.py", "tools/protocol_program.py")
    return dict(
        schema=1, passed=passed,
        scope="Falsifier of a HYPOTHETICAL timer-to-ALERT action; no such timer mode exists in the production core",
        success_meaning="The predicted lost-event counterexamples and passing controls were reproduced, not that the proposed architecture passes",
        program=dict(words=len(words), capacity_words=64, labels=compiled.labels,
                     hex_words=[f"{word:04x}" for word in words],
                     change=dict(index=1, original_hex=f"{compiled.words[1]:04x}",
                                 patched_hex=f"{words[1]:04x}", purpose="start with ready cleared")),
        hypothetical_action=dict(
            operation="core.direction |=4 at one supplied clock before instruction execution",
            input_order="resolve pads from pre-edge state, then apply completion, then execute instruction using old input_sync",
            simultaneous_clear="the instruction clear wins after completion's set",
            feedback="new output enters meta atT+1, sync atT+2, and instruction sampling atT+3",
            not_implemented=["autonomous counter", "trigger instruction", "new opcode", "production RTL change"]),
        atomic_oracle=dict(read_snapshot="physical read-address ACK rising edge+2 clocks",
                           tie_policy="completion before snapshot/clear", compared_field="READY bit13 only"),
        summary=dict(offset_cases=len(rows), control_cases=len(controls), lost_offsets=lost_offsets,
                     matching_offsets=matched_offsets,
                     simulated_core_clocks=sum(row["core_clocks"] for row in rows + controls)),
        offset_cases=rows, controls=controls,
        limitations=[
            "The event is injected into the model by the experiment; the unchanged core cannot perform that autonomous action",
            "No complete TMP117 busy/result/trigger lifecycle, RTL validation, or new hardware cost is established",
            "The atomic oracle is this experiment's declared ACK+2 policy, not an undocumented physical TMP117 sampling claim",
            "Counterexamples concern this pin-feedback and instruction-clear integration, not every possible ISA program or timer architecture",
            "Timer events, sticky state, and atomic read-clear are established engineering mechanisms; no originality claim follows",
        ],
        conclusion="Attaching an autonomous ready-pin action to the existing read-clear program can erase a completion without either read returning READY. Integration needs an explicit atomic event/snapshot/clear policy.",
        source_sha256={path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest() for path in paths},
    )


def main():
    report = evaluate()
    path = ROOT / "results/tmp117_event_race.json"
    path.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(dict(passed=report["passed"], **report["summary"], result=str(path)), indent=2))
    if not report["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
