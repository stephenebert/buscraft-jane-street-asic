"""Replay SPI timing witnesses through the host loader and external RTL pins.

The fixture knows only SPI edges, resolved pads and public host transactions.
It imports no ISA or timing model, and never inspects internal RTL state.
Times use 1/16 of the 50 ns core period. External changes precede a coincident
core edge; measurements follow settled RTL, making a same-time change zero
setup. Hold measurements with no later transition are observation lower bounds.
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
EXPECTED_FIELDS = {
    "response", "command_readback", "setup_units", "hold_units",
    "response_sample_units", "response_enabled", "ownership_ok",
    "fault", "paused", "released",
}


def _validate_case(case):
    assert isinstance(case["id"], str) and case["id"], "case needs a stable id"
    assert isinstance(case["program"], list) and 0 < len(case["program"]) <= program_capacity()
    assert all(type(word) is int and 0 <= word <= 0xFFFF for word in case["program"])
    assert type(case["command"]) is int and 0 <= case["command"] <= 255
    assert type(case["phase_units"]) is int and 0 <= case["phase_units"] < 16
    for field in ("high_clocks", "low_clocks"):
        assert type(case[field]) is int and case[field] > 0
    assert isinstance(case["expected"], dict)
    assert set(case["expected"]) == EXPECTED_FIELDS, case["expected"]
    for field in ("required_setup_units", "required_hold_units"):
        assert type(case[field]) is int and PERIOD_UNITS <= case[field] <= 64 * PERIOD_UNITS
        assert case[field] % PERIOD_UNITS == 0
    for field in ("setup_units", "hold_units", "response_sample_units"):
        values = case["expected"][field]
        assert isinstance(values, list) and len(values) == 8
        assert all(type(value) is int and value >= 0 for value in values)
    enabled = case["expected"]["response_enabled"]
    assert isinstance(enabled, list) and len(enabled) == 8
    assert all(type(value) is bool for value in enabled)
    for field in ("ownership_ok", "fault", "paused", "released"):
        assert type(case["expected"][field]) is bool
    assert type(case["expected"]["response"]) is int
    assert 0 <= case["expected"]["response"] <= 255
    readback = case["expected"]["command_readback"]
    assert readback is None or type(readback) is int and 0 <= readback <= 255


async def _replay(dut, case):
    pins = timing_pins(dut)
    # External master owns MOSI/SCLK/CS throughout loading and replay.
    pins.set_external(8, 13)
    await pins.reset()
    await pins.load(case["program"])
    await pins.start(case["program"], model=False)

    high = case["high_clocks"] * PERIOD_UNITS
    low = case["low_clocks"] * PERIOD_UNITS
    phase = case["phase_units"]
    cs_assert = 32 * PERIOD_UNITS + phase
    first_rise = 40 * PERIOD_UNITS + phase
    rises = [first_rise + bit * (high + low) for bit in range(16)]
    falls = [time + high for time in rises]
    cs_release = falls[-1] + low
    end = cs_release + 32 * PERIOD_UNITS
    external_events = {cs_assert: ("select", None), cs_release: ("release", None)}
    for bit, (rise, fall) in enumerate(zip(rises, falls)):
        assert rise not in external_events and fall not in external_events
        external_events[rise] = ("rise", bit)
        external_events[fall] = ("fall", bit)
    core_edges = range(0, end + 1, PERIOD_UNITS // 2)
    times = sorted(set(core_edges) | set(external_events) | {end})

    # Pins.start returns half a period after its last rise with clk still high.
    # A further half-period low phase puts the next rise exactly one period later.
    dut.clk.value = 0
    pins._drive_inputs()
    await Timer(25, unit="ns")

    external = 8
    previous = None
    last_change = 0
    transitions = []
    samples = []
    ownership_violations = []
    last_time = 0
    origin_ps = int(get_sim_time(unit="ps"))
    for time in times:
        if time > last_time:
            await Timer((time - last_time) * UNIT_PS, unit="ps")
        event, bit = external_events.get(time, (None, None))
        if event == "select":
            external = (case["command"] >> 7) & 1
        elif event == "release":
            external = 8
        elif event == "rise":
            external |= 4
        elif event == "fall":
            next_bit = bit + 1
            mosi = ((case["command"] >> (7 - next_bit)) & 1
                    if next_bit < 8 else 1 - (case["command"] & 1))
            external = mosi
        pins.set_external(external, 13)
        pins._drive_inputs()
        # First flush queued pin writes, then settle their combinational paths
        # before a same-time core edge. Both barriers preserve simulation time.
        await ReadWrite()
        await ReadWrite()
        if time % (PERIOD_UNITS // 2) == 0:
            dut.clk.value = int(time % PERIOD_UNITS == 0)
        await ReadOnly()

        elapsed_ps = int(get_sim_time(unit="ps")) - origin_ps
        assert elapsed_ps == time * UNIT_PS, (time, elapsed_ps)

        enabled = bool(pins.direction & 2)
        value = (pins.resolved_pins() >> 1) & 1
        now = (value, enabled)
        if previous is None or now != previous:
            transitions.append({"time_units": time, "value": value,
                                "enabled": enabled})
            last_change = time
            previous = now
        if pins.direction & ~2 or (enabled and external & 8):
            ownership_violations.append({"time_units": time,
                                         "direction": pins.direction,
                                         "cs": bool(external & 8)})
        if event == "rise" and bit >= 8:
            samples.append({"time_units": time, "value": value,
                            "enabled": enabled, "setup_units": time - last_change})
        last_time = time

    assert len(samples) == 8
    hold_units, hold_lower_bound = [], []
    for sample in samples:
        subsequent = next((entry["time_units"] for entry in transitions
                           if entry["time_units"] > sample["time_units"]), None)
        hold_units.append((end if subsequent is None else subsequent) - sample["time_units"])
        hold_lower_bound.append(subsequent is None)
    final_status = pins.status()
    released = pins.direction == 0
    response = 0
    for sample in samples:
        response = (response << 1) | sample["value"]

    # Host commands need a write-capable timestep after the observation window.
    await Timer(1, unit="ps")
    command_readback = None
    if not final_status["running"] or final_status["paused"]:
        command_readback = await pins.read_rx()

    return {
        "id": case["id"], "response": response,
        "command_readback": command_readback,
        "setup_units": [sample["setup_units"] for sample in samples],
        "hold_units": hold_units, "hold_lower_bound": hold_lower_bound,
        "response_sample_units": [sample["time_units"] for sample in samples],
        "response_enabled": [sample["enabled"] for sample in samples],
        "miso_transitions": transitions,
        "ownership_ok": not ownership_violations,
        "ownership_violations": ownership_violations,
        "fault": bool(final_status["fault"]), "paused": bool(final_status["paused"]),
        "released": released, "cs_assert_units": cs_assert,
        "cs_release_units": cs_release, "observation_end_units": end,
    }


@cocotb.test()
async def spi_timing_witnesses_replay(dut):
    cases_path = Path(os.environ.get("SPI_TIMING_CASES",
                                    ROOT / "build/spi-timing-contract/cases.json"))
    metrics_path = Path(os.environ.get("SPI_TIMING_METRICS",
                                      ROOT / "build/spi-timing-contract/rtl-metrics.json"))
    report = {"suite": "spi_timing_witnesses_replay", "status": "incomplete",
              "core_period_ns": 50, "units_per_core_period": PERIOD_UNITS,
              "cases": [], "mismatches": []}
    metrics_path.parent.mkdir(parents=True, exist_ok=True)

    def save_report():
        metrics_path.write_text(json.dumps(report, indent=2) + "\n")

    save_report()
    try:
        document = json.loads(cases_path.read_text())
        cases = document["cases"] if isinstance(document, dict) else document
        assert isinstance(cases, list) and cases, "no timing witnesses provided"
        assert len({case["id"] for case in cases}) == len(cases), "duplicate witness ids"
        for case in cases:
            _validate_case(case)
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
