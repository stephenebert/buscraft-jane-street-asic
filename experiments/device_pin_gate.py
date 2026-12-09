#!/usr/bin/env python3
"""Independent pin workloads for matched programmable device dispatchers.

Rule, CPU, and sequential-scan engines receive separately resolved instances of the same
wire frontend.  Controllers choose operations from external clocks and sampled
pins, never device state.  Sensor expectations use the existing independent
absolute-deadline reference.  FIFO expectations use the list/event oracle below,
which neither imports nor interprets downloaded behavior bundles.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from experiments.device_behavior import Engine
from experiments.device_frontends import I2CTarget, SPITarget
from experiments.tmp117_reference import Sensor as SensorOracle


ROOT = Path(__file__).resolve().parents[1]
HALF = 100
PERIOD = 310000
KINDS = ("rules", "cpu", "scan")
PAIRS = ((0x0C80, 0x0C81), (0, 0xF380), (0xF380, 0x3200), (0x3200, 0))


def require(condition, detail):
    if not condition:
        raise AssertionError(detail)


class I2CBus:
    def __init__(self, old=0x0C80, new=0x0C81):
        self.targets = [I2CTarget(Engine(program="sensor", dispatcher=kind,
                                        old=old, new=new, period=PERIOD)) for kind in KINDS]
        self.outputs = [(0, 0) for _ in KINDS]
        self.oracle = SensorOracle(old, PERIOD, "completion_first")
        self.new = new
        self.tick = -1
        self.raw = 15
        self.pointer = 0
        self.alerts = [[] for _ in KINDS]
        self.expected_reads, self.expected_writes = [], []
        self.samples = 0
        self.advance(32)

    def levels(self, index):
        output, oe = self.outputs[index]
        return self.raw & ~(oe & ~output)

    def advance(self, clocks):
        require(type(clocks) is int and clocks >= 0, "invalid advance")
        for _ in range(clocks):
            self.tick += 1
            for index, target in enumerate(self.targets):
                previous = self.outputs[index][1]
                output, oe = target.step(self.tick, self.levels(index))
                require(output == 0 and not oe & ~5, "I2C frontend pin ownership")
                require(not ((oe ^ previous) & 1 and self.raw & 2), "I2C SDA changed during SCL high")
                if (oe ^ previous) & 4:
                    self.alerts[index].append(dict(tick=self.tick, level=0 if oe & 4 else 1))
                self.outputs[index] = output, oe

    def until(self, tick):
        require(tick >= self.tick, ("event in past", tick, self.tick))
        self.advance(tick - self.tick)

    def drive(self, sda, scl):
        self.raw = 12 | sda | (scl << 1)

    def start(self):
        for sda, scl in ((1, 0), (1, 1), (0, 1)):
            self.drive(sda, scl)
            self.advance(HALF)
        self.drive(0, 0)

    def stop(self):
        for sda, scl in ((0, 0), (0, 1), (1, 1)):
            self.drive(sda, scl)
            self.advance(HALF)

    def sample(self, expected, field):
        values = [self.levels(index) & 1 for index in range(len(KINDS))]
        require(values == [expected] * len(KINDS), (field, self.tick, values, expected))
        self.samples += 1
        return values[0]

    def write_byte(self, value, ack=True, operation=None):
        for bit in range(7, -1, -1):
            level = (value >> bit) & 1
            self.drive(level, 0)
            self.advance(HALF)
            self.drive(level, 1)
            self.advance(HALF)
        self.drive(1, 0)
        self.advance(HALF)
        expected = None
        if operation is not None:
            commit_tick = self.tick + 3  # next physical rise + old-sync latency2
            expected = self.oracle.process(commit_tick, operation)
            if operation[0] == "read":
                self.expected_reads.append(dict(tick=commit_tick, address=operation[1], response=expected))
            else:
                self.expected_writes.append(dict(tick=commit_tick, address=1, response=None))
        self.drive(1, 1)
        self.advance(HALF // 2)
        self.sample(0 if ack else 1, "ACK")
        self.advance(HALF // 2)
        self.drive(1, 0)
        return expected

    def read_byte(self, value, ack):
        actual = 0
        for bit in range(7, -1, -1):
            self.drive(1, 0)
            self.advance(HALF)
            self.drive(1, 1)
            self.advance(HALF // 2)
            actual = (actual << 1) | self.sample((value >> bit) & 1, "read data")
            self.advance(HALF // 2)
        self.drive(0 if ack else 1, 0)
        self.advance(HALF)
        self.drive(0 if ack else 1, 1)
        self.advance(HALF)
        self.drive(1, 0)
        return actual

    def select(self, pointer, stopped=False):
        self.start()
        self.write_byte(0x90)
        self.write_byte(pointer)
        self.pointer = pointer
        if stopped:
            self.stop()

    def read_current(self, short=False):
        self.start()
        expected = self.write_byte(0x91, operation=("read", self.pointer))
        high = self.read_byte(expected >> 8, not short)
        actual = high if short else (high << 8) | self.read_byte(expected & 255, False)
        self.stop()
        return actual

    def read(self, pointer, stopped=False, short=False):
        self.select(pointer, stopped)
        return self.read_current(short)

    def configure(self, value=0x0C04):
        self.start()
        self.write_byte(0x90)
        self.write_byte(1)
        self.pointer = 1
        self.write_byte(value >> 8)
        self.write_byte(value & 255, operation=("write_config", value, self.new))
        committed = self.expected_writes[-1]["tick"]
        self.stop()
        return committed

    def check(self, errors=False):
        self.oracle.process(self.tick)
        changes = {}
        for event in self.oracle.events:
            if "alert_level" in event:
                changes[event["tick"]] = event["alert_level"]
        expected_alerts, previous = [], 1
        for tick, level in sorted(changes.items()):
            if level != previous:
                expected_alerts.append(dict(tick=tick, level=level))
                previous = level
        for index, target in enumerate(self.targets):
            require(self.alerts[index] == expected_alerts,
                    ("ALERT oracle mismatch", KINDS[index], self.alerts[index], expected_alerts))
            commits = [event for event in target.events if event["event"] == "commit"]
            reads = [{key: event[key] for key in ("tick", "address", "response")}
                     for event in commits if event["reading"]]
            writes = [{key: event[key] for key in ("tick", "address", "response")}
                      for event in commits if not event["reading"]]
            require(reads == self.expected_reads and writes == self.expected_writes,
                    ("wire commit mismatch", KINDS[index], reads, writes))
            require(target.state == "idle" and not target.output_enable & 1, "STOP did not release SDA")
            require(errors or not target.errors, target.errors)
            require(not any(e.get("reason") == "dispatcher_deadline" for e in target.errors),
                    "dispatcher missed ACK decision edge")
        return dict(passed=True, clocks=self.tick + 1, samples=self.samples,
                    reads=self.expected_reads, writes=self.expected_writes,
                    alerts=expected_alerts,
                    dispatcher_prepare_max={kind: target.engine.max_prepare_cycles
                                            for kind, target in zip(KINDS, self.targets)},
                    expected_errors=[target.errors for target in self.targets])


def sensor_lifecycle(old, new, stalled, stopped):
    bus = I2CBus(old, new)
    deadline = bus.configure() + PERIOD
    require(bus.read(1, stopped) == 0x0C04, "busy status")
    require(bus.read(0, stopped) == old, "old temperature")
    if stalled:
        bus.until(deadline - 6000)
        bus.select(1)
        require(not bus.raw & 2, "stall is not SCL low")
        bus.until(deadline - 1)
        require(all(bus.levels(i) & 4 for i in range(len(KINDS))), "ALERT before deadline")
        bus.until(deadline)
        require(all(not bus.levels(i) & 4 for i in range(len(KINDS))), "ALERT missed stalled deadline")
        bus.until(deadline + 1000)
        first = bus.read_current()
    else:
        bus.until(deadline + 1000)
        first = bus.read(1, stopped)
    second = bus.read(1, stopped)
    temperature = bus.read(0, stopped)
    require(first == 0x2404 and second == 0x0404 and temperature == new, "read-clear lifecycle")
    return dict(name="lifecycle", old=old, new=new, stalled=stalled, stopped_pointer=stopped,
                first_status=first, discarded_first_then_second=second, temperature=temperature,
                evidence=bus.check())


def sensor_boundary(offset, register=1, old=0, new=0xF380):
    bus = I2CBus(old, new)
    deadline = bus.configure() + PERIOD
    bus.select(register, stopped=True)
    bus.until(deadline + offset - 2003)
    actual = bus.read_current()
    require(bus.expected_reads[-1]["tick"] == deadline + offset, "misaligned boundary")
    follow = bus.read(1)
    require(bool(follow & 0x2000) == (offset < 0), "wrong remaining ready after boundary read")
    return dict(name="boundary" if abs(offset) <= 2 else "midword_completion",
                offset=offset, register=register, result=actual, followup=follow, evidence=bus.check())


def sensor_negative(name):
    bus = I2CBus()
    if name == "early_nack":
        deadline = bus.configure() + PERIOD
        bus.until(deadline + 10)
        require(bus.read(1, short=True) == 0x24, "short read high byte")
        require(bus.read(1) == 0x0404, "short read restored consumed ready")
    else:
        if name == "busy_retrigger":
            bus.configure()
        bus.start()
        bus.write_byte(0x92 if name == "address" else 0x90, ack=name != "address")
        if name == "pointer":
            bus.write_byte(2, ack=False)
        elif name in ("configuration", "partial_write", "busy_retrigger"):
            bus.write_byte(1)
            bus.write_byte(0 if name == "configuration" else 0x0C)
            if name != "partial_write":
                bus.write_byte(4, ack=False)
        elif name == "readonly_write":
            bus.write_byte(0)
            bus.write_byte(0x12, ack=False)
        bus.stop()
        require(bus.read(0) == 0x0C80, "negative case changed old temperature or broke recovery")
    return dict(name=name, evidence=bus.check(errors=True))


class FIFOOracle:
    """Independent absolute production times and a Python list, depth8."""

    def __init__(self, period, seed):
        self.period, self.next_tick, self.next_word = period, period, seed
        self.tick = -1
        self.queue = []
        self.overflow = False
        self.events = []

    def advance(self, tick):
        require(tick >= self.tick, "FIFO oracle time moved backwards")
        while self.next_tick <= tick:
            dropped = len(self.queue) == 8
            word = self.next_word
            if dropped:
                self.overflow = True
            else:
                self.queue.append((self.next_tick, word))
            self.events.append(dict(tick=self.next_tick, event="produce", word=word, dropped=dropped))
            self.next_tick += self.period
            self.next_word = (word + 1) & 65535
        self.tick = tick

    def snapshot(self, tick, address):
        self.advance(tick)
        reservation = self.queue[0][0] if address == 0 and self.queue else None
        word = (self.queue[0][1] if self.queue else 0xFFFF) if address == 0 else (
            len(self.queue) | (int(self.overflow) << 8))
        self.events.append(dict(tick=tick, event="snapshot", address=address, word=word,
                                valid=reservation is not None))
        return word, reservation

    def finish(self, tick, address, reservation):
        self.advance(tick)
        popped = None
        if address == 0 and reservation is not None:
            require(self.queue and self.queue[0][0] == reservation, "reserved oracle head vanished")
            popped = self.queue.pop(0)[1]
        self.events.append(dict(tick=tick, event="finish", address=address, popped=popped))


class SPIBus:
    def __init__(self, period=10000, seed=0x1234):
        self.targets = [SPITarget(Engine(program="fifo", dispatcher=kind, period=period, seed=seed))
                        for kind in KINDS]
        self.outputs = [(0, 0) for _ in KINDS]
        self.oracle = FIFOOracle(period, seed)
        self.raw = 13
        self.tick = -1
        self.reads = []
        self.expected_commits = []
        self.samples = 0
        self.advance(32)

    def levels(self, index):
        output, oe = self.outputs[index]
        return (self.raw & ~oe) | (output & oe)

    def advance(self, clocks):
        require(type(clocks) is int and clocks >= 0, "bad SPI advance")
        for _ in range(clocks):
            self.tick += 1
            for index, target in enumerate(self.targets):
                before_output, before_oe = self.outputs[index]
                output, oe = target.step(self.tick, self.levels(index))
                require(not oe & ~8 and not output & ~8, "SPI target owns an input pin")
                require(not (self.raw & 4 and oe), "MISO enabled while physical CS inactive")
                require(not ((before_output ^ output) & before_oe & oe and self.raw & 2),
                        "MISO changed while SCK high")
                self.outputs[index] = output, oe

    def until(self, tick):
        require(tick >= self.tick, "SPI requested past event")
        self.advance(tick - self.tick)

    def drive(self, mosi=1, sck=0, cs=0):
        self.raw = 8 | mosi | (sck << 1) | (cs << 2)

    def transaction(self, command=0x80, bits=16, stall_bit=None, stall=0):
        require(0 <= bits <= 16, "bounded response length")
        self.drive()
        self.advance(HALF)
        for bit in range(7, -1, -1):
            value = (command >> bit) & 1
            self.drive(value, 0)
            self.advance(HALF)
            self.drive(value, 1)
            self.advance(HALF)
            self.drive(value, 0)
        valid = command in (0x80, 0x81)
        address = command & 1
        read_tick = self.tick + 3  # next physical falling edge plus2
        # With zero data clocks, CS rises on the same physical transition as
        # the command's final fall.  Synchronized deselection takes priority
        # over that falling-edge snapshot and cancels the prepared descriptor.
        snapshot_commits = valid and bits > 0
        if snapshot_commits:
            expected, reservation = self.oracle.snapshot(read_tick, address)
            self.expected_commits.append(dict(tick=read_tick, kind=0, address=address, response=expected))
        else:
            expected, reservation = (0xFFFF if bits else None), None
        actual = 0
        finish_tick = None
        for bit in range(bits):
            self.drive(1, 0)
            if bit == stall_bit:
                self.advance(stall)
            self.advance(HALF)
            if valid and bit == 15:
                finish_tick = self.tick + 3
                self.oracle.finish(finish_tick, address, reservation)
                self.expected_commits.append(dict(tick=finish_tick, kind=2, address=address))
            self.drive(1, 1)
            self.advance(HALF // 2)
            observed = [(self.levels(index) >> 3) & 1 for index in range(len(KINDS))]
            expected_bit = (expected >> (15 - bit)) & 1
            require(observed == [expected_bit] * len(KINDS),
                    ("SPI response", self.tick, command, bit, observed, expected_bit))
            require(all(bool(oe & 8) == valid for _, oe in self.outputs), "SPI response ownership")
            actual = (actual << 1) | observed[0]
            self.samples += 1
            self.advance(HALF // 2)
            self.drive(1, 0)
        self.drive(1, 0, 1)
        self.advance(HALF)
        self.reads.append(dict(command=command, bits=bits,
                               snapshot_tick=read_tick if snapshot_commits else None,
                               finish_tick=finish_tick, returned=actual, expected_word=expected,
                               stall_bit=stall_bit, stalled_clocks=stall))
        return actual

    def check(self):
        self.oracle.advance(self.tick)
        for kind, target in zip(KINDS, self.targets):
            actual = [{key: event[key] for key in ("tick", "kind", "address", "response") if key in event}
                      for event in target.events if event["event"] == "commit"]
            require(actual == self.expected_commits, ("SPI commit mismatch", kind, actual, self.expected_commits))
            require(target.state == "idle" and not target.output_enable and not target.errors,
                    ("SPI frontend did not release", kind, target.state, target.errors))
            engine = target.engine
            # Verification only: controllers and event scheduling above never
            # read these engine state fields.  Compare full live FIFO order.
            actual_queue = [engine.fifo[(engine.head + offset) & 7] for offset in range(engine.count)]
            require(actual_queue == [word for _, word in self.oracle.queue], ("FIFO order", kind, actual_queue))
            require(engine.overflow == self.oracle.overflow and engine.registers[0] == self.oracle.next_word,
                    ("FIFO producer state", kind))
        return dict(passed=True, clocks=self.tick + 1, samples=self.samples, reads=self.reads,
                    expected_commits=self.expected_commits, oracle_events=self.oracle.events,
                    final_words=[word for _, word in self.oracle.queue], overflow=self.oracle.overflow,
                    next_produced_word=self.oracle.next_word,
                    dispatcher_prepare_max={kind: target.engine.max_prepare_cycles
                                            for kind, target in zip(KINDS, self.targets)})


def fifo_case(name):
    if name == "empty_then_arrival":
        bus = SPIBus(period=2000)
        require(bus.transaction() == 0xFFFF, "empty snapshot changed after arrival")
        bus.transaction(0x81)
        require(bus.transaction() == 0x1234, "empty read consumed later arrival")
    elif name == "partial_read":
        bus = SPIBus(period=1000)
        require(bus.transaction(bits=8) == 0x12, "partial first byte")
        require(bus.transaction() == 0x1234, "partial read popped its head")
        require(bus.transaction() == 0x1235, "following word/order")
    elif name == "zero_data_abort":
        bus = SPIBus(period=1000)
        require(bus.transaction(bits=0) == 0, "zero-data abort returned bits")
        require(bus.reads[-1]["snapshot_tick"] is None, "zero-data abort scheduled a snapshot")
        require(bus.transaction() == 0x1234, "zero-data abort consumed the head")
    elif name == "full_drop":
        bus = SPIBus(period=1000)
        bus.until(10000)
        require(bus.transaction(0x81) == 0x108, "full/overflow status")
        require(bus.transaction() == 0x1234, "full queue first word")
        require(bus.transaction() == 0x1235, "full queue second word")
    elif name == "full_produce_pop_tie":
        bus = SPIBus(period=10000)
        bus.until(90000 - 4803)
        require(bus.transaction() == 0x1234, "full tie head")
        require(bus.reads[-1]["finish_tick"] == 90000, "full tie misaligned")
        require(bus.transaction(0x81) == 0x107, "producer-first full tie must drop then pop")
    elif name == "nonfull_produce_pop_tie":
        bus = SPIBus(period=10000)
        bus.until(20000 - 4803)
        require(bus.transaction() == 0x1234, "nonfull tie head")
        require(bus.reads[-1]["finish_tick"] == 20000, "nonfull tie misaligned")
        require(bus.transaction(0x81) == 1, "nonfull tie must preserve arriving word")
        require(bus.transaction() == 0x1235, "nonfull tie next word")
    elif name == "clock_stall":
        bus = SPIBus(period=10000)
        bus.until(11000)
        require(bus.transaction(stall_bit=5, stall=31000) == 0x1234, "stalled snapshot changed")
        bus.transaction(0x81)
        require(bus.transaction() == 0x1235, "stalled queue order")
    elif name == "invalid_command":
        bus = SPIBus(period=10000)
        require(bus.transaction(0x00) == 0xFFFF, "invalid command must leave MISO released")
        bus.transaction(0x81)
    else:
        raise ValueError(name)
    return dict(name=name, evidence=bus.check())


def run():
    sensors = [sensor_lifecycle(old, new, stalled, bool(index & 1))
               for index, (old, new) in enumerate(PAIRS) for stalled in (False, True)]
    boundaries = [sensor_boundary(offset) for offset in (-2, -1, 0, 1, 2)]
    boundaries.append(sensor_boundary(-1800, register=0))
    negatives = [sensor_negative(name) for name in ("address", "pointer", "configuration",
                 "readonly_write", "partial_write", "busy_retrigger", "early_nack")]
    fifos = [fifo_case(name) for name in ("empty_then_arrival", "partial_read", "zero_data_abort", "full_drop",
             "full_produce_pop_tie", "nonfull_produce_pop_tie", "clock_stall", "invalid_command")]
    cases = sensors + boundaries + negatives + fifos
    maxima = {kind: max(row["evidence"]["dispatcher_prepare_max"][kind] for row in cases) for kind in KINDS}
    paths = ("experiments/device_pin_gate.py", "experiments/device_frontends.py",
             "experiments/device_behavior.py", "experiments/device_dispatch.py",
             "experiments/device_rule_scan.py",
             "experiments/tmp117_reference.py")
    return dict(
        schema=1, passed=True,
        scope="Matched cycle-level parallel-rule/CPU/sequential-scan dispatchers with identical generic datapath and wire frontends",
        contract=dict(core_hz=20000000, clock_half_cycles=HALF, nominal_bus_hz=100000,
                      sensor_period=PERIOD, input_sampling="old second synchronizer stage",
                      autonomous_order="timer/producer before same-clock frontend commit",
                      spi_enable="direct physical-CS mask; state transitions consume synchronized CS",
                      sensor_read="read-address ACK rising+2 clocks",
                      sensor_write="last config-data ACK rising+2 clocks",
                      spi_read="fall after eighth command rise+2 clocks",
                      spi_finish="sixteenth data rise+2 clocks", fifo_depth=8),
        summary=dict(sensor_lifecycles=len(sensors), sensor_boundaries=len(boundaries),
                     sensor_negative_controls=len(negatives), fifo_cases=len(fifos),
                     dispatcher_instances_per_case=len(KINDS),
                     simulated_clocks_per_dispatcher=sum(row["evidence"]["clocks"] for row in cases),
                     max_prepare_cycles=maxima),
        sensor_lifecycles=sensors, sensor_boundaries=boundaries,
        sensor_negative_controls=negatives, fifo_cases=fifos,
        limitations=[
            "Python cycle models; no RTL, synthesis, physical timing or area result for these downloaded behavior engines",
            "The FIFO is an explicitly defined abstract device, not emulation of an identified commercial sensor",
            "The same frontend and atomic datapath are intentionally shared by all three dispatchers; this does not independently validate those shared components",
            "Independent clock/event oracles and sampled data validate the exercised wire behavior only",
            "Configured sensor subset excludes analog conversion, EEPROM, general-call reset, continuous mode and I2C timeout",
            "Four-pin digital synchronizers and direct CS mask do not prove electrical or metastability behavior",
        ],
        source_sha256={path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest() for path in paths})


def main():
    report = run()
    path = ROOT / "results/device_pin_gate.json"
    path.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(dict(passed=report["passed"], **report["summary"], result=str(path)), indent=2))


if __name__ == "__main__":
    main()
