"""Independent UART RX timing replay using public loader, status and pad pins.

No instruction interpreter or timing model is imported. A serialized 8-N-1
frame drives P0 independently of the fixed 50 ns core clock. External changes
settle before a coincident core edge, and observations follow settled RTL.
Bit periods use 1/16 core period, or 3125 ps; start phases use exact ps.
"""

import json
import os
from pathlib import Path

import cocotb
from cocotb.triggers import ReadOnly, ReadWrite, Timer
from cocotb.utils import get_sim_time

from flex_timing_pins import timing_pins, program_capacity


ROOT = Path(__file__).resolve().parents[1]
UNIT_PS = 3125
PERIOD_UNITS = 16
PERIOD_PS = 50000
IDENTITY_FIELDS = ("id", "program", "command", "bit_period_units",
                   "start_phase_ps", "end_guard_clocks")
EXPECTED_FIELDS = {"readback", "paused", "fault", "released", "ownership_ok"}


def _validate_case(case):
    assert isinstance(case, dict)
    assert all(field in case for field in IDENTITY_FIELDS), "incomplete case identity"
    assert isinstance(case["id"], str) and case["id"], "case needs a stable id"
    words = case["program"]
    assert isinstance(words, list) and 0 < len(words) <= program_capacity()
    assert all(type(word) is int and 0 <= word <= 0xFFFF for word in words)
    assert type(case["command"]) is int and 0 <= case["command"] <= 255
    assert type(case["bit_period_units"]) is int and case["bit_period_units"] > 0
    assert type(case["start_phase_ps"]) is int and 0 <= case["start_phase_ps"] < PERIOD_PS
    assert type(case["end_guard_clocks"]) is int and case["end_guard_clocks"] >= 0
    expected = case["expected"]
    assert isinstance(expected, dict) and set(expected) == EXPECTED_FIELDS
    assert expected["readback"] is None or (
        type(expected["readback"]) is int and 0 <= expected["readback"] <= 255)
    for field in EXPECTED_FIELDS - {"readback"}:
        assert type(expected[field]) is bool


async def _replay(dut, case):
    pins = timing_pins(dut)
    # UART peer owns only P0. The remaining pads pull high and must stay undriven.
    pins.set_external(15, 1)
    await pins.reset()
    await pins.load(case["program"])
    await pins.start(case["program"], model=False)

    start = 32 * PERIOD_PS + case["start_phase_ps"]
    bit_period = case["bit_period_units"] * UNIT_PS
    end = start + 10 * bit_period + case["end_guard_clocks"] * PERIOD_PS
    events = {start: {"kind": "start", "bit_index": None, "value": 0}}
    for bit in range(8):
        events[start + (bit + 1) * bit_period] = {
            "kind": "data", "bit_index": bit, "value": (case["command"] >> bit) & 1}
    events[start + 9 * bit_period] = {"kind": "stop", "bit_index": None, "value": 1}
    times = sorted(set(range(0, end + 1, PERIOD_PS // 2)) | set(events) | {end})

    # Pins.start leaves clk high half a period after the last rising edge.
    # Preserve the period while handing control to this independent scheduler.
    dut.clk.value = 0
    pins._drive_inputs()
    await Timer(PERIOD_PS // 2, unit="ps")
    origin_ps = int(get_sim_time(unit="ps"))

    external = 15
    last_time = 0
    previous_pads = previous_direction = None
    frame_events, pad_transitions, ownership_transitions = [], [], []
    ownership_violations = []
    for time in times:
        if time > last_time:
            await Timer(time - last_time, unit="ps")
        event = events.get(time)
        if event is not None:
            external = 14 | event["value"]
        pins.set_external(external, 1)
        pins._drive_inputs()
        # First flush queued pin writes, then settle their combinational paths
        # before a same-time core edge. Both barriers preserve simulation time.
        await ReadWrite()
        await ReadWrite()
        if time % (PERIOD_PS // 2) == 0:
            dut.clk.value = int(time % PERIOD_PS == 0)
        await ReadOnly()

        elapsed_ps = int(get_sim_time(unit="ps")) - origin_ps
        assert elapsed_ps == time, (time, elapsed_ps)
        observed_time = elapsed_ps
        pads, direction = pins.resolved_pins(), pins.direction
        if pads != previous_pads:
            pad_transitions.append({"time_ps": observed_time, "pads": pads,
                                    "rx": pads & 1})
            previous_pads = pads
        if direction != previous_direction:
            ownership_transitions.append({"time_ps": observed_time,
                                          "direction": direction})
            previous_direction = direction
        if direction:
            ownership_violations.append({"time_ps": observed_time,
                                         "direction": direction})
        if event is not None:
            frame_events.append({"time_ps": observed_time, **event,
                                 "observed_rx": pads & 1})
        last_time = time

    assert len(frame_events) == 10
    final_status = pins.status()
    released = pins.direction == 0
    # A running, unpaused program rejects host snapshot commands. Do not read
    # hidden RX state or modify execution to obtain an otherwise unavailable byte.
    await Timer(1, unit="ps")
    readback = None
    if not final_status["running"] or final_status["paused"]:
        readback = await pins.read_rx()

    return {
        **{field: case[field] for field in IDENTITY_FIELDS},
        "readback": readback, "paused": bool(final_status["paused"]),
        "fault": bool(final_status["fault"]), "released": released,
        "ownership_ok": not ownership_violations,
        "frame_events": frame_events, "pad_transitions": pad_transitions,
        "ownership_transitions": ownership_transitions,
        "ownership_violations": ownership_violations,
        "final_status": final_status, "observation_end_ps": end,
    }


@cocotb.test()
async def uart_timing_witnesses_replay(dut):
    cases_path = Path(os.environ.get("UART_TIMING_CASES",
                                    ROOT / "build/uart-timing-contract/cases.json"))
    metrics_path = Path(os.environ.get("UART_TIMING_METRICS",
                                      ROOT / "build/uart-timing-contract/rtl-metrics.json"))
    report = {"suite": "uart_timing_witnesses_replay", "status": "incomplete",
              "core_period_ns": 50, "bit_period_unit_ps": UNIT_PS,
              "units_per_core_period": PERIOD_UNITS,
              "cases": [], "mismatches": []}
    metrics_path.parent.mkdir(parents=True, exist_ok=True)

    def save_report():
        metrics_path.write_text(json.dumps(report, indent=2) + "\n")

    save_report()
    try:
        document = json.loads(cases_path.read_text())
        cases = document["cases"] if isinstance(document, dict) else document
        assert isinstance(cases, list) and cases, "no UART timing witnesses provided"
        for case in cases:
            _validate_case(case)
        assert len({case["id"] for case in cases}) == len(cases), "duplicate witness ids"
        for index, case in enumerate(cases, 1):
            actual = await _replay(dut, case)
            report["cases"].append(actual)
            for field, expected in case["expected"].items():
                if actual[field] != expected:
                    report["mismatches"].append({"id": case["id"], "field": field,
                                                 "expected": expected, "actual": actual[field]})
            if index % 64 == 0:
                save_report()
    except BaseException as error:
        report["exception"] = type(error).__name__ + ": " + str(error)
        save_report()
        raise
    report["status"] = "failed" if report["mismatches"] else "passed"
    save_report()
    assert not report["mismatches"], json.dumps(report["mismatches"], indent=2)
