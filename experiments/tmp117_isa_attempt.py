#!/usr/bin/env python3
"""Concrete, deliberately partial TMP117 transaction programs for the old ISA.

These programs run without a host after START. They cover bounded I2C
transactions, not a complete stateful sensor. One read program checks a
compiled pointer; another supports both pointers with two compiled results.
The write program checks one fixed configuration word.
The independent pin-level sensor experiment supplies the full comparison.

Run from the repository root: python3 -m experiments.tmp117_isa_attempt
"""

from __future__ import annotations

from collections import Counter
import hashlib
import json
from pathlib import Path

from tools.program_timing import ProgramMachine
from tools.protocol_program import (
    Assembler, count, direction, halt, in_bit, load, out, reverse_byte,
    set_pin, shift, skip_ne, trap, wait_pin,
)


ROOT = Path(__file__).resolve().parents[1]
SDA, SCL, ALERT = 0, 1, 2
UNITS = 2


def receive(p, name, bits=8):
    p.emit(count(bits))
    p.label(name)
    p.emit(wait_pin(SCL, 0), wait_pin(SCL, 1), in_bit(SDA))
    p.branch("loop", name)


def check_byte(p, value, name):
    p.emit(skip_ne(value))
    p.branch("jmp", name)
    p.emit(trap())
    p.label(name)


def acknowledge(p, release=True):
    p.emit(wait_pin(SCL, 0), set_pin(SDA, 1, enable=True),
           wait_pin(SCL, 1), wait_pin(SCL, 0))
    if release:
        p.emit(set_pin(SDA, 0, enable=True))


def transmit(p, byte, name):
    p.emit(load(reverse_byte(byte)), count(8))
    p.label(name)
    p.emit(wait_pin(SCL, 0), shift(SDA, enable=True, invert=True), wait_pin(SCL, 1))
    p.branch("loop", name)


def stop(p):
    # The controller first pulls SDA low with SCL low, then raises SCL/SDA.
    p.emit(wait_pin(SCL, 0), wait_pin(SDA, 0), wait_pin(SCL, 1), wait_pin(SDA, 1), halt())


def pointer_read_program(pointer, word):
    """63 words: address, selected pointer, repeated START, 16-bit read, STOP.

    Reuses the address receiver for both directions.  No fictitious CALL
    instruction, host refill, duplicated fixed receive routine for R/W, or
    shadow state is needed.  Direct reads also return the compiled register.
    Malformed aborts and early STOP are outside this bounded framing contract.
    """
    if pointer not in (0, 1) or not 0 <= word <= 65535:
        raise ValueError("pointer must be 0/1 and word must be 16 bits")
    p = Assembler()
    p.emit(out(0), direction(0))
    p.label("start")
    p.emit(wait_pin(SDA, 1), wait_pin(SCL, 1), wait_pin(SDA, 0))
    receive(p, "address_bit")
    p.emit(skip_ne(0x90))
    p.branch("jmp", "write_address")
    p.emit(skip_ne(0x91))
    p.branch("jmp", "read_address")
    p.label("reject")
    p.emit(trap())
    p.label("write_address")
    acknowledge(p)
    receive(p, "pointer_bit")
    check_byte(p, pointer, "pointer_accepted")
    acknowledge(p)
    p.branch("jmp", "start")
    p.label("read_address")
    acknowledge(p, release=False)  # First SHIFT replaces the ACK drive.
    transmit(p, word >> 8, "high_bit")
    p.emit(wait_pin(SCL, 0), set_pin(SDA, 0, enable=True), wait_pin(SCL, 1))
    p.branch("jpin", "reject", SDA, 1)  # Controller must ACK byte one.
    transmit(p, word & 255, "low_bit")
    p.emit(wait_pin(SCL, 0), set_pin(SDA, 0, enable=True), wait_pin(SCL, 1))
    p.branch("jpin", "reject", SDA, 0)  # Controller must NACK byte two.
    stop(p)
    return p.finish()


def configuration_write_program():
    """62 words: check address 0x48, pointer1, data0x0c04, ACKs and STOP.

    This validates receipt of the trigger transaction.  It does not implement
    the sensor register write, conversion, result update, or subsequent reads.
    """
    p = Assembler()
    p.emit(out(0), direction(0), wait_pin(SDA, 1), wait_pin(SCL, 1), wait_pin(SDA, 0))
    for index, byte in enumerate((0x90, 1, 0x0c, 0x04)):
        receive(p, f"byte_{index}")
        check_byte(p, byte, f"accepted_{index}")
        acknowledge(p)
    stop(p)
    return p.finish()


def dual_pointer_read_program(temperature=0x0c81, configuration=0x2404, strict=False):
    """63 words for both pointers by retaining pointer bit in RX[7].

    Receive only seven address bits. The old RX low bit becomes RX[7],
    preserving the pointer through the repeated-START address. R/W is tested
    directly with JPIN and does not overwrite RX. Address values 0x48/0xc8
    therefore differ only in the retained pointer. No fourth-pin state is used.

    The bounded program requires pointer0/1 and halts after final NACK,
    already released, while the controller generates STOP. It does not reject
    other pointer bytes: they alias by their low bit. The strict construction
    adds pointer rejection and explicit STOP observation and counts 72 words;
    it is recorded symbolically and is NOT executed on an enlarged fake core.
    """
    p = Assembler()
    p.emit(out(0), direction(0))
    p.label("start")
    p.emit(wait_pin(SDA, 1), wait_pin(SCL, 1), wait_pin(SDA, 0))
    receive(p, "address_bit", bits=7)
    p.emit(skip_ne(0x48))
    p.branch("jmp", "address_accepted")
    p.emit(skip_ne(0xc8))
    p.branch("jmp", "address_accepted")
    p.label("reject")
    p.emit(trap())
    p.label("address_accepted")
    p.emit(wait_pin(SCL, 0), wait_pin(SCL, 1))
    p.branch("jpin", "read_address", SDA, 1)
    acknowledge(p)
    receive(p, "pointer_bit")
    if strict:
        p.emit(skip_ne(0))
        p.branch("jmp", "pointer_accepted")
        p.emit(skip_ne(1))
        p.branch("jmp", "pointer_accepted")
        p.emit(trap())
        p.label("pointer_accepted")
    acknowledge(p)
    p.branch("jmp", "start")
    p.label("read_address")
    acknowledge(p, release=False)
    for name, shift_bits, controller_level in (("high", 8, 1), ("low", 0, 0)):
        p.emit(load(reverse_byte((configuration >> shift_bits) & 255)),
               skip_ne(0x48), load(reverse_byte((temperature >> shift_bits) & 255)), count(8))
        p.label(name + "_bit")
        p.emit(wait_pin(SCL, 0), shift(SDA, enable=True, invert=True), wait_pin(SCL, 1))
        p.branch("loop", name + "_bit")
        p.emit(wait_pin(SCL, 0), set_pin(SDA, 0, enable=True), wait_pin(SCL, 1))
        p.branch("jpin", "reject", SDA, controller_level)
    if strict:
        stop(p)
        return dict(words=len(p.words), capacity_words=64, labels=p.labels,
                    branch_fixups=[dict(index=i, opcode=op, target=label, pin=pin, level=level)
                                   for i, op, label, pin, level in p.fixups],
                    non_branch_hex_words={str(i): f"{word:04x}" for i, word in enumerate(p.words)
                                          if i not in {fix[0] for fix in p.fixups}},
                    executable_on_current_core=False,
                    failure="Assembler.finish rejects more than 64 words; no extended-PC execution is used.")
    p.emit(halt())
    return p.finish()


class Waveform:
    """Independent open-drain controller script, half-clock phase resolution."""
    def __init__(self, phase_units=0, half=100):
        self.raw = 15
        self.time = 32 * UNITS + phase_units
        self.half = half * UNITS
        self.changes = []
        self.samples = []
        self.stalls = []

    def levels(self, sda=None, scl=None):
        if sda is not None:
            self.raw = (self.raw & ~1) | sda
        if scl is not None:
            self.raw = (self.raw & ~2) | (scl << 1)
        self.changes.append((self.time, self.raw))

    def delay(self, units=None):
        self.time += self.half if units is None else units

    def start(self, repeated=False):
        if repeated:
            self.levels(sda=1, scl=0)
            self.delay()
            self.levels(scl=1)
            self.delay()
        self.levels(sda=0, scl=1)
        self.delay()
        self.levels(scl=0)

    def bit(self, value, sample=None, stretch=0):
        self.levels(sda=value, scl=0)
        if stretch:
            self.stalls.append(dict(start_units=self.time, duration_clocks=stretch))
            self.delay(stretch * UNITS)
        self.delay()
        self.levels(scl=1)
        if sample:
            self.samples.append(dict(time_units=self.time + self.half // 2, **sample))
        self.delay()
        self.levels(scl=0)

    def write(self, value, name, stretch_bit=None, stretch=0):
        for bit in range(8):
            self.bit((value >> (7-bit)) & 1,
                     stretch=stretch if bit == stretch_bit else 0)
        self.bit(1, dict(kind="target_ack", name=name, expected=0))

    def read(self, name, ack, expected):
        for bit in range(8):
            self.bit(1, dict(kind="read", name=name, bit=bit,
                             expected=(expected >> (7-bit)) & 1))
        self.bit(0 if ack else 1, dict(kind="controller_ack", name=name,
                                     expected=0 if ack else 1))

    def finish(self):
        self.levels(sda=0, scl=0)
        self.delay()
        self.levels(scl=1)
        self.delay()
        self.levels(sda=1)
        self.delay(100 * UNITS)
        return dict(changes=self.changes, samples=self.samples,
                    stalls=self.stalls, end_units=self.time)


def read_waveform(pointer, word, phase_units=0, half=100, stretch=0,
                  address=0x90, first_ack=True, final_ack=False):
    w = Waveform(phase_units, half)
    w.start()
    w.write(address, "write_address")
    w.write(pointer, "pointer", stretch_bit=3, stretch=stretch)
    w.start(repeated=True)
    w.write(0x91, "read_address")
    w.read("high", first_ack, word >> 8)
    w.read("low", final_ack, word & 255)
    return w.finish()


def write_waveform(phase_units=0, half=100, stretch=0, last_byte=4):
    w = Waveform(phase_units, half)
    w.start()
    for index, byte in enumerate((0x90, 1, 0x0c, last_byte)):
        w.write(byte, f"byte_{index}", stretch_bit=3,
                stretch=stretch if index == 2 else 0)
    return w.finish()


def run(words, waveform):
    core = ProgramMachine(words, initial_inputs=15)
    changes = iter(waveform["changes"])
    pending = next(changes, None)
    samples = iter(waveform["samples"])
    sample = next(samples, None)
    raw, observed, unsafe, clocks = 15, [], False, 0
    visited, retirements = set(), Counter()
    # Sample only after a core edge for coincident events. All scored samples
    # occur in the middle of a stable high phase, well away from output edges.
    event_times = sorted(set(range(0, waveform["end_units"] + 1, UNITS)) |
                         {s["time_units"] for s in waveform["samples"]} |
                         {time for time, _ in waveform["changes"]})
    for tick in event_times:
        while pending is not None and pending[0] <= tick:
            raw = pending[1]
            pending = next(changes, None)
        if tick % UNITS == 0:
            eligible = core.running and not core.paused and not core.wait and core.watchdog != 1
            if eligible and 0 <= core.pc < len(core.code):
                visited.add(core.pc)
                retirements[core.code[core.pc][0]] += 1
            core.step(raw & ~(core.direction & ~core.output))
            clocks += 1
        unsafe |= bool(core.direction & core.output) or bool(core.direction & ~1)
        resolved = raw & ~(core.direction & ~core.output)
        while sample is not None and sample["time_units"] <= tick:
            observed.append({**sample, "observed": resolved & 1})
            sample = next(samples, None)
    failures = [s for s in observed if s["observed"] != s["expected"]]
    read_bits = [s["observed"] for s in observed if s["kind"] == "read"]
    read_word = 0
    for bit in read_bits:
        read_word = (read_word << 1) | bit
    return dict(passed=not failures and not core.fault and not core.running and
                       core.direction == 0 and not unsafe,
                fault=core.fault, running=core.running, pc=core.pc,
                released=core.direction == 0, safe_open_drain=not unsafe,
                sample_count=len(observed), sample_failures=failures,
                read_word=read_word if read_bits else None,
                read_bits=len(read_bits), final_rx=core.rx,
                visited_words=len(visited), examined_core_clocks=clocks,
                stalls=waveform["stalls"])


def source_hashes():
    paths = ("experiments/tmp117_isa_attempt.py", "tools/program_timing.py",
             "tools/spi_timing_contract.py", "tools/protocol_program.py")
    return {path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest() for path in paths}


def evaluate():
    rows = []
    for pointer, word in ((0, 0x0c81), (0, 0xf380), (0, 0x3200),
                          (1, 0x2404), (1, 0x0404), (1, 0x0c04)):
        program = pointer_read_program(pointer, word)
        for phase in (0, 1):
            for half in (25, 100):
                for stretch in (0, 311_000):
                    result = run(program.words, read_waveform(pointer, word, phase, half, stretch))
                    rows.append(dict(pointer=pointer, word=word, phase_units=phase,
                                     scl_half_clocks=half, stretch_clocks=stretch,
                                     words=len(program.words), result=result))
    write_program = configuration_write_program()
    writes = []
    for phase in (0, 1):
        for half in (25, 100):
            for stretch in (0, 311_000):
                writes.append(dict(phase_units=phase, scl_half_clocks=half,
                                   stretch_clocks=stretch,
                                   result=run(write_program.words, write_waveform(phase, half, stretch))))
    read_program = pointer_read_program(0, 0x0c81)
    negatives = {}
    for name, waveform in (
        ("wrong_write_address", read_waveform(0, 0x0c81, address=0x92)),
        ("wrong_pointer", read_waveform(1, 0x0c81)),
        ("nack_first_read_byte", read_waveform(0, 0x0c81, first_ack=False)),
        ("ack_final_read_byte", read_waveform(0, 0x0c81, final_ack=True)),
    ):
        negatives[name] = run(read_program.words, waveform)
    negatives["wrong_configuration_low_byte"] = run(write_program.words, write_waveform(last_byte=5))
    dual_rows = []
    for temperature, configuration in ((0x0c81, 0x2404), (0xf380, 0x0404), (0x3200, 0x0c04)):
        program = dual_pointer_read_program(temperature, configuration)
        for pointer in (0, 1):
            for phase in (0, 1):
                for half in (25, 100):
                    word = temperature if pointer == 0 else configuration
                    dual_rows.append(dict(temperature=temperature, configuration=configuration,
                                          pointer=pointer, phase_units=phase, scl_half_clocks=half,
                                          result=run(program.words, read_waveform(pointer, word, phase, half))))
    # Deliberately expose the bounded optimization's unsupported-pointer alias.
    dual_alias = run(dual_pointer_read_program().words, read_waveform(2, 0x0c81))
    def program_record(program):
        return dict(words=len(program.words), labels=program.labels,
                    hex_words=[f"{word:04x}" for word in program.words])
    return dict(
        schema_version=1,
        passed=all(row["result"]["passed"] for row in rows + writes + dual_rows) and
               all(row["fault"] and row["released"] for row in negatives.values()) and dual_alias["passed"],
        kind="bounded current-ISA pin-level transaction attempt; incomplete stateful sensor",
        read_program=program_record(read_program),
        configuration_write_program=program_record(write_program),
        dual_pointer_read_program=program_record(dual_pointer_read_program()),
        dual_pointer_read_cases=dict(cases=len(dual_rows), results=dual_rows,
                                    unsupported_pointer2_alias=dual_alias,
                                    limitation="Pointer must be 0/1; other pointers alias by low bit. Target halts after final NACK and releases before controller STOP."),
        strict_dual_pointer_construction=dual_pointer_read_program(strict=True),
        framing_read_cases=dict(cases=len(rows), results=rows),
        framing_write_cases=dict(cases=len(writes), results=writes),
        negative_controls=negatives,
        execution_contract=dict(core_hz=20_000_000, pins=dict(sda=0, scl=1, alert=2),
                                initial_bus="idle, both synchronizer stages high",
                                host_actions_after_start=0, added_registers=0, new_opcodes=0,
                                half_clock_phase_units=UNITS, core_model="ProgramMachine",
                                timing_scope="100-clock symmetric phases model 100 kHz digital traffic. The 25-clock symmetric phases are a 400 kHz ISA stress case only: their 1.25 us low time is below TMP117's 1.3 us Fast-mode minimum, so they are not claimed TMP117-compliant. Neither case proves pad timing.",
                                observations="Resolved open-drain pins; controller samples in SCL-high midpoint.",
                                no_watchdog="Blocking waits may wait indefinitely; long stalls are deliberately allowed.",
                                transaction_contract="Bounded pointer write/repeated START/read16/controller ACK then NACK/STOP, or fixed configuration write/STOP; no malformed midbyte STOP recovery."),
        state_and_integration=dict(
            framing_state=["PC identifies address, pointer and transmit stage", "COUNT counts 7 or 8 bits",
                           "RX holds the latest received byte", "TX holds the shifting response byte",
                           "SDA output latch stays zero; output enable implements open drain"],
            optimizations=["Address receive loop shared across write and read addresses",
                           "First transmit SHIFT replaces read-address ACK without an extra release instruction",
                           "Dual-pointer variant retains pointer low bit in RX[7] while receiving seven address bits; R/W uses JPIN",
                           "Compile-time fixed pointer and result avoid invented runtime storage",
                           "All input and output byte loops are compact, 4-instruction bodies"],
            unresolved=["Both pointers with unsupported-pointer rejection and repeated transaction operation",
                        "One-shot config state, 16-bit old/new result, ready/read-clear and ALERT",
                        "310,000-clock conversion update during every possible SCL stall",
                        "Reusable transaction loop and recovery beyond the bounded scripts"],
            precise_conflict="The concrete 63-word reads and 62-word checked-write construction use nearly all 64 words before runtime sensor state or concurrent timing is added. A shared 7-bit address receiver retains the selected pointer in RX without added storage; with strict pointer rejection and explicit STOP observation that particular construction is 72 words, while its bounded 63-word variant runs. COUNT is used by byte loops, so the earlier 42-word balanced polling timer cannot simply share COUNT with them. Their failure to compose is not an ISA impossibility proof.",
            no_total_by_naive_sum=True,
            further_possible_optimizations="A different event-loop dispatch, PC-encoded device state, or declared fourth-pin state may compress this construction. They remain unimplemented and cannot be ruled out by these counts."),
        conclusion="Complete bounded I2C transactions are executable on the current ISA. A complete stateful TMP117 subset in one unchanged 64-word image has not been implemented; no new hardware is justified by this partial construction alone.",
        does_not_establish=["A full TMP117 or complete selected sensor subset", "Impossible implementation by every 64-word program",
                            "Real conversion timing in the ISA framing routines", "RTL, analog I2C compliance, physical fit, originality or selection"],
        sources_sha256=source_hashes(),
    )


def main():
    report = evaluate()
    target = ROOT / "results/tmp117_isa_attempt.json"
    target.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(dict(passed=report["passed"], read_words=report["read_program"]["words"],
                          write_words=report["configuration_write_program"]["words"],
                          read_cases=report["framing_read_cases"]["cases"],
                          dual_pointer_words=report["dual_pointer_read_program"]["words"],
                          dual_pointer_cases=report["dual_pointer_read_cases"]["cases"],
                          write_cases=report["framing_write_cases"]["cases"], result=str(target))))
    if not report["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
