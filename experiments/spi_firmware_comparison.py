"""Compare SPI firmware with one shared executable ISA and pin checker.

Run: python3 experiments/spi_firmware_comparison.py
No RTL or physical timing is modeled. Results default to the ignored build tree.
"""

import argparse
import hashlib
import json
from pathlib import Path

from spi_response_baseline import CS, MISO, MOSI, PROGRAM, SCLK, T, run, word


PROGRAMS = {
    "original": PROGRAM,
    # Loop for seven bits, then receive the final bit without a trailing LOOP.
    "peeled_branch": [
        word(8, 8 | CS), word(8, CS), word(4), word(6, 7),
        word(8, SCLK), word(8, 8 | SCLK), word(9, MOSI), word(7, 4),
        word(8, SCLK), word(8, 8 | SCLK), word(9, MOSI),
        word(10, 15), word(8, SCLK), word(1, 1), word(3, 17),
        word(8, SCLK), word(1, 3), word(8, 8 | CS), word(3, 0),
    ],
    # Every reply bit is the same. SHIFT exposes the captured LSB, then holds it.
    "loop_shift": PROGRAM[:8] + [
        word(8, SCLK), word(5, MISO), word(8, 8 | CS), word(3, 0),
    ],
    "peeled_shift": [
        word(8, 8 | CS), word(8, CS), word(4), word(6, 7),
        word(8, SCLK), word(8, 8 | SCLK), word(9, MOSI), word(7, 4),
        word(8, SCLK), word(8, 8 | SCLK), word(9, MOSI),
        word(8, SCLK), word(5, MISO), word(8, 8 | CS), word(3, 0),
    ],
}
assert all(len(program) <= 64 for program in PROGRAMS.values())
# Scope control: prepare the reply immediately, without waiting for a final fall.
EARLY_PROGRAM = PROGRAM[:8] + [word(5, MISO), word(8, 8 | CS), word(3, 0)]
assert len(EARLY_PROGRAM) == 11


def matrix(program, high, low, commands=range(256), categorize=False):
    failed, counts, setup, latency = 0, {}, float("inf"), 0
    requirements = {
        "wrong response bit": "response_value",
        "first response setup below one core period": "first_response_setup",
        "captured command bits differ": "command_capture",
        "decoded command differs": "command_capture",
        "missing/extra response or execution fault": "response_commit",
        "response before command falling edge": "after_command_fall",
    }
    failed_by_requirement = dict.fromkeys(requirements.values(), 0)
    for command in commands:
        for phase in range(0, T, 2):
            result = run((command ^ 1, command), high, low, phase, program=program)
            failed += not result["passed"]
            for _, reason, _, _ in result["failures"]:
                counts[reason] = counts.get(reason, 0) + 1
            for category in {requirements[reason] for _, reason, _, _ in result["failures"]}:
                failed_by_requirement[category] += 1
            setup = min(setup, result["minimum_first_response_setup_clocks"])
            latency = max(latency, result["response_commit_latency_clocks"] or 0)
    result = dict(high=high, low=low, pairs=len(commands) * 8,
                  failed_pairs=failed, failure_reasons=counts,
                  minimum_setup=setup, maximum_commit_latency=latency)
    if categorize:
        result["failed_pairs_by_requirement"] = failed_by_requirement
    return result


def early_reply_study():
    return dict(
        words=len(EARLY_PROGRAM), encoded_program=EARLY_PROGRAM,
        matrices=[matrix(EARLY_PROGRAM, high, low, categorize=True)
                  for high, low in ((10, 10), (5, 5), (5, 4))],
        near_boundary=run((1, 0), 5, 4, 2, trace=True, program=EARLY_PROGRAM),
        stalled_final_high=run((1, 0), 5, 4, 2, (7, "high", 37),
                               trace=True, program=EARLY_PROGRAM))


def study():
    here = Path(__file__).resolve().parent
    report = dict(
        source_hashes={name: hashlib.sha256((here / name).read_bytes()).hexdigest()
                       for name in ("spi_response_baseline.py", "spi_firmware_comparison.py")},
        core_hz=20000000, phase_units=T, phases=list(range(0, T, 2)),
        models={}, scope=("Shared Core ISA and synchronization. Correct response bits and "
                          "one-period first-response setup are checked. Separately, the "
                          "chosen response window forbids commit before the raw command "
                          "falling edge; this additional contract is not implied by the "
                          "value/setup checks. Exact output-edge alignment is not required."))
    for name, program in PROGRAMS.items():
        boundary = [matrix(program, high, low, (0x00, 0x55, 0xaa, 0xfe))
                    for high in range(2, 9) for low in range(2, 9)]
        stalls = [run((0xaa, 0xab), 5, 5, phase, (bit, level, 37), program=program)
                  for bit in (0, 3, 7, 8, 15) for level in ("high", "low")
                  for phase in range(0, T, 2)]
        report["models"][name] = dict(
            words=len(program), encoded_program=program,
            matrices=[matrix(program, high, low)
                      for high, low in ((10, 10), (5, 5), (5, 4))],
            boundary=boundary,
            minimum_passing_low_by_high={str(high): min(
                [row["low"] for row in boundary
                 if row["high"] == high and not row["failed_pairs"]], default=None)
                for high in range(2, 9)},
            stalls=dict(pairs=len(stalls), failed_pairs=sum(not r["passed"] for r in stalls)),
            near_boundary=run((1, 0), 5, 4, 2, trace=True, program=program))
    report["early_reply"] = early_reply_study()
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path,
                        default=Path(__file__).resolve().parents[1] /
                        "build/spi-firmware-comparison.json")
    args = parser.parse_args()
    report = study()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    for name, result in report["models"].items():
        print(name, json.dumps({key: result[key] for key in
                               ("words", "matrices", "minimum_passing_low_by_high", "stalls")}))
    print("early_reply", json.dumps({key: report["early_reply"][key]
                                     for key in ("words", "matrices")}))
    print(args.output)
