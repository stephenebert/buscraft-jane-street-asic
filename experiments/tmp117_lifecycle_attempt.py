#!/usr/bin/env python3
"""Reviewable trigger/read integration attempt on the unchanged 64-word ISA.

The executable is a checked trigger-receipt building block, not a sensor.
The integrated construction is symbolic, exceeds capacity and is never run
on an enlarged interpreter. It deliberately omits the conversion timer.
Run: python3 -m experiments.tmp117_lifecycle_attempt
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from experiments.tmp117_isa_attempt import acknowledge, check_byte, receive, run, stop, Waveform
from experiments.tmp117_read_clear import read_clear_program
from tools.protocol_program import (
    Assembler, direction, out, set_pin, skip_ne, trap, wait_pin,
)


ROOT = Path(__file__).resolve().parents[1]
SDA, SCL, ALERT, PHASE = 0, 1, 2, 3


def trigger_receipt_program():
    """57 words: validate90,01,0c,04 in order and share one ACK routine.

    RX remains the validated byte throughout ACK, so its value dispatches
    the return path. This does not accept the four values in arbitrary order:
    each receiver has its own expected-byte check before reaching ACK.
    """
    p = Assembler()
    p.emit(out(0))
    p.label("start")
    p.emit(wait_pin(SDA, 1), wait_pin(SCL, 1), wait_pin(SDA, 0))
    p.branch("jpin", "address", SCL, 1)
    p.branch("jmp", "start")
    stages = (("address", 0x90), ("pointer", 1), ("high", 0x0c), ("low", 4))
    for index, (name, byte) in enumerate(stages):
        p.label(name)
        receive(p, name + "_bit")
        check_byte(p, byte, name + "_valid")
        if index < len(stages) - 1:
            p.branch("jmp", "ack")
    p.label("ack")
    acknowledge(p)
    for byte, following in ((0x90, "pointer"), (1, "high"), (0x0c, "low")):
        p.emit(skip_ne(byte))
        p.branch("jmp", following)
    stop(p)
    return p.finish()


def symbolic_record(p):
    branches = {index for index, *_ in p.fixups}
    try:
        p.finish()
    except ValueError as exc:
        rejection = str(exc)
    else:
        raise AssertionError("Expected oversized construction to be rejected")
    return dict(words=len(p.words), capacity_words=64, labels=p.labels,
                non_branch_hex_words={str(i): f"{word:04x}" for i, word in enumerate(p.words)
                                      if i not in branches},
                branches=[dict(index=index, opcode=opcode, target=label,
                               target_address=p.labels[label], pin=pin, level=level)
                          for index, opcode, label, pin, level in p.fixups],
                assembler_rejection=rejection, executed=False)


def integration_construction():
    """90-word symbolic startup-trigger plus repeated read-clear attempt.

    Reuse the existing checked address/pointer decoder and complete read
    paths. P3, explicitly an additional externally visible state pin here,
    starts low to select the one startup trigger and becomes released after
    its high byte. The two configuration bytes share receive and ACK code.
    Final-ACK rising marks immediate READY solely as an integration marker;
    no conversion latency, result replacement, or autonomous timing is claimed.
    """
    original = read_clear_program()
    junction = original.labels["read_address"] - 1
    assert original.words[junction] == 0x3000 | original.labels["start"]
    p = Assembler()
    for index, word in enumerate(original.words):
        p.label(f"old_{index}")
        if index == 1:
            p.emit(direction(8))  # Initially not ready; P3 marks startup trigger.
        elif index == junction:
            p.branch("jpin", f"old_{original.labels['start']}", PHASE, 1)
            check_byte(p, 0x91, "trigger_pointer_valid")
            p.label("configuration_receive")
            receive(p, "configuration_bit")
            p.branch("jpin", "configuration_low_check", PHASE, 1)
            check_byte(p, 0x0c, "configuration_high_valid")
            p.emit(set_pin(PHASE, 0, enable=True))
            p.branch("jmp", "configuration_ack")
            p.label("configuration_low_check")
            check_byte(p, 0x04, "configuration_low_valid")
            p.label("configuration_ack")
            p.emit(wait_pin(SCL, 0), set_pin(SDA, 1, enable=True), wait_pin(SCL, 1),
                   skip_ne(0x04), set_pin(ALERT, 1, enable=True),
                   wait_pin(SCL, 0), set_pin(SDA, 0, enable=True))
            p.emit(skip_ne(0x0c))
            p.branch("jmp", "configuration_receive")
            p.branch("jmp", f"old_{original.labels['start']}")
        else:
            opcode, arg = word >> 12, word & 0xfff
            if opcode in (3, 7):
                p.branch("jmp" if opcode == 3 else "loop", f"old_{arg & 63}")
            elif opcode == 12:
                p.branch("jpin", f"old_{arg & 63}", (arg >> 6) & 3, (arg >> 8) & 1)
            else:
                p.emit(word)
    return symbolic_record(p)


def trigger_waveform(values=(0x90, 1, 0x0c, 4), phase=0, half=100, stall=0):
    w = Waveform(phase, half)
    w.start()
    for index, byte in enumerate(values):
        w.write(byte, f"byte{index}", stretch_bit=3, stretch=stall if index == 2 else 0)
    return w.finish()


def evaluate():
    program = trigger_receipt_program()
    positives = []
    for phase in (0, 1):
        for half in (26, 100):
            for stall in (0, 311000):
                positives.append(dict(phase_units=phase, half_clocks=half, stall_clocks=stall,
                                      result=run(program.words, trigger_waveform(phase=phase, half=half, stall=stall))))
    negatives = []
    for values in ((0x92, 1, 0x0c, 4), (0, 1, 0x0c, 4),
                   (0x90, 0, 0x0c, 4), (0x90, 2, 0x0c, 4),
                   (0x90, 1, 4, 0x0c), (0x90, 1, 0x0c, 0x0c),
                   (0x90, 1, 0x0c, 5)):
        result = run(program.words, trigger_waveform(values=values))
        negatives.append(dict(bytes=list(values), result=result,
                              rejected=result["fault"] and result["released"] and result["safe_open_drain"]))
    symbolic = integration_construction()
    paths = ("experiments/tmp117_lifecycle_attempt.py", "experiments/tmp117_read_clear.py",
             "experiments/tmp117_isa_attempt.py", "tools/protocol_program.py",
             "tools/program_timing.py", "tools/spi_timing_contract.py")
    return dict(
        schema_version=1,
        passed=all(row["result"]["passed"] for row in positives) and
               all(row["rejected"] for row in negatives) and
               symbolic["words"] > 64 and not symbolic["executed"],
        scope="Executable shared-ACK trigger receipt plus rejected symbolic startup/read integration",
        executable=dict(words=len(program.words), capacity_words=64,
                        labels=program.labels, hex_words=[f"{w:04x}" for w in program.words],
                        behavior="Checks address48/write, pointer1, configuration0c04 in order; ACKs; observes STOP; halts released.",
                        omissions="No register mutation, READY update, timer, or subsequent reads; no early-STOP recovery."),
        positive_cases=dict(cases=len(positives), results=positives),
        rejection_controls=dict(cases=len(negatives), results=negatives),
        symbolic_integration=symbolic,
        integration_accounting=dict(
            unchanged_base_read_clear_words=63, integrated_words=symbolic["words"],
            net_added_words=symbolic["words"] - 63,
            sharing=["Existing address and pointer decoder and all read-clear/transmit code are retained",
                     "The two trigger data bytes share one8-bit receive loop and oneACK routine",
                     "Validated RX data selects shared ACK return paths; byte ordering remains checked"],
            explicit_relaxations=["The first write is the complete trigger; after it, only pointer/read transactions are supported",
                                  "P3 is a declared external state pin with pull-up; full sensor contract leavesP3 unused",
                                  "READY asserts immediately as a final-ACK integration marker; the310000-clock deadline is absent",
                                  "Temperature remains fixed0x0c04; old/new result transition is absent",
                                  "No partial-write STOP recovery or retrigger handling"],
            remaining_work=["Fit even this relaxed construction into64words", "Remove theP3 phase dependency for the3-pin subset",
                            "Implement trigger/pointer-termination discrimination for general transaction order",
                            "Add autonomous conversion timing and result update while serving bus traffic"],
            limitation="90words is the size of this explicit construction, not a lower bound on all programs. No oversized instruction or relocated branch was executed."),
        conclusion="Sharing ACK dispatch improves a real trigger-receipt routine to57words. The attempted startup-trigger/read-clear integration is90words before realistic timing and does not meet the selected sensor contract. The complete64-word sensor remains unimplemented; this does not justify new hardware by itself.",
        sources_sha256={name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in paths},
    )


def main():
    report = evaluate()
    target = ROOT / "results/tmp117_lifecycle_attempt.json"
    target.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(dict(passed=report["passed"], trigger_words=report["executable"]["words"],
                          symbolic_words=report["symbolic_integration"]["words"],
                          positive_cases=report["positive_cases"]["cases"],
                          rejection_controls=report["rejection_controls"]["cases"],
                          result=str(target))))
    if not report["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
