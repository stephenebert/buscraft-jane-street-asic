"""Independent public-pin replay of bounded TMP117 ISA transaction routines.

The I2C controller below knows byte traffic and open-drain pins only. It imports
no ISA interpreter and does not inspect internal RTL. Expected values arrive
as fixed transaction contracts, not observations from a software core model.
"""

import json
import os
from pathlib import Path

import cocotb

from test_programmable_output import Pins


class Controller:
    def __init__(self, pins, half_clocks=100):
        self.pins = pins
        self.half = half_clocks
        self.sda = self.scl = 1
        self.acks = []
        self.read_bytes = []
        self.stalls = []
        self.violations = []
        pins.peer = self.observe

    def observe(self, pins):
        if pins.direction & ~1 or pins.direction & pins.protocol_output:
            if len(self.violations) < 8:
                self.violations.append(dict(cycle=pins.cycles, direction=pins.direction,
                                            output=pins.protocol_output))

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

    async def bit(self, value, stall=0, sample=False):
        self.levels(sda=value, scl=0)
        if stall:
            start = self.pins.cycles
            await self.pins.cycle(stall)
            self.stalls.append(dict(start_cycle=start, duration_clocks=stall,
                                    status_after=self.pins.status(),
                                    direction_after=self.pins.direction))
        await self.pins.cycle(self.half)
        self.levels(scl=1)
        await self.pins.cycle(self.half // 2)
        observed = self.pins.resolved_pins() & 1 if sample else None
        await self.pins.cycle(self.half - self.half // 2)
        self.levels(scl=0)
        return observed

    async def write(self, value, stall=0):
        for index in range(8):
            await self.bit((value >> (7 - index)) & 1,
                           stall=stall if index == 3 else 0)
        ack = await self.bit(1, sample=True)
        self.acks.append(ack)

    async def read(self, acknowledge):
        value = 0
        for _ in range(8):
            value = (value << 1) | await self.bit(1, sample=True)
        # The controller owns this bit. Include its resolved value to detect a
        # target that fails to release SDA for the controller's ACK or NACK.
        observed = await self.bit(0 if acknowledge else 1, sample=True)
        self.read_bytes.append(dict(value=value, controller_ack=observed))

    async def stop(self):
        self.levels(sda=0, scl=0)
        await self.pins.cycle(self.half)
        self.levels(scl=1)
        await self.pins.cycle(self.half)
        self.levels(sda=1)
        await self.pins.cycle(self.half)


async def replay(dut, case):
    pins = Pins(dut)
    pins.set_external(15, 3)
    await pins.reset()
    await pins.load(case["program"])
    await pins.start(case["program"], model=False)
    controller = Controller(pins, case["scl_half_clocks"])
    await pins.cycle(32)
    await controller.start()
    for index, value in enumerate(case["write_bytes"]):
        stall = case.get("stall_clocks", 0) if index == case.get("stall_byte") else 0
        await controller.write(value, stall)
    if case["read"]:
        await controller.start(repeated=True)
        await controller.write(0x91)
        await controller.read(acknowledge=True)
        await controller.read(acknowledge=False)
    await controller.stop()
    status = pins.status()
    word = ((controller.read_bytes[0]["value"] << 8) | controller.read_bytes[1]["value"]
            if case["read"] else None)
    return dict(id=case["id"], target_acks=controller.acks, read_word=word,
                controller_acks=[row["controller_ack"] for row in controller.read_bytes],
                fault=bool(status["fault"]), done=bool(status["done"]),
                running=bool(status["running"]), loader_error=bool(status["error"]),
                released=pins.direction == 0, safe_open_drain=not controller.violations,
                public_status=status, violations=controller.violations,
                stalls=controller.stalls, total_core_clocks=pins.cycles)


@cocotb.test()
async def tmp117_isa_public_pin_replay(dut):
    cases = json.loads(Path(os.environ["TMP117_ISA_CASES"]).read_text())["cases"]
    metrics = Path(os.environ["TMP117_ISA_METRICS"])
    report = dict(status="incomplete", suite="tmp117_isa_public_pin_replay", cases=[], mismatches=[])

    def save():
        metrics.write_text(json.dumps(report, indent=2) + "\n")

    save()
    try:
        assert cases and len({case["id"] for case in cases}) == len(cases)
        for case in cases:
            assert 0 < len(case["program"]) <= 64
            assert case["scl_half_clocks"] == 100
            row = await replay(dut, case)
            report["cases"].append(row)
            for field, expected in case["expected"].items():
                if row[field] != expected:
                    report["mismatches"].append(dict(id=case["id"], field=field,
                                                      expected=expected, actual=row[field]))
            if case.get("stall_clocks"):
                stall = row["stalls"]
                if not (len(stall) == 1 and stall[0]["duration_clocks"] == 311000 and
                        stall[0]["status_after"]["running"] and
                        not stall[0]["status_after"]["fault"]):
                    report["mismatches"].append(dict(id=case["id"], field="stall", actual=stall))
            save()
    except BaseException as error:
        report["exception"] = type(error).__name__ + ": " + str(error)
        save()
        raise
    report["status"] = "failed" if report["mismatches"] else "passed"
    save()
    assert not report["mismatches"], json.dumps(report["mismatches"], indent=2)
