"""A bounded, independently checked timing-search scaffold, not a novel optimizer.

Run: python3 experiments/timed_io_search.py
Test: python3 -m unittest discover -s experiments -p test_timed_io_search.py

The workload is one four-bit, LSB-first serial-output frame.  A conditional
blocking PULL keeps CS high until data is ready, then waits one extra cycle.
Each bit has two low-clock and two high-clock cycles.  CS finally rises for two
cycles, X is restored, and this abstract block exits.  Initial X=Y=3, OSR holds
a nibble, and the PULL threshold is four.  Pins are (CS,SCK,MOSI); all three OEs
are constant one.  Host writes happen before an instruction step, with a
four-word FIFO and rejected writes on overflow.  This chosen same-clock ordering
is an abstraction, not a model of the RP2040 bus or its clock-domain crossings.

Modeled instructions: blocking PULL, blocking PULL IFEMPTY, OUT PINS 1, NOP,
MOV X,Y, and JMP X-- to absolute instruction 1.  OSR/X are 32 bits, the output
shift count saturates at 32, and side-set applies even during a PULL stall.
Delays begin after successful execution.  AUTOPULL IS DISABLED.  In particular,
the PULL counterexample below must NOT be applied to the official autopull SPI
example: with autopull enabled even unconditional PULL is a no-op on full OSR.
Source: https://datasheets.raspberrypi.com/rp2040/rp2040-datasheet.pdf
sections 3.4.2, 3.4.7, 3.5.1, 3.5.4.2.

Search space is explicitly restricted, not all PIO programs.  Every instruction
uses side-set in {0,1,2} (CS/SCK = 00,01,10) and delay in {0,1}.  Length zero is
empty; length one permits any modeled opcode.  At lengths 2..4, the first opcode
is PULL IFEMPTY/PULL/NOP, the last MOV X,Y/NOP, and each middle opcode is
OUT/NOP/JMP X--/MOV X,Y.  Branches target instruction 1.  A PC past the array
means abstract block exit, not hardware wrap.  No program-size encoding cost,
setup instructions, input sampling, IRQ, autopull, clock divider, or silicon
timing is modeled.  No global optimality or unbounded correctness is claimed.

The finite verification domain is 28 cycles; every initial nibble (0..15),
shift count in {0,1,4,32}, and every host-write schedule over the first six
cycles drawn from {no write,0,15}.  Later cycles have no host writes.  Thus
46,656 cases include partial/full/empty OSR, arrival delays, starvation, and
FIFO overflow, but NOT arbitrary host schedules or arbitrary 32-bit payloads.
All cycle pin/OE levels, accepted/rejected writes, FIFO contents/consumption,
sticky TX-stall flag, block completion, and final live register state must
match a direct waveform oracle.  That oracle has no program counter, decoder,
or instruction interpreter.  A separate literal waveform test anchors it.
Every shorter template candidate is concretely refuted; there is no SAT/SMT
solver and no UNSAT certificate.  The routine loop compaction is groundwork,
not evidence of an original competition contribution.
"""

import itertools
import json
import time
from dataclasses import asdict, dataclass
from typing import NamedTuple


MASK32 = (1 << 32) - 1
HORIZON = 28


@dataclass(frozen=True)
class Case:
    word: int = 10
    count: int = 0
    writes: tuple = (None,) * 6


class Instruction(NamedTuple):
    op: str
    side: int
    delay: int


class Observation(NamedTuple):
    pins: int
    oe: int
    accepted_write: object
    consumed_word: object
    fifo: tuple
    tx_stalled: bool
    exited: bool


class Execution(NamedTuple):
    cycles: tuple
    # X, residual OSR, output shift count. FIFO/pins/OE are in the last cycle.
    final_registers: tuple


def execute(program, case, horizon=HORIZON, defer_stalled_side=False):
    """Instruction transition model; optional mutation exists only for a test."""
    pc, delay, x, osr, count, pins = 0, 0, 3, case.word, case.count, 3
    fifo, cycles, tx_stalled = [], [], False
    for tick in range(horizon):
        write = case.writes[tick] if tick < len(case.writes) else None
        accepted = None if write is None else len(fifo) < 4
        if accepted:
            fifo.append(write)
        consumed = None
        if delay:
            delay -= 1
        elif pc < len(program):
            ins = program[pc]
            need_pull = ins.op == "pull" or (ins.op == "pull_ifempty" and count >= 4)
            stalled = need_pull and not fifo
            if not (defer_stalled_side and stalled):
                pins = (ins.side << 1) | (pins & 1)
            if stalled:
                tx_stalled = True
            else:
                next_pc = pc + 1
                if need_pull:
                    consumed = fifo.pop(0)
                    osr, count = consumed, 0
                elif ins.op == "out":
                    pins = (pins & 6) | (osr & 1)
                    osr >>= 1
                    count = min(32, count + 1)
                elif ins.op == "jmp_x":
                    if x != 0:
                        next_pc = 1
                    x = (x - 1) & MASK32
                elif ins.op == "mov_x_y":
                    x = 3
                elif ins.op not in ("nop", "pull_ifempty"):
                    raise ValueError("unknown opcode: " + ins.op)
                pc, delay = next_pc, ins.delay
        cycles.append(Observation(pins, 7, accepted, consumed, tuple(fifo),
                                  tx_stalled, pc >= len(program) and delay == 0))
    return Execution(tuple(cycles), (x, osr, count))


def contract(case, horizon=HORIZON):
    """Independent direct timing formulas, without instruction simulation."""
    needs_word = case.count >= 4
    first_write = next((i for i, word in enumerate(case.writes) if word is not None), None)
    ready = first_write if needs_word else 0
    payload = case.word if not needs_word or ready is None else case.writes[ready]
    fifo, cycles, consumed_bits, count = [], [], 0, case.count
    for tick in range(horizon):
        write = case.writes[tick] if tick < len(case.writes) else None
        accepted = None if write is None else len(fifo) < 4
        if accepted:
            fifo.append(write)
        consumed = None
        if needs_word and tick == ready:
            consumed = fifo[0]
            fifo = fifo[1:]
            count = 0
        age = -1 if ready is None else tick - ready
        if age < 2:
            pins = 5  # Prefix drives CS high and SCK low, retaining initial MOSI=1.
        elif age < 18:
            bit = (age - 2) // 4
            clock = ((age - 2) % 4) // 2
            pins = (clock << 1) | ((payload >> bit) & 1)
            if (age - 2) % 4 == 0:
                consumed_bits += 1
                count = min(32, count + 1)
        else:
            pins = 4 | ((payload >> 3) & 1)
        stalled = needs_word and (ready is None or ready > 0)
        cycles.append(Observation(pins, 7, accepted, consumed, tuple(fifo),
                                  stalled, ready is not None and age >= 19))
    return Execution(tuple(cycles), (3, payload >> consumed_bits, count))


def unrolled_program():
    return (Instruction("pull_ifempty", 2, 1),) + tuple(
        ins for _ in range(4)
        for ins in (Instruction("out", 0, 1), Instruction("nop", 1, 1))
    ) + (Instruction("mov_x_y", 2, 1),)


def domain():
    for writes in itertools.product((None, 0, 15), repeat=6):
        for count in (0, 1, 4, 32):
            for word in range(16):
                yield Case(word, count, writes)


def variants(ops):
    return tuple(Instruction(op, side, delay) for op in ops
                 for side in (0, 1, 2) for delay in (0, 1))


def candidates(length):
    if length == 0:
        yield ()
    elif length == 1:
        for ins in variants(("pull_ifempty", "pull", "nop", "out", "jmp_x", "mov_x_y")):
            yield (ins,)
    else:
        for head in variants(("pull_ifempty", "pull", "nop")):
            for body in itertools.product(variants(("out", "nop", "jmp_x", "mov_x_y")),
                                          repeat=length - 2):
                for tail in variants(("mov_x_y", "nop")):
                    yield (head,) + body + (tail,)


def first_difference(expected, actual):
    for tick, pair in enumerate(zip(expected.cycles, actual.cycles)):
        if pair[0] != pair[1]:
            return {"tick": tick, "expected": pair[0]._asdict(), "actual": pair[1]._asdict()}
    if expected.final_registers != actual.final_registers:
        return {"tick": "final", "expected_registers": expected.final_registers,
                "actual_registers": actual.final_registers}
    return None


def search():
    # Refutation cases are members of the full domain. Failure on even one is
    # sufficient to exclude a candidate; passing requires the complete domain.
    seeds = [Case(), Case(0, 4), Case(10, 1, (15, None, None, None, None, None)),
             Case(0, 32, (None, None, 15, 0, 15, 0))]
    examples = [(case, contract(case)) for case in seeds]
    exclusions = {}
    tried = {}
    for length in range(5):
        tried[length] = 0
        for program in candidates(length):
            tried[length] += 1
            for witness, expected in examples:
                if execute(program, witness) != expected:
                    key = str(length) + ":" + str(seeds.index(witness))
                    exclusions[key] = exclusions.get(key, 0) + 1
                    break
            else:
                checked = 0
                for case in domain():
                    checked += 1
                    expected = contract(case)
                    if execute(program, case) != expected:
                        seeds.append(case)
                        examples.append((case, expected))
                        exclusions[str(length) + ":" + str(len(seeds) - 1)] = 1
                        break
                else:
                    return {"program": [ins._asdict() for ins in program],
                            "minimum_in_template": length, "checked_cases": checked,
                            "candidates_tried_by_length": tried,
                            "refutation_counts_by_length_and_witness": exclusions,
                            "witnesses": [asdict(case) for case in seeds]}
    raise RuntimeError("no candidate passed the declared finite domain")


def main():
    started = time.perf_counter()
    result = search()
    # A genuine separate no-autopull counterexample, not the official SPI claim.
    case = Case(10, 0, (15, None, None, None, None, None))
    reference = unrolled_program()
    changed = (Instruction("pull", 2, 1),) + reference[1:]
    result.update({"scope": "finite template search; autopull disabled; routine loop compaction",
                   "reference_words": len(reference), "horizon_cycles": HORIZON,
                   "conditional_pull_counterexample": {
                       "case": asdict(case),
                       "difference": first_difference(execute(reference, case), execute(changed, case))},
                   "seconds": time.perf_counter() - started})
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
