#!/usr/bin/env python3
"""Pre-armed read-clear integration on the unchanged programmable core.

See docs/archive/peripherals/tmp117-read-clear-contract.md. The ordinary pin target is separately
resolved against the same controller, never against the core's output. Only
sampled core pins determine controller progress. No conversion timer or trigger
write is implemented by this program.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from experiments.tmp117_isa_attempt import acknowledge
from experiments.tmp117_pin_target import Target
from tools.program_timing import ProgramMachine
from tools.protocol_program import (
    Assembler, count, direction, in_bit, load, out, reverse_byte,
    set_pin, shift, skip_ne, trap, wait, wait_pin,
)


ROOT = Path(__file__).resolve().parents[1]
TEMPERATURE = 0x0C04


def read_clear_program():
    """63 words; ALERT is retained ready state, not an added scratch pin.

    Both low bytes are04, so pointer state is no longer needed after the high
    byte. IN SCL1 then maps RX48/c8 to91; after the low byte it maps91 to23.
    One comparison therefore rejects an ACK requesting a third byte. NACK at
    either byte is an ordinary short/full completion and resumes service.
    """
    SDA, SCL, ALERT = 0, 1, 2
    p = Assembler()
    p.emit(out(0), direction(4))
    p.label("start")
    p.emit(wait_pin(SDA, 1), wait_pin(SCL, 1), wait_pin(SDA, 0))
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
    p.emit(wait_pin(SCL, 0), set_pin(SDA, 1, enable=True), wait_pin(SCL, 1))
    p.emit(load(reverse_byte(0x04)))
    p.branch("jpin", "select_register", ALERT, 1)
    p.emit(load(reverse_byte(0x24)))
    p.label("select_register")
    p.label("consume_ready")
    p.emit(set_pin(ALERT, 0, enable=True))
    p.emit(skip_ne(0x48), load(reverse_byte(TEMPERATURE >> 8)))
    p.label("send")
    p.emit(count(8))
    p.label("send_bit")
    p.emit(wait_pin(SCL, 0), shift(SDA, enable=True, invert=True), wait_pin(SCL, 1))
    p.branch("loop", "send_bit")
    p.emit(wait_pin(SCL, 0), set_pin(SDA, 0, enable=True), wait_pin(SCL, 1))
    p.branch("jpin", "start", SDA, 1)
    p.emit(in_bit(SCL), skip_ne(0x91))
    p.branch("jmp", "low_byte")
    p.branch("jmp", "reject")
    p.label("low_byte")
    p.emit(load(reverse_byte(0x04)))
    p.branch("jmp", "send")
    return p.finish()


class Bus:
    """One controller, independently resolved core and ordinary target buses."""

    def __init__(self, words, phase=0):
        self.core = ProgramMachine(words, initial_inputs=15)
        self.reference = Target(TEMPERATURE, TEMPERATURE, conversion_ticks=1)
        self.reference.sensor.process(0, ("write_config", 0x0C04, TEMPERATURE))
        self.reference.sensor.process(1)
        self.tick = -1
        self.raw = 15
        self.reference_oe = 0
        self.samples = []
        self.mismatches = []
        self.alerts = []
        self.reference_alerts = []
        self.read_ack_rises = []
        self.violations = []
        self.stalls = []
        self.advance(32 + phase)
        assert self.core.direction == 4, "ready fixture was not armed"

    def levels(self):
        return self.raw & ~(self.core.direction & ~self.core.output)

    def advance(self, clocks):
        for _ in range(clocks):
            self.tick += 1
            before = self.core.direction
            self.core.step(self.levels())
            if (before ^ self.core.direction) & 4:
                self.alerts.append(dict(tick=self.tick,
                                       level=0 if self.core.direction & 4 else 1))
            if self.core.direction & ~5 or self.core.direction & self.core.output:
                self.violations.append(dict(tick=self.tick, reason="pin ownership"))
            if ((before ^ self.core.direction) & 1) and self.raw & 2:
                self.violations.append(dict(tick=self.tick, reason="SDA changed during SCL high"))
            if self.tick >= 2:
                old_reference = self.reference_oe
                self.reference_oe = self.reference.step(self.tick, self.raw & ~self.reference_oe)
                if (old_reference ^ self.reference_oe) & 4:
                    self.reference_alerts.append(dict(tick=self.tick,
                                                     level=0 if self.reference_oe & 4 else 1))

    def drive(self, sda, scl):
        self.raw = 12 | sda | scl << 1

    def sample(self, kind):
        actual = self.levels() & 1
        expected = (self.raw & ~self.reference_oe) & 1
        row = dict(tick=self.tick, kind=kind, actual=actual, expected=expected)
        self.samples.append(row)
        if actual != expected:
            self.mismatches.append(row)
        return actual

    def start(self):
        self.drive(1, 0)
        self.advance(100)
        self.drive(1, 1)
        self.advance(100)
        self.drive(0, 1)
        self.advance(100)
        self.drive(0, 0)

    def stop(self):
        self.drive(0, 0)
        self.advance(100)
        self.drive(0, 1)
        self.advance(100)
        self.drive(1, 1)
        self.advance(100)

    def bit(self, value, kind=None, stall=0, read_commit=False):
        self.drive(value, 0)
        if stall:
            self.stalls.append(dict(tick=self.tick + 1, clocks=stall))
            self.advance(stall)
        self.advance(100)
        if read_commit:
            self.read_ack_rises.append(self.tick + 1)
        self.drive(value, 1)
        self.advance(50)
        result = self.sample(kind) if kind else None
        self.advance(50)
        self.drive(value, 0)
        return result

    def write(self, value, read_commit=False, stall=0):
        for bit in range(7, -1, -1):
            self.bit((value >> bit) & 1, stall=stall if bit == 4 else 0)
        return self.bit(1, "target ACK", read_commit=read_commit)

    def read_byte(self, ack):
        value = 0
        for _ in range(8):
            value = value << 1 | self.bit(1, "read data")
        self.bit(0 if ack else 1, "controller ACK")
        return value

    def read(self, pointer, stop_between=False, short=False, stall=0):
        self.start()
        self.write(0x90)
        self.write(pointer, stall=stall)
        if stop_between:
            self.stop()
        self.start()
        self.write(0x91, read_commit=True)
        value = self.read_byte(ack=not short)
        if not short:
            value = value << 8 | self.read_byte(ack=False)
        self.stop()
        return value

    def result(self):
        cleared = [row["tick"] for row in self.alerts if row["level"] == 1]
        reference_cleared = [row["tick"] for row in self.reference_alerts if row["level"] == 1]
        alert_ok = (len(cleared) == len(reference_cleared) == 1 and
                    reference_cleared[0] <= cleared[0] <= self.read_ack_rises[0] + 8)
        passed = (not self.mismatches and not self.violations and alert_ok and
                  self.core.running and not self.core.fault and self.core.direction == 0)
        return dict(passed=passed, fault=self.core.fault, running=self.core.running,
                    released=self.core.direction == 0, samples=len(self.samples),
                    mismatches=self.mismatches[:8], violations=self.violations[:8],
                    alerts=self.alerts, reference_alerts=self.reference_alerts,
                    first_read_ack_rise=self.read_ack_rises[0],
                    alert_latency_clocks=cleared[0] - self.read_ack_rises[0] if cleared else None,
                    alert_timing_ok=alert_ok, stalls=self.stalls,
                    clocks=self.tick + 1)


def evaluate(program):
    rows = []
    for phase in (0, 1):
        for stop_between in (False, True):
            for first_pointer, short in ((1, False), (0, False), (1, True)):
                bus = Bus(program.words, phase)
                observed = [bus.read(first_pointer, stop_between, short)]
                observed += [bus.read(1, stop_between), bus.read(0, stop_between),
                             bus.read(1, stop_between)]
                rows.append(dict(id=f"repeat-{phase}-{int(stop_between)}-{first_pointer}-{int(short)}",
                                 observed=observed, result=bus.result()))
    for phase in (0, 1):
        bus = Bus(program.words, phase)
        observed = [bus.read(1, stall=311000), bus.read(1), bus.read(0)]
        rows.append(dict(id=f"long-low-{phase}", observed=observed, result=bus.result()))
    controllers = []
    for faulty in (False, True):
        for stop_between in (False, True):
            bus = Bus(program.words)
            reads = []
            complete = False
            for _ in range(3):
                sample = bus.read(1, stop_between)
                reads.append(sample)
                if faulty:
                    sample = bus.read(1, stop_between)
                    reads.append(sample)
                if sample & 0x2000:
                    temperature = bus.read(0, stop_between)
                    reads.append(temperature)
                    complete = temperature == TEMPERATURE
                    break
            controllers.append(dict(faulty=faulty, stop_between=stop_between,
                                    outcome="complete" if complete else "timeout",
                                    reads=reads, result=bus.result(),
                                    expected_outcome=complete == (not faulty)))
    return rows, controllers


def source_hashes():
    paths = ("experiments/tmp117_read_clear.py", "experiments/tmp117_isa_attempt.py",
             "experiments/tmp117_pin_target.py", "experiments/tmp117_conventional.py",
             "tools/protocol_program.py", "tools/program_timing.py", "tools/spi_timing_contract.py",
             "docs/archive/peripherals/tmp117-read-clear-contract.md")
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in paths}


def main():
    program = read_clear_program()
    rows, controllers = evaluate(program)
    mutated = list(program.words)
    mutated[program.labels["consume_ready"]] = wait(0)
    bus = Bus(mutated)
    mutation_reads = [bus.read(1), bus.read(1)]
    mutation_result = bus.result()
    mutation_detected = (not mutation_result["passed"] and
                         bool(mutation_result["mismatches"]) and
                         mutation_reads == [0x2404, 0x2404])
    passed = (all(row["result"]["passed"] for row in rows) and
              all(row["result"]["passed"] and row["expected_outcome"] for row in controllers)
              and mutation_detected)
    report = dict(schema_version=1, passed=passed,
                  scope="Pre-armed read-clear sensor subset on unchanged ISA",
                  program=dict(words=len(program.words), labels=program.labels,
                               hex_words=[f"{word:04x}" for word in program.words]),
                  cases=rows, controllers=controllers,
                  disabled_read_clear_control=dict(detected=mutation_detected,
                                                   reads=mutation_reads, result=mutation_result),
                  sources_sha256=source_hashes(),
                  limitations=["No trigger write, conversion timer or new event after initial ready",
                               "Fixed temperature0x0c04 shares low byte with configuration; arbitrary values not demonstrated",
                               "Every read selects its pointer again; no retained-pointer direct read after completed read",
                               "ALERT release is bounded to8clocks after physical read-address ACK, not cycle-identical to ordinary pin target",
                               "No fourth-pin state, host assistance, added opcode, core change, or originality claim"])
    path = ROOT / "results/tmp117_read_clear.json"
    path.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(dict(passed=passed, words=len(program.words), cases=len(rows),
                          controllers=len(controllers), report=str(path))))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
