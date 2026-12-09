#!/usr/bin/env python3
"""Pin-driven controller and conventional TMP117-subset comparison.

No controller decisions use internal target state. Register expectations come
from a separate reference at controller-derived synchronized ACK timestamps.
This tests cycle-level Python models, not core RTL or physical hardware.
"""

import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.tmp117_pin_target import Target
from experiments.tmp117_reference import Sensor as Reference


HALF = 100
DURATION = 310000
PAIRS = ((0x0C80, 0x0C81), (0, 0xF380), (0xF380, 0x3200), (0x3200, 0))


def require(condition, message):
    if not condition:
        raise AssertionError(message)


class Bus:
    def __init__(self, old=0x0C80, new=0x0C81):
        self.target = Target(old, new, DURATION)
        self.reference = Reference(old, DURATION, "completion_first")
        self.new = new
        self.tick = -1
        self.controller_low = 0
        self.oe = 0
        self.alerts = []
        self.expected_reads = []
        self.expected_writes = []
        self.ack_samples = []
        self.data_samples = 0
        self.high_phase_sda_changes = []
        self.pointer = 0
        self.advance(32)

    def levels(self):
        return 15 & ~self.controller_low & ~self.oe

    def drive(self, sda, scl):
        self.controller_low = (0 if sda else 1) | (0 if scl else 2)

    def advance(self, count):
        require(type(count) is int and count >= 0, "bad clock advance")
        for _ in range(count):
            self.tick += 1
            raw = self.levels()
            previous = self.oe
            self.oe = self.target.step(self.tick, raw)
            require(self.oe & ~5 == 0 and self.target.output == 0, "target drove a forbidden pin/value")
            if (self.oe ^ previous) & 1 and raw & 2:
                self.high_phase_sda_changes.append(self.tick)
            if (self.oe ^ previous) & 4:
                self.alerts.append(dict(tick=self.tick, level=0 if self.oe & 4 else 1))

    def until(self, tick):
        require(tick >= self.tick, ("requested event in past", tick, self.tick))
        self.advance(tick - self.tick)

    def start(self):
        # These setup phases apply to START and repeated START alike.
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

    def write_byte(self, value, expected_ack=True, commit=None):
        for bit in range(7, -1, -1):
            level = (value >> bit) & 1
            self.drive(level, 0)
            self.advance(HALF)
            self.drive(level, 1)
            self.advance(HALF)
        self.drive(1, 0)
        self.advance(HALF)
        physical_ack_rise = self.tick + 1
        expected = None
        if commit is not None:
            synced = physical_ack_rise + 2
            expected = self.reference.process(synced, commit)
            if commit[0] == "read":
                self.expected_reads.append(dict(tick=synced, register=commit[1], value=expected))
            else:
                self.expected_writes.append(dict(tick=synced, config=commit[1]))
        self.drive(1, 1)
        self.advance(HALF // 2)
        acknowledged = not bool(self.levels() & 1)
        self.ack_samples.append(dict(tick=self.tick, byte=value, acknowledged=acknowledged))
        require(acknowledged == expected_ack, ("wrong ACK", value, self.tick, acknowledged, expected_ack))
        self.advance(HALF - HALF // 2)
        self.drive(1, 0)
        return expected

    def read_byte(self, ack):
        value = 0
        for _ in range(8):
            self.drive(1, 0)
            self.advance(HALF)
            self.drive(1, 1)
            self.advance(HALF // 2)
            value = (value << 1) | (self.levels() & 1)
            self.data_samples += 1
            self.advance(HALF - HALF // 2)
        self.drive(0 if ack else 1, 0)
        self.advance(HALF)
        self.drive(0 if ack else 1, 1)
        self.advance(HALF)
        self.drive(1, 0)
        return value

    def select_pointer(self, pointer, stop=False):
        self.start()
        self.write_byte(0x90)
        self.write_byte(pointer)
        self.pointer = pointer
        if stop:
            self.stop()

    def read_current(self, first_byte_only=False):
        self.start()
        expected = self.write_byte(0x91, commit=("read", self.pointer))
        high = self.read_byte(ack=not first_byte_only)
        if first_byte_only:
            actual = high
            require(high == expected >> 8, "wrong first response byte")
        else:
            low = self.read_byte(ack=False)
            actual = high << 8 | low
            require(actual == expected, ("wrong response word", actual, expected, self.pointer))
        self.stop()
        return actual

    def read_word(self, pointer, stop=False):
        self.select_pointer(pointer, stop=stop)
        return self.read_current()

    def write_config(self, config=0x0C04):
        self.start()
        self.write_byte(0x90)
        self.write_byte(1)
        self.pointer = 1
        self.write_byte(config >> 8)
        self.write_byte(config & 255, commit=("write_config", config, self.new))
        commit = self.expected_writes[-1]["tick"]
        self.stop()
        return commit

    def check(self, allow_errors=False):
        self.reference.process(self.tick)
        require(self.target.sensor.snapshot() == self.reference.snapshot(), "final sensor/oracle states differ")
        actual_reads = [{key: e[key] for key in ("tick", "register", "value")} for e in self.target.read_events]
        actual_writes = [{key: e[key] for key in ("tick", "config")} for e in self.target.write_events]
        require(actual_reads == self.expected_reads, ("read commit mismatch", actual_reads, self.expected_reads))
        require(actual_writes == self.expected_writes, "write commit mismatch")
        # Collapse same-tick changes: completion/read may set+clear ready before
        # any external pin observation. Such a zero-duration pulse is not required.
        at_tick = {}
        for event in self.reference.events:
            if "alert_level" in event:
                at_tick[event["tick"]] = event["alert_level"]
        expected_alerts, previous = [], 1
        for tick, level in sorted(at_tick.items()):
            if level != previous:
                expected_alerts.append(dict(tick=tick, level=level))
                previous = level
        require(self.alerts == expected_alerts, ("ALERT trace differs", self.alerts, expected_alerts))
        require(not self.high_phase_sda_changes, ("target SDA changed during SCL high", self.high_phase_sda_changes))
        require(not self.oe & 1 and self.target.state == "idle", "STOP failed to release target")
        require(allow_errors or not self.target.errors, ("unexpected target error", self.target.errors))
        return dict(ticks=self.tick + 1, observed_alerts=self.alerts,
                    acknowledged_bytes=sum(e["acknowledged"] for e in self.ack_samples),
                    nack_bytes=sum(not e["acknowledged"] for e in self.ack_samples),
                    data_bits_sampled=self.data_samples, read_events=actual_reads,
                    write_events=actual_writes, expected_error_count=len(self.target.errors),
                    final_state=self.reference.snapshot(), passed=True)


def controller_run(old, new, stopped_pointer, stalled, faulty):
    bus = Bus(old, new)
    committed = bus.write_config()
    deadline = committed + DURATION
    require(bus.read_word(1, stop=stopped_pointer) == 0x0C04, "pre-conversion status wrong")
    require(bus.read_word(0, stop=stopped_pointer) == old, "pre-conversion temperature wrong")
    if stalled:
        bus.until(deadline - 6000)
        bus.select_pointer(1, stop=False)
        require(not bus.levels() & 2 and bus.tick < deadline, "stall setup missed deadline")
        bus.until(deadline - 1)
        require(bool(bus.levels() & 4), "ALERT early")
        bus.until(deadline)
        require(not bus.levels() & 4 and not bus.levels() & 2, "ALERT did not assert during SCL low")
        bus.until(deadline + 1000)
        first = bus.read_current()
    else:
        bus.until(deadline + 1000)
        first = bus.read_word(1, stop=stopped_pointer)
    require(first == 0x2404, "first post-completion status must contain ready")
    discarded, examined = [], []
    if faulty:
        discarded.append(first)
        status = bus.read_word(1, stop=stopped_pointer)
    else:
        status = first
    examined.append(status)
    value = None
    for _ in range(4):
        if status & 0x2000:
            value = bus.read_word(0, stop=stopped_pointer)
            break
        # Bounded four-decision polling failure, after the logging read cleared ready.
        if len(examined) == 4:
            break
        discarded.append(bus.read_word(1, stop=stopped_pointer))
        status = bus.read_word(1, stop=stopped_pointer)
        examined.append(status)
    require(value is None if faulty else value == new, "unexpected controller outcome")
    return dict(old=old, new=new, stopped_pointer=stopped_pointer, stalled=stalled,
                faulty=faulty, outcome="timeout" if value is None else "completed",
                value=value, discarded_status=discarded, examined_status=examined,
                conversion_write_tick=committed, deadline_tick=deadline, evidence=bus.check())


def boundary_run(old, new, register, offset):
    bus = Bus(old, new)
    deadline = bus.write_config() + DURATION
    bus.select_pointer(register, stop=True)
    # read_current: START setup300 + eight address bits1600 + ACKlow100
    # + next physical edge1 + old-sync latency2 =2003 from entry tick.
    bus.until(deadline + offset - 2003)
    actual = bus.read_current()
    snapshot = bus.expected_reads[-1]["tick"]
    require(snapshot == deadline + offset, "boundary alignment failed")
    expected = ((old if offset < 0 else new) if register == 0
                else (0x0C04 if offset < 0 else 0x2404))
    require(actual == expected, "word did not preserve read-address snapshot")
    require(bool(bus.read_word(1) & 0x2000) == (offset < 0), "post-boundary ready state wrong")
    require(bus.read_word(0) == new, "post-boundary temperature wrong")
    return dict(old=old, new=new, register=register, offset=offset,
                deadline_tick=deadline, snapshot_tick=snapshot, returned_word=actual,
                evidence=bus.check())


def negative_controls():
    rows = []
    for name in ("wrong_address", "unsupported_pointer", "unsupported_config",
                 "temperature_write", "partial_config_stop", "early_nack", "extra_write"):
        bus = Bus()
        if name == "early_nack":
            deadline = bus.write_config() + DURATION
            bus.until(deadline + 10)
            bus.read_current(first_byte_only=True)
            require(bus.read_word(1) == 0x0404, "early NACK unexpectedly restored ready")
        else:
            bus.start()
            bus.write_byte(0x92 if name == "wrong_address" else 0x90,
                           expected_ack=name != "wrong_address")
            if name == "unsupported_pointer":
                bus.write_byte(2, expected_ack=False)
            elif name == "unsupported_config":
                bus.write_byte(1)
                bus.write_byte(0)
                bus.write_byte(0, expected_ack=False)
            elif name == "temperature_write":
                bus.write_byte(0)
                bus.write_byte(0x12, expected_ack=False)
            elif name == "partial_config_stop":
                bus.write_byte(1)
                bus.write_byte(0x0C)
            elif name == "extra_write":
                bus.write_byte(1)
                bus.write_byte(4)
                bus.write_byte(4, commit=("write_config", 0x0404, bus.new))
                bus.write_byte(0, expected_ack=False)
            bus.stop()
            require(bus.read_word(0) == 0x0C80, "invalid/partial command changed result or broke recovery")
        rows.append(dict(name=name, evidence=bus.check(allow_errors=True)))
    return rows


def main():
    controllers = []
    for old, new in PAIRS:
        for stopped in (False, True):
            for stalled in (False, True):
                for faulty in (False, True):
                    controllers.append(controller_run(old, new, stopped, stalled, faulty))
        print(f"Completed controller pin cases for {old:04x}->{new:04x}", flush=True)
    boundaries = []
    for old, new in PAIRS:
        for register in (0, 1):
            for offset in (-2, -1, 0, 1, 2):
                boundaries.append(boundary_run(old, new, register, offset))
        print(f"Completed boundary pin cases for {old:04x}->{new:04x}", flush=True)
    negatives = negative_controls()
    # Audit follow-up: the +/-2 grid completes during address ACK. This separate
    # control puts completion at the first returned byte's ACK, so the low byte
    # must still come from the old snapshot rather than the newly stored word.
    midword = [boundary_run(0x0000, 0xF380, 0, -1800)]
    paths = ("experiments/tmp117_pin_gate.py", "experiments/tmp117_pin_target.py",
             "experiments/tmp117_reference.py", "experiments/tmp117_conventional.py",
             "docs/archive/peripherals/tmp117-pin-contract.md")
    report = dict(schema=1, date="2026-09-23", passed=True,
                  scope="Conventional cycle-level pin target and independent controller; not current-core or RTL execution",
                  source_sha256={p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in paths},
                  contract=dict(core_hz=20000000, nominal_bus_hz=100000, high_clocks=HALF,
                                low_clocks=HALF, conversion_ticks=DURATION,
                                read_snapshot="old-sync rising edge of read-address ACK, completion first",
                                write_commit="old-sync rising edge of final configuration-data ACK"),
                  summary=dict(controller_cases=len(controllers),
                               corrected_completions=sum(not r["faulty"] and r["outcome"] == "completed" for r in controllers),
                               faulty_timeouts=sum(r["faulty"] and r["outcome"] == "timeout" for r in controllers),
                               boundary_cases=len(boundaries), negative_controls=len(negatives),
                               midword_snapshot_controls=len(midword),
                               simulated_core_ticks=sum(r["evidence"]["ticks"] for r in controllers + boundaries + negatives + midword)),
                  controller_cases=controllers, boundary_cases=boundaries, negative_controls=negatives,
                  midword_snapshot_controls=midword,
                  limitations=["Conventional Python FSM, not synthesized hardware or the programmable core",
                               "Ideal resolved open-drain levels and fixed synchronization; no analog/metastability proof",
                               "Initial configured shutdown and supplied temperature values; restricted registers/modes",
                               "Read snapshot/clear and abort behavior are declared emulator policies",
                               "Configuration ACK validity is latched at eighth bit, before final ACK commit",
                               "No novelty, full-TMP117 conformance or area advantage follows from passing this gate"])
    target = ROOT / "results/tmp117_pin_gate.json"
    target.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(dict(passed=True, **report["summary"], result=str(target)), indent=2))


if __name__ == "__main__":
    main()
