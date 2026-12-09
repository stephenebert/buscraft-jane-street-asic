"""Independent pin controller for the ordinary fixed TMP117-subset RTL target.

No Python sensor/ISA model is imported. Expected words, read side effects and
conversion deadlines are derived from this controller's public pin edges.
The ordinary target has a parallel setup interface, not the chip host loader.
"""

import json
import os
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import First, ReadOnly, Timer
from cocotb.utils import get_sim_time


PERIOD = 50
HALF = 100
OLD = 0x0000
NEW = 0xF380
DURATION = 310000


def now():
    return int(get_sim_time(unit="ns"))


def require(condition, message):
    if not condition:
        raise AssertionError(message)


class Bus:
    def __init__(self, dut):
        self.dut = dut
        self.raw = 15
        self.alerts = []
        self.violations = []
        self.acks = []
        self.reads = []
        self.snapshots = []
        self.data_samples = 0
        self.monitor = None
        self.previous_direction = 0
        self.previous_alert = 1
        self.start_ns = now()

    @staticmethod
    def value(signal):
        try:
            return int(signal.value)
        except ValueError:
            return 0

    def levels(self):
        oe = self.value(self.dut.outputdirections)
        output = self.value(self.dut.outputpins)
        return self.raw & ~(oe & ~output) & 15

    def resolve(self):
        self.dut.pin_inputs.value = self.levels()

    def drive(self, sda, scl):
        self.raw = 12 | sda | (scl << 1)
        self.resolve()

    async def advance(self, clocks):
        require(clocks >= 0, "negative wait")
        if clocks:
            await Timer(clocks * PERIOD, unit="ns")

    async def until(self, time_ns):
        require(time_ns >= now(), ("event in past", time_ns, now()))
        if time_ns > now():
            await Timer(time_ns - now(), unit="ns")

    async def falling_phase(self):
        remainder = now() % PERIOD
        if remainder:
            await Timer(PERIOD - remainder, unit="ns")

    async def watch(self):
        while True:
            await First(self.dut.outputdirections.value_change, self.dut.outputpins.value_change)
            transition_ns = now()
            await ReadOnly()
            direction = self.value(self.dut.outputdirections)
            output = self.value(self.dut.outputpins)
            if direction & ~5 or output != 0:
                self.violations.append(dict(time_ns=transition_ns, reason="pin ownership",
                                            direction=direction, output=output))
            if (direction ^ self.previous_direction) & 1 and self.raw & 2:
                self.violations.append(dict(time_ns=transition_ns, reason="SDA changed during SCL high"))
            alert = (self.levels() >> 2) & 1
            if alert != self.previous_alert:
                self.alerts.append(dict(time_ns=transition_ns, value=alert,
                                        scl=(self.raw >> 1) & 1))
            self.previous_alert, self.previous_direction = alert, direction
            # Resolve public output feedback in the next writable timestep.
            # One picosecond is far before the next core edge and is excluded
            # from edge timestamps, which name the registered output change.
            await Timer(1, unit="ps")
            self.resolve()

    async def reset(self):
        self.dut.rst_n.value = 0
        self.dut.enable.value = 0
        self.dut.cfg_write.value = 0
        self.dut.cfg_address.value = 0
        self.dut.cfg_data.value = 0
        self.drive(1, 1)
        await self.advance(8)
        self.dut.rst_n.value = 1
        await self.advance(4)
        self.dut.enable.value = 1
        await self.advance(8)
        require(self.value(self.dut.outputdirections) == 0, "reset did not release outputs")
        require(self.value(self.dut.outputpins) == 0, "ordinary target output latches must remain zero")
        self.previous_direction = 0
        self.previous_alert = 1
        self.monitor = cocotb.start_soon(self.watch())

    async def start(self):
        self.drive(1, 0)
        await self.advance(HALF)
        self.drive(1, 1)
        await self.advance(HALF)
        self.drive(0, 1)
        await self.advance(HALF)
        self.drive(0, 0)

    async def stop(self):
        self.drive(0, 0)
        await self.advance(HALF)
        self.drive(0, 1)
        await self.advance(HALF)
        self.drive(1, 1)
        await self.advance(HALF)
        require(not self.value(self.dut.outputdirections) & 1, "STOP did not release SDA")

    @staticmethod
    def consumed_edge(raw_rise_ns):
        # GPI clock rises at25+50n; external edges occur at50n. The consuming
        # edge follows the first input sample by two full core clocks.
        first_edge = ((raw_rise_ns - 25 + PERIOD - 1) // PERIOD) * PERIOD + 25
        return first_edge + 2 * PERIOD

    async def write_byte(self, value, ack=True, read_commit=False):
        for bit in range(7, -1, -1):
            level = (value >> bit) & 1
            self.drive(level, 0)
            await self.advance(HALF)
            self.drive(level, 1)
            await self.advance(HALF)
        self.drive(1, 0)
        await self.advance(HALF)
        rise_ns = now()
        self.drive(1, 1)
        await self.advance(HALF // 2)
        actual_ack = not bool(self.levels() & 1)
        self.acks.append(dict(time_ns=now(), byte=value, acknowledged=actual_ack))
        require(actual_ack == ack, ("ACK mismatch", value, actual_ack, ack, now()))
        await self.advance(HALF - HALF // 2)
        self.drive(1, 0)
        consumed = self.consumed_edge(rise_ns)
        if read_commit:
            self.snapshots.append(consumed)
        return consumed

    async def read_byte(self, ack):
        value = 0
        for _ in range(8):
            self.drive(1, 0)
            await self.advance(HALF)
            self.drive(1, 1)
            await self.advance(HALF // 2)
            value = (value << 1) | (self.levels() & 1)
            self.data_samples += 1
            await self.advance(HALF - HALF // 2)
        self.drive(0 if ack else 1, 0)
        await self.advance(HALF)
        self.drive(0 if ack else 1, 1)
        await self.advance(HALF // 2)
        require((self.levels() & 1) == (0 if ack else 1), "target did not release controller ACK/NACK")
        await self.advance(HALF - HALF // 2)
        self.drive(1, 0)
        return value

    async def select_pointer(self, pointer, stop=False):
        await self.start()
        await self.write_byte(0x90)
        await self.write_byte(pointer)
        if stop:
            await self.stop()

    async def read_current(self, expected, short=False, extend=False):
        await self.start()
        snapshot = await self.write_byte(0x91, read_commit=True)
        high = await self.read_byte(not short)
        if short:
            actual = high
            require(actual == expected >> 8, ("short response", actual, expected >> 8))
        else:
            low = await self.read_byte(extend)
            actual = (high << 8) | low
            require(actual == expected, ("response word", actual, expected, snapshot))
            if extend:
                require(await self.read_byte(False) == 0xff, "unsupported extension did not release SDA")
        await self.stop()
        self.reads.append(dict(snapshot_ns=snapshot, expected=expected, actual=actual,
                               short=short, extended=extend))
        return actual, snapshot

    async def read_word(self, pointer, expected, stop=False, short=False, extend=False):
        await self.select_pointer(pointer, stop)
        return await self.read_current(expected, short, extend)

    async def write_config(self, value=0x0c04, ack=True, extra=False):
        await self.start()
        for byte in (0x90, 1, value >> 8):
            await self.write_byte(byte)
        committed = await self.write_byte(value & 255, ack=ack)
        if extra:
            await self.write_byte(0x55, ack=False)
        await self.stop()
        return committed

    def finish(self, expected_alerts):
        observed = [(row["time_ns"], row["value"]) for row in self.alerts]
        require(observed == expected_alerts, ("ALERT timeline", observed, expected_alerts))
        require(not self.violations, self.violations)
        require(not self.value(self.dut.outputdirections) & 1, "SDA not released at end")
        return dict(passed=True, elapsed_core_clocks=(now() - self.start_ns) // PERIOD,
                    acks=self.acks, reads=self.reads, alerts=self.alerts,
                    expected_alerts=[dict(time_ns=t, value=v) for t, v in expected_alerts],
                    data_bits_sampled=self.data_samples, violations=self.violations)


async def controller_case(bus, stalled=False, faulty=False):
    commit = await bus.write_config()
    deadline = commit + DURATION * PERIOD
    await bus.read_word(1, 0x0c04)
    await bus.read_word(0, OLD, stop=True)
    if stalled:
        await bus.until(deadline - 6000 * PERIOD - 25)
        await bus.select_pointer(1)
        require(not bus.raw & 2, "stalled case did not hold SCL low")
    await bus.until(deadline + 1000 * PERIOD)
    await bus.falling_phase()
    require(not bus.levels() & 4, "conversion did not assert ALERT")
    if stalled:
        first, clear = await bus.read_current(0x2404)
    else:
        first, clear = await bus.read_word(1, 0x2404)
    examined = []
    if faulty:
        outcome = "timeout"
        for _ in range(3):
            status, _ = await bus.read_word(1, 0x0404)
            examined.append(status)
            if status & 0x2000:
                await bus.read_word(0, NEW)
                outcome = "completed"
                break
        require(outcome == "timeout", "double-read controller unexpectedly observed ready")
    else:
        require(first & 0x2000, "correct controller did not consume ready")
        value, _ = await bus.read_word(0, NEW)
        examined.append(first)
        outcome = "completed"
    result = bus.finish([(deadline, 0), (clear, 1)])
    if stalled:
        require(bus.alerts[0]["scl"] == 0, "ALERT did not assert during the stall")
    return dict(outcome=outcome, examined_status=examined, conversion_commit_ns=commit,
                deadline_ns=deadline, stalled=stalled, faulty=faulty, evidence=result)


async def boundary_case(bus, offset, pointer=0):
    deadline = await bus.write_config() + DURATION * PERIOD
    await bus.select_pointer(pointer, stop=True)
    snapshot = deadline + offset * PERIOD
    # START300 + address1600 + ACKlow100 clocks; then old-sync consumes125ns later.
    await bus.until(snapshot - 2000 * PERIOD - 125)
    expected = (OLD if offset < 0 else NEW) if pointer == 0 else (0x0c04 if offset < 0 else 0x2404)
    _, actual_snapshot = await bus.read_current(expected)
    require(actual_snapshot == snapshot, "boundary placement mismatch")
    _, second = await bus.read_word(1, 0x2404 if offset < 0 else 0x0404)
    await bus.read_word(0, NEW)
    alerts = [(deadline, 0), (second, 1)] if offset < 0 else ([] if offset == 0 else [(deadline, 0), (snapshot, 1)])
    return dict(offset_clocks=offset, pointer=pointer, deadline_ns=deadline,
                snapshot_ns=snapshot, evidence=bus.finish(alerts))


async def midword_case(bus):
    deadline = await bus.write_config() + DURATION * PERIOD
    await bus.select_pointer(0, stop=True)
    snapshot = deadline - 1800 * PERIOD
    await bus.until(snapshot - 2000 * PERIOD - 125)
    await bus.read_current(OLD)
    _, cleared = await bus.read_word(1, 0x2404)
    await bus.read_word(0, NEW)
    return dict(deadline_ns=deadline, snapshot_ns=snapshot,
                evidence=bus.finish([(deadline, 0), (cleared, 1)]))


async def negative_case(bus):
    await bus.start()
    await bus.write_byte(0x92, ack=False)
    await bus.stop()
    await bus.start()
    await bus.write_byte(0x90)
    await bus.write_byte(2, ack=False)
    await bus.stop()
    await bus.write_config(0x0c05, ack=False)
    await bus.start()
    await bus.write_byte(0x90)
    await bus.write_byte(0)
    await bus.write_byte(0x55, ack=False)
    await bus.stop()
    await bus.start()
    for byte in (0x90, 1, 0x0c):
        await bus.write_byte(byte)
    await bus.stop()
    await bus.read_word(1, 0x0404)
    await bus.read_word(0, OLD)
    return dict(controls=["wrong address", "unsupported pointer", "unsupported configuration",
                          "temperature write", "partial configuration STOP"], evidence=bus.finish([]))


async def short_and_extension_case(bus):
    deadline = await bus.write_config(extra=True) + DURATION * PERIOD
    await bus.until(deadline + 1000 * PERIOD)
    await bus.falling_phase()
    _, cleared = await bus.read_word(1, 0x2404, short=True)
    await bus.read_word(1, 0x0404, extend=True)
    await bus.read_word(0, NEW)
    return dict(controls=["extra configuration byte NACK", "early read NACK", "unsupported third read byte"],
                evidence=bus.finish([(deadline, 0), (cleared, 1)]))


async def setup_interface_case(bus):
    # Exercise the ordinary comparator's separate setup ports. Configuration
    # is allowed only while disabled; an attempted active write must be ignored.
    bus.dut.enable.value = 0
    await bus.advance(4)
    for address, value in ((0, 0x1234), (1, 0xabcd), (2, 3), (3, 1)):
        bus.dut.cfg_address.value = address
        bus.dut.cfg_data.value = value
        bus.dut.cfg_write.value = 1
        await bus.advance(2)
        bus.dut.cfg_write.value = 0
        await bus.advance(2)
    bus.dut.enable.value = 1
    await bus.advance(4)
    bus.dut.cfg_address.value = 1
    bus.dut.cfg_data.value = 0xffff
    bus.dut.cfg_write.value = 1
    await bus.advance(2)
    bus.dut.cfg_write.value = 0
    await bus.read_word(0, 0x1234)
    commit = await bus.write_config()
    deadline = commit + 65539 * PERIOD
    await bus.until(deadline + 1000 * PERIOD)
    await bus.falling_phase()
    _, clear = await bus.read_word(1, 0x2404)
    await bus.read_word(0, 0xabcd)
    return dict(old_temperature=0x1234, new_temperature=0xabcd, conversion_clocks=65539,
                ignored_active_setup_write=0xffff,
                evidence=bus.finish([(deadline, 0), (clear, 1)]))


async def polarity_and_dr_case(bus):
    # A short timer bounds this separate register-control check. The primary
    # deadline cases above retain the full310000-clock conversion duration.
    bus.dut.enable.value = 0
    await bus.advance(4)
    for address, value in ((2, 17), (3, 0)):
        bus.dut.cfg_address.value = address
        bus.dut.cfg_data.value = value
        bus.dut.cfg_write.value = 1
        await bus.advance(2)
        bus.dut.cfg_write.value = 0
        await bus.advance(2)
    bus.dut.enable.value = 1
    await bus.advance(4)
    active_high_commit = await bus.write_config(0x0c0c)
    active_high_deadline = active_high_commit + 17 * PERIOD
    _, cleared = await bus.read_word(1, 0x240c)
    disabled_dr_commit = await bus.write_config(0x0c00)
    await bus.read_word(1, 0x2400)
    await bus.read_word(0, NEW)
    alerts = [(active_high_commit, 0), (active_high_deadline, 1),
              (cleared, 0), (disabled_dr_commit, 1)]
    return dict(conversion_clocks=17, controls=["active-high ready and read-clear", "DR-disabled ready remains readable without ALERT"],
                evidence=bus.finish(alerts))


async def final_disabled_write_case(bus):
    # Exactly one disabled rising edge accepts this write. Enable is raised
    # before the immediately following rising edge, with no settling edge.
    bus.dut.enable.value = 0
    bus.dut.cfg_address.value = 0
    bus.dut.cfg_data.value = 0x5678
    bus.dut.cfg_write.value = 1
    await bus.advance(1)
    bus.dut.enable.value = 1
    bus.dut.cfg_write.value = 0
    await bus.advance(4)
    await bus.read_word(0, 0x5678)
    return dict(configured_temperature=0x5678, disabled_accepting_edges=1,
                additional_disabled_settling_edges=0, evidence=bus.finish([]))


@cocotb.test()
async def tmp117_conventional_public_pin_gate(dut):
    metrics = Path(os.environ["TMP117_CONVENTIONAL_METRICS"])
    report = dict(status="incomplete", cases=[], violations=[], old_temperature=OLD,
                  new_temperature=NEW, conversion_clocks=DURATION)
    clock = Clock(dut.clk, PERIOD, unit="ns", impl="gpi")
    clock.start(start_high=False)

    def save():
        metrics.write_text(json.dumps(report, indent=2) + "\n")

    specs = [("correct-idle", controller_case, {}),
             ("correct-stalled", controller_case, {"stalled": True}),
             ("faulty-double-read", controller_case, {"faulty": True})]
    specs += [(f"temperature-boundary-{offset:+}", boundary_case, {"offset": offset})
              for offset in (-2, -1, 0, 1, 2)]
    specs += [("configuration-boundary-tie", boundary_case, {"offset": 0, "pointer": 1}),
              ("conversion-during-word", midword_case, {}),
              ("rejected-and-partial-writes", negative_case, {}),
              ("short-read-and-extension", short_and_extension_case, {}),
              ("parallel-setup-and-active-write-guard", setup_interface_case, {}),
              ("short-timer-polarity-and-dr-control", polarity_and_dr_case, {}),
              ("final-disabled-write-immediate-enable", final_disabled_write_case, {})]
    only_case = os.environ.get("TMP117_CONVENTIONAL_ONLY_CASE")
    if only_case is not None:
        specs = [spec for spec in specs if spec[0] == only_case]
        require(len(specs) == 1, "unknown isolated conventional RTL case")
    save()
    try:
        for name, function, kwargs in specs:
            bus = Bus(dut)
            try:
                await bus.reset()
                result = await function(bus, **kwargs)
                report["cases"].append(dict(id=name, **result))
                save()
            finally:
                if bus.monitor is not None:
                    bus.monitor.cancel()
    except BaseException as error:
        report["exception"] = type(error).__name__ + ": " + str(error)
        save()
        raise
    finally:
        clock.stop()
    report["status"] = "passed"
    save()
