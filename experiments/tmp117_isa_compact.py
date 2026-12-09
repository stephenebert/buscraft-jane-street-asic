#!/usr/bin/env python3
"""Checked dual-register reads in 64 existing-ISA words, with repeat service.

No timer, conversion, writable configuration, read-clear or extra pin state is
implemented. Each read is preceded by a pointer write; direct reads after a
completed read are outside this contract because RX also holds byte phase.
Run: python3 -m experiments.tmp117_isa_compact
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from experiments.tmp117_isa_attempt import SDA, SCL, Waveform, acknowledge, read_waveform, run
from tools.protocol_program import (
    Assembler, count, halt, in_bit, load, out, reverse_byte, set_pin,
    shift, skip_ne, trap, wait_pin,
)


ROOT = Path(__file__).resolve().parents[1]


def compact_read_program(temperature=0x0c81, configuration=0x2404, repeat=True):
    """Generate 64 words repeating or 62 words halting after the final NACK.

    Pointer validation checks its upper seven bits directly at SDA, leaving
    RX intact; the final pointer bit is shifted in. Seven address bits retain
    that bit in RX[7]. RX=48/c8 therefore selects the first response byte.
    After its ACK, right-IN of SDA0 changes RX to24/64. The one shared send
    loop then recognizes the final byte; the first and second ACK polarities
    remain checked. No instruction reads COUNT or adds an imaginary return.
    """
    if not all(type(value) is int and 0 <= value <= 65535
               for value in (temperature, configuration)):
        raise ValueError("temperature and configuration must be 16-bit words")
    p = Assembler()
    p.emit(out(0))  # Public START already clears all output enables.
    p.label("start")
    p.emit(wait_pin(SDA, 1), wait_pin(SCL, 1), wait_pin(SDA, 0))
    if repeat:
        # A STOP setup can make SDA fall with SCL low after final NACK.
        # Qualify the edge before entering the address receiver.
        p.branch("jpin", "address", SCL, 1)
        p.branch("jmp", "start")
    p.label("address")
    p.emit(count(7))
    p.label("address_bit")
    p.emit(wait_pin(SCL, 0), wait_pin(SCL, 1), in_bit(SDA))
    p.branch("loop", "address_bit")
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
    p.emit(count(7))
    p.label("pointer_zero_bit")
    p.emit(wait_pin(SCL, 0), wait_pin(SCL, 1))
    p.branch("jpin", "reject", SDA, 1)
    p.branch("loop", "pointer_zero_bit")
    p.emit(wait_pin(SCL, 0), wait_pin(SCL, 1), in_bit(SDA))
    acknowledge(p)
    p.branch("jmp", "start")
    p.label("read_address")
    # The send loop's first WAIT0 also observes the read-address ACK fall.
    p.emit(wait_pin(SCL, 0), set_pin(SDA, 1, enable=True), wait_pin(SCL, 1))
    p.emit(load(reverse_byte(configuration >> 8)), skip_ne(0x48),
           load(reverse_byte(temperature >> 8)))
    p.label("send")
    p.emit(count(8))
    p.label("send_bit")
    p.emit(wait_pin(SCL, 0), shift(SDA, enable=True, invert=True), wait_pin(SCL, 1))
    p.branch("loop", "send_bit")
    p.emit(wait_pin(SCL, 0), set_pin(SDA, 0, enable=True), wait_pin(SCL, 1))
    # These branches identify both byte phase and the low-byte literal.
    p.emit(skip_ne(0x48))
    p.branch("jmp", "temperature_low")
    p.emit(skip_ne(0xc8))
    p.branch("jmp", "configuration_low")
    p.branch("jpin", "reject", SDA, 0)
    if repeat:
        p.branch("jmp", "start")
    else:
        p.emit(halt())
    p.label("temperature_low")
    p.emit(load(reverse_byte(temperature & 255)))
    p.branch("jmp", "first_ack")
    p.label("configuration_low")
    p.emit(load(reverse_byte(configuration & 255)))
    p.label("first_ack")
    p.branch("jpin", "reject", SDA, 1)
    p.emit(in_bit(SDA, right=True))  # ACK0 maps48/c8 to24/64, preserving pointer.
    p.branch("jmp", "send")
    return p.finish()


def multi_read_waveform(pointers=(0, 1, 0), temperature=0x0c81, configuration=0x2404,
                        phase_units=0, half=100, stop_between_pointer_and_read=False):
    w = Waveform(phase_units, half)
    for index, pointer in enumerate(pointers):
        w.start()
        w.write(0x90, f"{index}:write_address")
        w.write(pointer, f"{index}:pointer")
        if stop_between_pointer_and_read:
            w.finish()
            w.start()
        else:
            w.start(repeated=True)
        w.write(0x91, f"{index}:read_address")
        word = temperature if pointer == 0 else configuration
        w.read(f"{index}:high", True, word >> 8)
        w.read(f"{index}:low", False, word & 255)
        final = w.finish()
    return final


def run_repeating(words, waveform):
    result = run(words, waveform)
    result["passed"] = (not result["sample_failures"] and not result["fault"] and
                        result["running"] and result["released"] and result["safe_open_drain"])
    return result


def source_hashes():
    paths = ("experiments/tmp117_isa_compact.py", "experiments/tmp117_isa_attempt.py",
             "tools/protocol_program.py", "tools/program_timing.py", "tools/spi_timing_contract.py")
    return {path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest() for path in paths}


def evaluate():
    positives = []
    for temperature, configuration in ((0x0c81, 0x2404), (0xf380, 0x0404), (0, 0x0c04)):
        program = compact_read_program(temperature, configuration)
        for pointer in (0, 1):
            for phase in (0, 1):
                for half in (26, 100):
                    word = temperature if pointer == 0 else configuration
                    result = run_repeating(program.words, read_waveform(pointer, word, phase, half))
                    positives.append(dict(temperature=temperature, configuration=configuration,
                                          pointer=pointer, phase_units=phase,
                                          scl_half_clocks=half, result=result))
    program = compact_read_program()
    for separated in (False, True):
        for phase in (0, 1):
            waveform = multi_read_waveform(phase_units=phase, stop_between_pointer_and_read=separated)
            positives.append(dict(kind="three consecutive reads: pointer0,1,0",
                                  stop_between_pointer_and_read=separated, phase_units=phase,
                                  result=run_repeating(program.words, waveform)))
    for pointer in (0, 1):
        word = 0x0c81 if pointer == 0 else 0x2404
        positives.append(dict(kind="311000-clock SCL-low stall", pointer=pointer,
                              result=run_repeating(program.words,
                                                   read_waveform(pointer, word, stretch=311000))))
    # All invalid pointers are exercised, including the old pointer2 alias.
    pointer_failures = []
    for pointer in range(2, 256):
        result = run_repeating(program.words, read_waveform(pointer, 0x0c81))
        if not (result["fault"] and result["released"] and result["safe_open_drain"]):
            pointer_failures.append(dict(pointer=pointer, result=result))
    address_failures = []
    for address in range(128):
        if address == 0x48:
            continue
        result = run_repeating(program.words, read_waveform(0, 0x0c81, address=address << 1))
        if not (result["fault"] and result["released"] and result["safe_open_drain"]):
            address_failures.append(dict(address=address, result=result))
    wrong_ack = {}
    for name, waveform in (
        ("nack_first_byte", read_waveform(0, 0x0c81, first_ack=False)),
        ("ack_second_byte", read_waveform(1, 0x2404, final_ack=True)),
    ):
        wrong_ack[name] = run_repeating(program.words, waveform)
    bounded = compact_read_program(repeat=False)
    bounded_result = run(bounded.words, read_waveform(1, 0x2404))
    def record(p):
        return dict(words=len(p.words), capacity_words=64, labels=p.labels,
                    hex_words=[f"{word:04x}" for word in p.words])
    return dict(
        schema_version=1,
        passed=all(row["result"]["passed"] for row in positives) and not pointer_failures and
               not address_failures and bounded_result["passed"] and
               all(row["fault"] and row["released"] for row in wrong_ack.values()),
        kind="checked, repeating, fixed dual-register reader on unchanged ISA",
        program=record(program), bounded_program=record(bounded),
        positive_cases=dict(cases=len(positives), results=positives),
        invalid_pointer_sweep=dict(cases=254, failures=pointer_failures),
        wrong_write_address_sweep=dict(cases=127, failures=address_failures),
        wrong_ack_controls=wrong_ack, bounded_control=bounded_result,
        contract=dict(core_hz=20000000, initial_state="Public START resets output enables; bus settled high.",
                      pins=dict(sda=0, scl=1, alert=2, spare=3), spare_pin_used=False,
                      host_actions_after_start=0, new_state=0, new_opcodes=0,
                      transaction="Pointer0/1 write then repeated START or STOP-separated read; 16 response bits, ACK then NACK. Repeat complete pointer-write/read transactions.",
                      scl_half_clocks=[26, 100], phases="integer and half-clock",
                      malformed_input="Wrong addresses/pointers or ACK polarity fault and release; host restart is needed after a fault.",
                      timing="26 clocks gives1.3us digital low/high; no analog compliance claim."),
        size_accounting=dict(prior_strict_construction=72, current_repeating=64, current_bounded=62,
                             savings=["Remove redundant DIR0 after public START:1 word",
                                      "Validate pointer upper7bits on-pin and retain finalbit:2 words",
                                      "Share read-address ACK fall with send-loop WAIT0:1 word",
                                      "Share transmit loop; reuse RX byte-phase dispatch to select low literal:2 words",
                                      "Replace5word STOP/HALT tail by JMPstart and2word qualified START scan:2 words"],
                             not_a_minimum_size_claim=True),
        limitations=["Fixed compile-time 16-bit values; no conversion timer, writable configuration, ready/read-clear or ALERT behavior",
                     "Each read requires a pointer write; selected pointer does not persist for direct reads after a completed read",
                     "Qualified START scanning resumes after NACK; no exhaustive malformed midbyte STOP or bus-error recovery",
                     "Stalls retain transaction state but do not schedule a conversion",
                     "ProgramMachine model evidence only; no new RTL validation, area, originality or selection claim"],
        conclusion="The previous72-word construction was not a capacity lower bound. A checked dual-pointer reader now fits64words with repeat service and uses no fourth-pin state. The complete sensor remains unimplemented.",
        sources_sha256=source_hashes(),
    )


def main():
    report = evaluate()
    target = ROOT / "results/tmp117_isa_compact.json"
    target.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(dict(passed=report["passed"], words=report["program"]["words"],
                          positive_cases=report["positive_cases"]["cases"],
                          invalid_pointers=report["invalid_pointer_sweep"]["cases"],
                          invalid_addresses=report["wrong_write_address_sweep"]["cases"],
                          result=str(target))))
    if not report["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
