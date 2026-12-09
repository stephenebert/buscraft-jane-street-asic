#!/usr/bin/env python3
"""Trace supplied UART words and check exact constant-baud sampling windows.

This is a small, deliberately restricted instruction-schedule decoder, not a
general emulator, synthesis tool, RTL proof, or physical compatibility test.
It assumes the normal valid-frame path when decoding conditional pin branches;
the resulting window inequalities check those assumptions separately.
"""
from __future__ import annotations

import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
SYNC_CLOCKS = 2


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def quantity(value: Fraction) -> dict:
    """Exact picoseconds are authoritative; the decimal is display only."""
    value = Fraction(value)
    return {"ps_numerator": value.numerator, "ps_denominator": value.denominator,
            "display_ns": format(float(value / 1000), ".9f")}


def trace_words(words: list, pin: int) -> dict:
    if (not isinstance(words, list) or not 1 <= len(words) <= 64
            or any(type(w) is not int or not 0 <= w <= 65535 for w in words)):
        raise ValueError("Each image must contain 1..64 literal unsigned 16-bit words")
    # Restrict the entry sequence so WAIT-low is already active before the
    # declared start. The first three instructions retire at program clocks
    # 0, 1, 2; the fourth waits until c+2T, where c=ceil_core(start).
    if (len(words) < 6 or words[0] != 0xB000 or words[1] >> 12 != 0xE
            or words[1] & 0xFFF == 0
            or words[2:4] != [0x8004 | pin, 0x8000 | pin]):
        raise ValueError("Unsupported entry: require DIR0, nonzero LIMIT, WAIT high, WAIT low")
    prefix = [
        {"pc": 0, "word": words[0], "operation": "DIR 0", "program_clock": 0},
        {"pc": 1, "word": words[1], "operation": "LIMIT", "program_clock": 1,
         "watchdog_clocks": (words[1] & 0xFFF) * 256},
        {"pc": 2, "word": words[2], "operation": "WAIT pin high", "program_clock": 2},
        {"pc": 3, "word": words[3], "operation": "WAIT pin low",
         "retirement_offset_from_c_clocks": SYNC_CLOCKS},
    ]
    pc, clock, counter = 4, SYNC_CLOCKS + 1, None
    events, samples, start_check, stop_check = [], [], None, None
    seen = set()
    while len(events) < 512:
        if not 0 <= pc < len(words):
            raise ValueError("Schedule fetches an invalid program address")
        state = (pc, counter)
        if state in seen:
            raise ValueError("Unsupported nonterminating instruction path")
        seen.add(state)
        word = words[pc]
        opcode, operand = word >> 12, word & 0xFFF
        row = {"pc": pc, "word": word, "word_hex": f"{word:04x}",
               "retirement_offset_from_c_clocks": clock}
        next_pc, duration = pc + 1, 1
        if opcode == 2:
            row.update(operation="WAIT", additional_stall_clocks=operand)
            duration += operand
        elif opcode == 6 and 1 <= operand <= 255:
            counter = operand
            row.update(operation="COUNT", counter_after=counter)
        elif opcode == 7 and operand < 64 and counter is not None and counter > 0:
            counter -= 1
            next_pc = operand if counter else pc + 1
            row.update(operation="LOOP", counter_after=counter, taken=bool(counter))
        elif opcode == 9 and operand == (4 | pin):
            if start_check is None or len(samples) >= 8 or stop_check is not None:
                raise ValueError("Data sample outside the supported eight-bit receive path")
            sample = {"kind": "data", "index": len(samples), "pc": pc,
                      "retirement_offset_from_c_clocks": clock,
                      "raw_sample_offset_from_c_clocks": clock - SYNC_CLOCKS}
            samples.append(sample)
            row.update(operation="INBIT right", data_bit_index=sample["index"],
                       raw_sample_offset_from_c_clocks=clock - SYNC_CLOCKS)
        elif opcode == 12 and operand >> 9 == 0:
            branch_pin, level, target = (operand >> 6) & 3, (operand >> 8) & 1, operand & 63
            if branch_pin != pin or pc + 1 >= len(words) or words[pc + 1] != 1:
                raise ValueError("Pin checks must use RX and fall through to the explicit trap")
            check = {"kind": "start" if level == 0 else "stop", "pc": pc,
                     "retirement_offset_from_c_clocks": clock,
                     "raw_sample_offset_from_c_clocks": clock - SYNC_CLOCKS,
                     "normal_path_assumed_pin_level": level, "failure_pc": pc + 1}
            if level == 0 and start_check is None and not samples:
                start_check = check
            elif level == 1 and start_check is not None and len(samples) == 8 and stop_check is None:
                stop_check = check
            else:
                raise ValueError("Unsupported conditional path; only start-low and stop-high checks are decoded")
            next_pc = target
            row.update(operation="JPIN", pin=pin, assumed_level=level,
                       branch_taken=True, raw_sample_offset_from_c_clocks=clock - SYNC_CLOCKS)
        elif opcode == 3 and operand < 64:
            # The declared mutant skips stop validation. Do not reinterpret
            # this unconditional jump as a successful stop check.
            if len(samples) != 8 or stop_check is not None or words[operand:operand + 2] != [0xD000, 0]:
                raise ValueError("Only the explicit post-data jump-to-PAUSE mutant is supported")
            next_pc = operand
            row.update(operation="JMP", conditional_stop_validation=False)
        elif word == 0xD000:
            if start_check is None or len(samples) != 8 or pc != len(words) - 2 or words[pc + 1] != 0:
                raise ValueError("Expected eight data bits followed by terminal PAUSE/HALT")
            row.update(operation="PAUSE", terminal_without_host_resume=True)
            events.append(row)
            return {"prefix": prefix, "retirements": events, "start": start_check,
                    "data": samples, "stop": stop_check,
                    "pause_offset_from_c_clocks": clock,
                    "watchdog_clocks": (words[1] & 0xFFF) * 256,
                    "protocol_directions": 0}
        else:
            raise ValueError(f"Unsupported reachable word {word:04x} at PC {pc}")
        row.update(next_pc=next_pc, next_retirement_after_clocks=duration)
        events.append(row)
        pc, clock = next_pc, clock + duration
    raise ValueError("Instruction-schedule budget exceeded")


def window(sample: dict, left: int, period: int, b_min: Fraction, b_max: Fraction) -> dict:
    m = sample["raw_sample_offset_from_c_clocks"]
    left_margin = m * period - left * b_max
    right_margin = (left + 1) * b_min - (m + 1) * period
    return {**sample, "symbol_interval_bit_indices": [left, left + 1],
            "raw_sample_interval_from_start_ps": {
                "lower_inclusive": quantity(m * period),
                "upper_exclusive": quantity((m + 1) * period)},
            "left_margin_ps": quantity(left_margin),
            "right_margin_infimum_ps": quantity(right_margin),
            "left_extremum": {"delta_ps": 0, "bit_period_ps": quantity(b_max), "attained": True},
            "right_extremum": {"delta_ps_approaches_from_below": period,
                               "bit_period_ps": quantity(b_min), "attained": False},
            "strict_window_fit": left_margin > 0 and right_margin > 0,
            "classification": ("strict_window_fit" if left_margin > 0 and right_margin > 0
                               else "window_violation_possible" if min(left_margin, right_margin) < 0
                               else "boundary_case_requires_review")}


def analyze(words: list, contract: dict) -> dict:
    period, pin = contract["core_period_ps"], contract["protocol_pin"]
    if type(period) is not int or period <= 0 or type(pin) is not int or not 0 <= pin < 4:
        raise ValueError("Invalid core period or protocol pin")
    rates = []
    for row in contract["rates"].values():
        pair = row["bit_period_ps"]
        if len(pair) != 2 or any(type(v) is not int or v <= 0 for v in pair):
            raise ValueError("Bit periods must be exact positive integer ratios")
        value = Fraction(*pair)
        if type(row["baud"]) is not int or Fraction(10**12, row["baud"]) != value:
            raise ValueError("Baud and exact bit period disagree")
        rates.append(value)
    if not rates or contract["frame"] != "noninverted 8N1 isolated":
        raise ValueError("This analysis supports only the declared isolated 8N1 frame")
    b_min, b_max = min(rates), max(rates)
    if b_min <= period:
        raise ValueError("Start pulse may escape capture; the entry assumptions need new analysis")
    trace = trace_words(words, pin)
    # The supported prefix executes before the first declared start. A full
    # period is included for the latest possible ceiling/capture phase.
    offsets = contract["launch_offsets_clocks"]
    if not offsets or any(type(v) is not int or v <= 4 for v in offsets):
        raise ValueError("Declared starts do not leave the entry sequence enough idle time")
    execution_bound = max(offsets) + 1 + trace["pause_offset_from_c_clocks"]
    if trace["watchdog_clocks"] <= execution_bound:
        raise ValueError("Watchdog could interrupt the derived path")
    checks = [window(trace["start"], 0, period, b_min, b_max)]
    checks += [window(s, s["index"] + 1, period, b_min, b_max) for s in trace["data"]]
    if trace["stop"] is not None:
        checks.append(window(trace["stop"], 9, period, b_min, b_max))
    complete = trace["stop"] is not None
    fits = complete and all(c["strict_window_fit"] for c in checks)
    classification = ("missing_stop_validation" if not complete else
                      "analytical_constant_baud_window_fit" if fits else "window_fit_not_established")
    return {"word_count": len(words), "words": words, "trace": trace, "windows": checks,
            "bit_period_interval_ps": {"minimum": quantity(b_min), "maximum": quantity(b_max)},
            "latest_pause_program_clock_upper_bound": execution_bound,
            "required_start_and_stop_validation_present": complete,
            "classification": classification,
            "all_declared_symbol_windows_strictly_fit": fits,
            "meaning": ("Supplied schedule fits every symbol window under the declared constant-rate assumptions."
                        if fits else "No compatibility claim: a required validation check is missing or some symbol window is not established.")}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="Fresh directory for report.json")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    contract_path = ROOT / "experiments/uart_ft232r_contract.json"
    programs_path = ROOT / "experiments/uart_ft232r_programs.json"
    source_paths = [Path(__file__).resolve(), contract_path, programs_path,
                    ROOT / "src/programmable_output.v", ROOT / "src/project.v",
                    ROOT / "docs/uart-ft232r-plan.md"]
    report = {"schema": "uart-ft232r-margins-v1", "status": "running", "images": {},
              "method": "Restricted word-decoded instruction schedule plus exact rational interval arithmetic",
              "assumptions": [
                  "c is the first core edge at or after the start transition d; delta=c-d ranges over [0,T).",
                  "The core clock is exactly the contract period. Transmitter baud is constant throughout each frame, with bit period anywhere between the declared endpoints.",
                  "The unchanged RTL has two nonblocking input synchronizer stages. An instruction retiring at c+nT consumes raw input captured at c+(n-2)T; no variable capture latency or metastability is modeled.",
                  "Idle is high long enough before the frame; the documented DIR/LIMIT/WAIT-high/WAIT-low prefix is already waiting when the start arrives. WAIT-low retires at c+2T.",
                  "Conditional start-low and stop-high branches are traced on the assumed normal path. Their measured-word-derived sample offsets are then checked against complete symbol windows, independently of data values.",
                  "The eight right-shift INBIT operations are LSB-first and no traced operation writes a protocol output or changes direction after DIR0. Program words are valid and immutable; no host intervention occurs before PAUSE.",
                  "WAIT n retires in one clock and stalls n additional clocks; COUNT, LOOP, INBIT, JPIN and JMP each take one clock. These are explicit current-RTL semantics, not a mechanically proved ISA equivalence.",
              ],
              "margin_convention": "Left margin is the minimum sample-minus-symbol-start at delta=0 and Bmax. Right margin is the infimum symbol-end-minus-sample as delta approaches T from below and B=Bmin. Exact rational ps fields are authoritative.",
              "limitations": [
                  "This checks supplied schedules only, not every possible firmware image, and performs no synthesis or RTL simulation.",
                  "A negative margin identifies a possible symbol-window violation, not a measured decoding failure; identical adjacent symbols can mask it. A late stop check may see subsequent idle high even in a valid isolated frame.",
                  "A missing conditional stop check never qualifies as compatibility, even if all data sampling windows fit.",
                  "Clock-bound inference excludes edge jitter, drift within a frame, analog pad delays, loading, SDF and silicon behavior. The simulator's nearest-picosecond capture-order audit is separate.",
                  "Neither an analytical window fit nor a matrix of passing tests establishes global originality or competition selection.",
              ]}
    try:
        report["source_hashes"] = {str(p.relative_to(ROOT)): digest(p) for p in source_paths}
        contract = json.loads(contract_path.read_text())
        programs = json.loads(programs_path.read_text())
        if not isinstance(programs, dict) or not programs:
            raise ValueError("Programs must be a nonempty image map")
        report["images"] = {name: analyze(words, contract) for name, words in programs.items()}
        after = {str(p.relative_to(ROOT)): digest(p) for p in source_paths}
        report["source_hashes_after_run"] = after
        if after != report["source_hashes"]:
            raise ValueError("An analytical input changed during execution")
        report["status"] = "complete"
    except Exception as error:
        report.update(status="error", error=f"{type(error).__name__}: {error}")
    finally:
        (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    for name, result in report["images"].items():
        print(name + ": " + result["classification"])
    print("Report:", output / "report.json")
    return 0 if report["status"] == "complete" else 2


if __name__ == "__main__":
    sys.exit(main())
