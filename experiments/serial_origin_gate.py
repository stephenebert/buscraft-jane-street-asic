#!/usr/bin/env python3
"""Three value-silent serial-program mutations and a compact trace comparator.

Run from the repository root: python3 experiments/serial_origin_gate.py
This uses the existing executable-word interpreter. It is not an RTL, pad,
metastability, integrated-area or exhaustive protocol-timing experiment.
"""

import hashlib
import json
from collections import Counter
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.serial_origin_model import (Origin, Shadow, controls, replay,
                                              trace_storage_bits)
from tools.program_timing import ProgramMachine
from tools.protocol_program import (Assembler, copy_rx, count, direction, halt,
                                    in_bit, limit, out, pause, set_pin, shift,
                                    wait, wait_pin)


LABEL_BITS = 21
LIVE_LABELS = 24
LABEL_PAYLOAD_BITS = LABEL_BITS * LIVE_LABELS


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def program(kind, faulty=False):
    """Mutations replace exactly one word or two equal-cycle receive slots."""
    p = Assembler()
    p.emit(out(0), direction(0), limit(256), wait_pin(3, 1), wait_pin(3, 0))

    def receive_loop(name):
        p.emit(count(8))
        p.label(name)
        p.emit(wait_pin(2, 0), wait_pin(2, 1), in_bit(0))
        p.branch("loop", name)

    if kind == "stale_frame":
        receive_loop("first_receive")
        p.emit(copy_rx(reverse=True), wait_pin(3, 1), wait_pin(3, 0))
    p.emit(set_pin(1, 1, enable=True))
    if kind == "duplicate_sample":
        for slot in range(8):
            p.emit(wait_pin(2, 0), wait_pin(2, 1))
            p.emit(wait(0) if faulty and slot == 3 else in_bit(0))
            p.emit(in_bit(0) if faulty and slot == 2 else wait(0))
    else:
        receive_loop("receive")
    p.label("response_copy")
    if faulty and kind == "stale_frame":
        p.emit(wait(0))
    else:
        p.emit(copy_rx(reverse=not (faulty and kind == "missing_reverse")))
    p.emit(count(8))
    p.label("reply")
    p.emit(wait_pin(2, 0), shift(1), wait_pin(2, 1))
    p.branch("loop", "reply")
    p.emit(wait_pin(2, 0), set_pin(1, 0, enable=True), wait_pin(3, 1), pause(), halt())
    return p.finish()


def waveform(commands):
    """A final command+reply frame, preceded by optional capture-only frames.

    External transitions precede coincident core steps; reply samples follow
    those steps. Twelve clocks per phase, with MOSI changing at falling SCK.
    Pin 1 is a pull-up and the emulator may drive only that pin under CS low.
    """
    changes, samples = {}, []
    start = 32
    for frame, command in enumerate(commands, 1):
        reply = frame == len(commands)
        changes[start] = command >> 7
        rising = start + 8
        nbits = 16 if reply else 8
        for bit in range(nbits):
            data = (command >> (7 - bit)) & 1 if bit < 8 else 1
            changes[rising] = 4 | data
            if bit >= 8:
                samples.append(rising)
            falling = rising + 12
            next_data = (command >> (6 - bit)) & 1 if bit < 7 else 1
            changes[falling] = next_data
            rising = falling + 12
        # One complete low phase after the final fall allows normal release.
        changes[rising] = 8
        start = rising + 32
    return changes, samples, start


def origins(frame, edges):
    return tuple(Origin("pin", frame, edge, 0) for edge in edges)


def encode_snapshot(snapshot):
    return {key: [origin._asdict() for origin in labels]
            for key, labels in snapshot.items()}


def numeric_state(core):
    return {name: getattr(core, name) for name in (
        "pc", "tx", "rx", "count", "wait", "watchdog", "output", "direction",
        "running", "paused", "fault", "meta", "sync")}


def trace_summary(shadow):
    return dict(payload_bits=shadow.trace_bits, event_count=len(shadow.events),
                events_by_type=dict(sorted(Counter(e[0] for e in shadow.events).items())),
                fits_label_payload=shadow.trace_bits <= LABEL_PAYLOAD_BITS,
                events=list(shadow.events))


def run(words, commands):
    changes, samples, end = waveform(commands)
    core = ProgramMachine(words, initial_inputs=10)
    plain = ProgramMachine(words, initial_inputs=10)
    shadow = Shadow()
    raw, ownership, replay_checks, numeric_checks = 8, True, 0, 0
    response, enables, emitted, query = [], [], [], None
    for tick in range(end + 1):
        raw = changes.get(tick, raw)
        resolved = (raw | 2) & ~(core.direction & ~core.output)
        plain_raw = (raw | 2) & ~(plain.direction & ~plain.output)
        shadow.step(core, resolved)
        plain.step(plain_raw)
        if numeric_state(core) != numeric_state(plain):
            raise AssertionError("observer changed executable state")
        numeric_checks += 1
        if replay(shadow.events) != shadow.snapshot():
            raise AssertionError("independent semantic trace reconstruction mismatch")
        replay_checks += 1
        if not shadow.valid:
            raise AssertionError("unexpected origin counter overflow in fixed demo")
        enabled = bool(core.direction & 2)
        ownership &= not bool(core.direction & ~2) and not (enabled and bool(raw & 8))
        if tick in samples:
            response.append((core.output >> 1) & 1 if enabled else 1)
            enables.append(enabled)
            emitted.append(shadow.output[1])
            if query is None:
                query = dict(tick=tick, numeric_state=numeric_state(core),
                             live_origins_lsb_first=encode_snapshot(shadow.snapshot()),
                             trace=trace_summary(shadow))
    assert len(response) == 8 and query is not None
    # This exported prefix must remain the first-query witness after execution
    # continues; retaining the mutable event list would silently change it.
    assert encode_snapshot(replay(query["trace"]["events"])) == query["live_origins_lsb_first"]
    assert trace_storage_bits(query["trace"]["events"]) == query["trace"]["payload_bits"]
    assert len(query["trace"]["events"]) == query["trace"]["event_count"]
    value = sum(bit << (7 - index) for index, bit in enumerate(response))
    result = dict(program_words_hex=[f"{word:04x}" for word in words],
                  program_sha256=digest(words), commands=commands,
                  waveform_sha256=digest([sorted(changes.items()), samples, end]),
                  response=value, command_readback=core.rx,
                  response_enabled=enables, ownership_ok=ownership,
                  paused=core.paused, fault=core.fault, released=core.direction == 0,
                  capture_valid=shadow.valid, response_sample_ticks=samples,
                  response_origins=[o._asdict() for o in emitted],
                  first_response_query=query, completed_trace=trace_summary(shadow),
                  final_origins_lsb_first=encode_snapshot(shadow.snapshot()),
                  numeric_equivalence_step_checks=numeric_checks,
                  independent_replay_step_checks=replay_checks)
    return result, tuple(emitted)


def ordinary_checks(result, command):
    return dict(response=result["response"] == command,
                capture=result["command_readback"] == command,
                enables=all(result["response_enabled"]),
                ownership=result["ownership_ok"] and result["released"],
                completion=result["paused"] and not result["fault"])


def declared_monitors(events, response_frame):
    """Narrow contract checks on semantic events, not a synthesized circuit.

    For this declared workload every frame receives exactly eight bits before
    COPY, and a reply must use that frame in reversed RX-register order. These
    simple predicates cannot replace arbitrary posthoc origin inspection.
    """
    counts, consecutive = Counter(), True
    rx_frame, tx_frame, reverse = None, None, None
    freshness_ok, order_ok = True, True
    first_bad_edge = None
    for event in events:
        if event[0] == "IN":
            _, frame, edge, pin, right = event
            counts[frame] += 1
            if pin != 0 or right or edge != counts[frame]:
                consecutive = False
                if first_bad_edge is None:
                    first_bad_edge = dict(frame=frame, expected_edge=counts[frame], actual_edge=edge)
            rx_frame = frame
        elif event[0] == "COPY":
            tx_frame = rx_frame if counts[rx_frame] == 8 else None
            reverse = event[1]
        elif event[0] == "SHIFT":
            freshness_ok &= tx_frame == response_frame
            order_ok &= reverse is True
    consecutive &= bool(counts) and all(n == 8 for n in counts.values())
    return dict(consecutive_acquisitions=consecutive, current_frame_tx=freshness_ok,
                declared_serial_order=order_ok, first_bad_edge=first_bad_edge)


def main():
    semantic = controls()
    cases = []
    specifications = [
        ("duplicate_sample", [0], 1, [1, 2, 3, 3, 5, 6, 7, 8], "consecutive_acquisitions"),
        ("stale_frame", [0, 0], 1, list(range(1, 9)), "current_frame_tx"),
        ("missing_reverse", [0xA5], 1, list(range(8, 0, -1)), "declared_serial_order"),
    ]
    for kind, commands, bad_frame, bad_edges, monitor in specifications:
        correct_program, faulty_program = program(kind), program(kind, faulty=True)
        correct, correct_origins = run(correct_program.words, commands)
        faulty, faulty_origins = run(faulty_program.words, commands)
        expected = origins(len(commands), range(1, 9))
        alternate = origins(bad_frame, bad_edges)
        correct_checks, faulty_checks = ordinary_checks(correct, commands[-1]), ordinary_checks(faulty, commands[-1])
        correct_monitor = declared_monitors(correct["completed_trace"]["events"], len(commands))
        faulty_monitor = declared_monitors(faulty["completed_trace"]["events"], len(commands))
        checks = dict(
            correct_numeric_and_pin_checks=all(correct_checks.values()),
            faulty_numeric_and_pin_checks=all(faulty_checks.values()),
            same_reply_and_sampled_enables=(correct["response"] == faulty["response"]
                                          and correct["response_enabled"] == faulty["response_enabled"]),
            corrected_contract_accepts=correct_origins == expected,
            faulty_contract_rejects=faulty_origins != expected,
            specified_mutation_origin_matches=faulty_origins == alternate,
            intentional_alternate_contract_accepts=faulty_origins == alternate,
            intentional_alternate_contract_rejects_corrected=correct_origins != alternate,
            ordinary_narrow_monitor_accepts_corrected=correct_monitor[monitor],
            ordinary_narrow_monitor_rejects_faulty=not faulty_monitor[monitor],
            instruction_count_equal=len(correct_program.words) == len(faulty_program.words),
        )
        if not all(checks.values()):
            raise AssertionError((kind, checks, correct["response_origins"], faulty["response_origins"]))
        cases.append(dict(name=kind, checks=checks, instruction_count=len(correct_program.words),
                          expected_response_origins=[o._asdict() for o in expected],
                          intentional_alternate_origins=[o._asdict() for o in alternate],
                          ordinary_checks=dict(corrected=correct_checks, faulty=faulty_checks),
                          narrow_monitors=dict(corrected=correct_monitor, faulty=faulty_monitor),
                          corrected=correct, faulty=faulty))

    # Extra control, separate from the three deliberately value-silent examples.
    asymmetric_correct, _ = run(program("missing_reverse").words, [0x96])
    asymmetric_faulty, _ = run(program("missing_reverse", faulty=True).words, [0x96])
    assert asymmetric_correct["response"] == 0x96 and asymmetric_faulty["response"] == 0x69
    all_trace_fits = all(record[variant][query]["fits_label_payload"]
                         for record in cases for variant in ("corrected", "faulty")
                         for query in ("completed_trace",))
    all_first_trace_fits = all(record[variant]["first_response_query"]["trace"]["fits_label_payload"]
                               for record in cases for variant in ("corrected", "faulty"))
    decision = ("Do not integrate origin-tag hardware: the compact trace answers the same queries "
                "within the live-label payload budget on every fixed example. Retain the software "
                "checker and demonstrations; neither originality nor a hardware advantage is established.")
    if not all_trace_fits or not all_first_trace_fits:
        decision = ("A fixed example exceeds the live-label payload budget; investigate a fully costed "
                    "implementation before making a hardware-value or originality claim.")
    files = ["experiments/serial_origin_gate.py", "experiments/serial_origin_model.py",
             "tools/program_timing.py", "tools/spi_timing_contract.py", "tools/protocol_program.py",
             "docs/archive/plans/serial-origin-experiment-plan.md"]
    report = dict(
        schema=1, date="2026-09-23", scope="Executable-word digital model, not RTL or hardware validation",
        source_sha256={name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in files},
        semantic_controls=semantic, cases=cases,
        asymmetric_control=dict(command=0x96, corrected_response=asymmetric_correct["response"],
                                faulty_response=asymmetric_faulty["response"],
                                observation="Ordinary value checking catches missing reversal with this payload"),
        comparison=dict(live_label_count=LIVE_LABELS, bits_per_label=LABEL_BITS,
                        live_label_payload_bits=LABEL_PAYLOAD_BITS,
                        label_encoding="kind2 (pin/constant0/constant1/reserved), frame8, edge8, pin2, polarity1",
                        all_first_query_traces_fit=all_first_trace_fits,
                        all_completed_traces_fit=all_trace_fits,
                        exclusions=["common frame/edge counters and prior synchronized pin state",
                                    "capture-valid/overflow status", "readout and control circuitry",
                                    "trace length, framing, bit packing and event-append logic"],
                        no_area_claim=True),
        checks_passed=True, hardware_storage_hypothesis_supported=not (all_trace_fits and all_first_trace_fits),
        decision=decision,
        limits=["Direct data origins only; no branch/control dependence or analog sampling identity",
                "Configured CS pin3 and rising SCK pin2; fixed stable receive waveform",
                "8-bit frame/edge counters invalidate on exhaustion; resets start separate sessions",
                "Host writes/resume unsupported, detectable state changes rejected",
                "Independent replay shares the event producer and numeric interpreter; not independent RTL evidence",
                "Known-contract monitors are software checks here, with no synthesized area comparison",
                "A long undrained capture could favor bounded live labels, but this experiment does not establish it"])
    target = ROOT / "results/serial_origin_gate.json"
    target.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(dict(checks_passed=True, semantic_control_count=semantic["check_count"],
                          silent_faults=len(cases), tag_payload_bits=LABEL_PAYLOAD_BITS,
                          trace_payload_bits={record["name"]: {
                              variant: {"first_query": record[variant]["first_response_query"]["trace"]["payload_bits"],
                                        "completed": record[variant]["completed_trace"]["payload_bits"]}
                              for variant in ("corrected", "faulty")} for record in cases},
                          decision=decision, result=str(target)), indent=2))


if __name__ == "__main__":
    main()
