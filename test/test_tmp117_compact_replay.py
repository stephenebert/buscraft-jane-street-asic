"""Public-pin checks of compact repeated-service I2C programs.

This controller imports no ISA interpreter. Transactions and expected results
are independent fixed protocol contracts. All observed state comes from the
public pins/status, including ALERT; no internal RTL signals are accessed.
"""

import json
import os
from pathlib import Path

import cocotb

from test_programmable_output import Pins


class Controller:
    def __init__(self, pins):
        self.pins = pins
        self.sda = self.scl = 1
        self.half = 100
        self.violations = []
        self.alert_transitions = []
        self.previous_alert = None
        self.stalls = []
        pins.peer = self.observe

    @property
    def alert(self):
        return (self.pins.resolved_pins() >> 2) & 1

    def observe(self, pins):
        # Only SDA and ALERT may be enabled, and both must be open drain.
        if pins.direction & ~5 or pins.direction & pins.protocol_output:
            if len(self.violations) < 8:
                self.violations.append(dict(cycle=pins.cycles, direction=pins.direction,
                                            output=pins.protocol_output))
        if self.alert != self.previous_alert:
            self.alert_transitions.append(dict(cycle=pins.cycles, value=self.alert))
            self.previous_alert = self.alert

    def levels(self, sda=None, scl=None):
        if sda is not None:
            self.sda = sda
        if scl is not None:
            self.scl = scl
        self.pins.set_external(12 | self.sda | (self.scl << 1), 3)

    async def start(self, repeated=False):
        if repeated:
            self.levels(sda=1, scl=0)
            await self.pins.cycle(self.half)
            self.levels(scl=1)
            await self.pins.cycle(self.half)
        self.levels(sda=0, scl=1)
        await self.pins.cycle(self.half)
        self.levels(scl=0)

    async def bit(self, value, stall=0, mark_read_ack=False):
        self.levels(sda=value, scl=0)
        if stall:
            start_cycle = self.pins.cycles + 1
            await self.pins.cycle(stall)
            self.stalls.append(dict(start_cycle=start_cycle, clocks=stall,
                                    alert=self.alert, running=bool(self.pins.status()["running"]),
                                    fault=bool(self.pins.status()["fault"])))
        await self.pins.cycle(self.half)
        self.levels(scl=1)
        rise_cycle = self.pins.cycles + 1
        await self.pins.cycle(self.half // 2)
        observed = dict(sda=self.pins.resolved_pins() & 1, alert=self.alert,
                        read_ack_rise_cycle=rise_cycle if mark_read_ack else None,
                        read_ack_rise_half_cycle=(2 * rise_cycle - 1) if mark_read_ack else None)
        await self.pins.cycle(self.half - self.half // 2)
        self.levels(scl=0)
        return observed

    async def write(self, value, stall=0, mark_read_ack=False):
        for bit in range(8):
            await self.bit((value >> (7 - bit)) & 1, stall=stall if bit == 3 else 0)
        return await self.bit(1, mark_read_ack=mark_read_ack)

    async def read(self, ack):
        byte, alerts = 0, []
        for _ in range(8):
            sample = await self.bit(1)
            byte = (byte << 1) | sample["sda"]
            alerts.append(sample["alert"])
        controller_ack = (await self.bit(0 if ack else 1))["sda"]
        return byte, controller_ack, alerts

    async def stop(self):
        self.levels(sda=0, scl=0)
        await self.pins.cycle(self.half)
        self.levels(scl=1)
        await self.pins.cycle(self.half)
        self.levels(sda=1)
        await self.pins.cycle(self.half)

    async def transaction(self, spec):
        before = self.alert
        await self.start()
        acks = [(await self.write(spec.get("address", 0x90)))["sda"],
                (await self.write(spec["pointer"], spec.get("stall_clocks", 0)))["sda"]]
        if spec.get("pointer_stop", False):
            await self.stop()
            await self.start()
        else:
            await self.start(repeated=True)
        read_ack = await self.write(0x91, mark_read_ack=True)
        acks.append(read_ack["sda"])
        bytes_out, controller_acks, alerts = [], [], []
        for ack in spec.get("controller_ack_bits", [True, False]):
            byte, controller_ack, byte_alerts = await self.read(ack)
            bytes_out.append(byte)
            controller_acks.append(controller_ack)
            alerts.extend(byte_alerts)
        await self.stop()
        status = self.pins.status()
        clear_cycle = next((event["cycle"] for event in self.alert_transitions
                            if event["value"] == 1 and event["cycle"] >= read_ack["read_ack_rise_cycle"]), None)
        return dict(target_acks=acks, read_bytes=bytes_out,
                    controller_acks=controller_acks, alert_before=before,
                    alert_during_read=alerts, alert_after=self.alert,
                    read_ack_rise_cycle=read_ack["read_ack_rise_cycle"],
                    read_ack_rise_half_cycle=read_ack["read_ack_rise_half_cycle"],
                    alert_clear_cycle=clear_cycle,
                    alert_latency_clocks=((2 * clear_cycle - read_ack["read_ack_rise_half_cycle"]) / 2
                                          if before == 0 and clear_cycle is not None else None),
                    running=bool(status["running"]), fault=bool(status["fault"]),
                    done=bool(status["done"]), sda_released=not bool(self.pins.direction & 1))


async def replay(dut, case):
    pins = Pins(dut)
    pins.set_external(15, 3)
    await pins.reset()
    await pins.load(case["program"])
    await pins.start(case["program"], model=False)

    controller = Controller(pins)
    await pins.cycle(32)
    initial_alert = controller.alert
    transactions = [await controller.transaction(spec) for spec in case["transactions"]]
    status = pins.status()
    return dict(id=case["id"], initial_alert=initial_alert, transactions=transactions,
                running=bool(status["running"]), fault=bool(status["fault"]),
                done=bool(status["done"]), loader_error=bool(status["error"]),
                sda_released=not bool(pins.direction & 1), alert=controller.alert,
                safe_open_drain=not controller.violations,
                violations=controller.violations, alert_transitions=controller.alert_transitions,
                stalls=controller.stalls,
                total_core_clocks=pins.cycles)


@cocotb.test()
async def tmp117_compact_public_pin_replay(dut):
    cases = json.loads(Path(os.environ["TMP117_COMPACT_CASES"]).read_text())["cases"]
    metrics = Path(os.environ["TMP117_COMPACT_METRICS"])
    report = dict(status="incomplete", suite="tmp117_compact_public_pin_replay", cases=[], mismatches=[])

    def save():
        metrics.write_text(json.dumps(report, indent=2) + "\n")

    def compare(case_id, field, actual, expected):
        if actual != expected:
            report["mismatches"].append(dict(id=case_id, field=field,
                                              expected=expected, actual=actual))

    save()
    try:
        assert cases and len({case["id"] for case in cases}) == len(cases)
        for case in cases:
            assert 0 < len(case["program"]) <= 64
            row = await replay(dut, case)
            report["cases"].append(row)
            for field, expected in case["expected"].items():
                compare(case["id"], field, row[field], expected)
            for index, spec in enumerate(case["transactions"]):
                for field, expected in spec["expected"].items():
                    compare(case["id"], f"transactions[{index}].{field}",
                            row["transactions"][index][field], expected)
            expected_stalls = [spec["stall_clocks"] for spec in case["transactions"] if spec.get("stall_clocks")]
            compare(case["id"], "stall_durations", [s["clocks"] for s in row["stalls"]], expected_stalls)
            for stall in row["stalls"]:
                compare(case["id"], "stall_running", stall["running"], True)
                compare(case["id"], "stall_fault", stall["fault"], False)
            save()
    except BaseException as error:
        report["exception"] = type(error).__name__ + ": " + str(error)
        save()
        raise
    report["status"] = "failed" if report["mismatches"] else "passed"
    save()
    assert not report["mismatches"], json.dumps(report["mismatches"], indent=2)
