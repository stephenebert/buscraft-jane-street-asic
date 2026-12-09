"""Direct RTL grid baseline for the bounded UART RX timing contract.

Only executable words and waveform parameters are inputs. No timing analyzer,
ISA interpreter or predicted observations are used. The program is loaded once;
public STOP/START handshakes restart its execution for every independent frame.
A passing harness means complete measurement, not satisfaction of the contract.
"""

import hashlib
import json
import os
from pathlib import Path

import cocotb
from cocotb.triggers import ReadOnly, ReadWrite, Timer
from cocotb.utils import get_sim_time

from test_programmable_output import Pins


ROOT = Path(__file__).resolve().parents[1]
CORE_PS = 50000
HALF_PS = CORE_PS // 2
BIT_UNIT_PS = 3125
OBSERVATIONS = ("readback", "paused", "fault", "released", "ownership_ok")


def canonical_digest(document):
    return hashlib.sha256(json.dumps(document, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def _integer(value, low, high, name):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer from {low} through {high}")


def validate_contract(contract):
    fields = {"schema_version", "name", "protocol", "program", "commands", "timing", "model"}
    if not isinstance(contract, dict) or set(contract) != fields:
        raise ValueError("unexpected or missing UART baseline contract fields")
    if type(contract["schema_version"]) is not int or contract["schema_version"] != 1:
        raise ValueError("unsupported schema version")
    if not isinstance(contract["name"], str) or not contract["name"]:
        raise ValueError("contract name must be nonempty")
    if contract["protocol"] != "uart_rx" or contract["model"] != "ideal_two_stage_common_phase":
        raise ValueError("baseline requires uart_rx and ideal_two_stage_common_phase")
    words = contract["program"]
    if not isinstance(words, list) or not 1 <= len(words) <= 64:
        raise ValueError("program needs 1..64 executable words")
    for word in words:
        _integer(word, 0, 65535, "program word")
    commands = list(range(256)) if contract["commands"] == "all" else contract["commands"]
    if not isinstance(commands, list) or not 1 <= len(commands) <= 256:
        raise ValueError("commands must be all or an explicit nonempty byte list")
    for command in commands:
        _integer(command, 0, 255, "command")
    if len(set(commands)) != len(commands):
        raise ValueError("duplicate command")
    timing = contract["timing"]
    if not isinstance(timing, dict) or set(timing) != {"bit_period_units", "end_guard_clocks"}:
        raise ValueError("unexpected or missing UART timing fields")
    periods = timing["bit_period_units"]
    if not isinstance(periods, list) or not 1 <= len(periods) <= 256:
        raise ValueError("bit periods need an explicit nonempty grid")
    for period in periods:
        _integer(period, 16, 4096, "bit period")
    if periods != sorted(set(periods)):
        raise ValueError("bit periods must be sorted and unique")
    _integer(timing["end_guard_clocks"], 0, 1024, "end guard")
    return commands, periods, timing["end_guard_clocks"]


def phase_representatives(bit_period_units):
    """Derive event-order cells from frame/end offsets, without analyzer code."""
    _integer(bit_period_units, 16, 4096, "bit period")
    coincidences = set()
    for boundary in range(11):
        event_offset = boundary * bit_period_units * BIT_UNIT_PS
        next_core_edge = ((event_offset + CORE_PS - 1) // CORE_PS) * CORE_PS
        coincidences.add(next_core_edge - event_offset)
    ordered = sorted(coincidences)
    representatives = []
    for index, left in enumerate(ordered):
        right = ordered[index + 1] if index + 1 < len(ordered) else CORE_PS
        representatives.extend((left, left + (right - left) // 2))
    assert len(set(representatives)) == len(representatives)
    return representatives


def assess(observed, command):
    return {
        "data": observed["readback"] == command,
        "completion": observed["paused"] and not observed["fault"],
        "ownership": observed["ownership_ok"] and observed["released"],
    }


async def _start_frame(pins):
    pins.set_external(15, 1)
    # STOP is legal even if the prior frame is still running or faulted. It
    # preserves program memory. START initializes execution registers. These
    # handshakes supply more than two idle clocks after prior pad release.
    await pins.command(3, 0)
    assert not pins.status()["running"] and not pins.status()["fault"]
    await pins.start(model=False)
    pins.dut.clk.value = 0
    pins._drive_inputs()
    await Timer(HALF_PS, unit="ps")


async def _return_to_host_clock(pins, end):
    """Hand back at a regular falling edge without shortening a core period."""
    handoff = ((end + HALF_PS) // CORE_PS) * CORE_PS + HALF_PS
    next_rise = (end // CORE_PS + 1) * CORE_PS
    now = end
    if next_rise < handoff:
        await Timer(next_rise - now, unit="ps")
        pins._drive_inputs()
        await ReadWrite()
        pins.dut.clk.value = 1
        await ReadOnly()
        now = next_rise
    await Timer(handoff - now, unit="ps")
    # The next Pins.command/cycle drives the falling edge at this time.


async def _measure_frame(pins, command, bit_period_units, start_phase_ps, end_guard_clocks):
    await _start_frame(pins)
    origin_ps = int(get_sim_time(unit="ps"))
    start = 32 * CORE_PS + start_phase_ps
    bit_period_ps = bit_period_units * BIT_UNIT_PS
    end = start + 10 * bit_period_ps + end_guard_clocks * CORE_PS
    waveform = [0] + [(command >> bit) & 1 for bit in range(8)] + [1]
    changes = {start + index * bit_period_ps: value for index, value in enumerate(waveform)}
    times = sorted(set(range(0, end + 1, HALF_PS)) | changes.keys() | {end})
    last_time, ownership_ok, settled = 0, True, False
    for time in times:
        if time > last_time:
            await Timer(time - last_time, unit="ps")
        settled = False
        if time in changes:
            pins.set_external(14 | changes[time], 1)
            pins._drive_inputs()
        if time % CORE_PS == 0:
            # Resolve pads and settle input changes before a coincident rising
            # edge. No analog metastability or independently jittered bits are modeled.
            pins._drive_inputs()
            await ReadWrite()
            pins.dut.clk.value = 1
            await ReadOnly()
            settled = True
            ownership_ok &= pins.direction == 0
        elif time % HALF_PS == 0:
            # Outputs can change only on rising edges while reset/enable stay
            # fixed, so a falling edge needs no extra Python observation phase.
            pins.dut.clk.value = 0
        last_time = time
    if not settled:
        await ReadOnly()
    assert int(get_sim_time(unit="ps")) - origin_ps == end
    status = pins.status()
    observed = {"readback": None, "paused": bool(status["paused"]),
                "fault": bool(status["fault"]), "released": pins.direction == 0,
                "ownership_ok": bool(ownership_ok)}
    await _return_to_host_clock(pins, end)
    if not status["running"] or status["paused"]:
        observed["readback"] = await pins.read_rx()
    return dict(command=command, bit_period_units=bit_period_units,
                start_phase_ps=start_phase_ps, end_guard_clocks=end_guard_clocks, **observed)


@cocotb.test()
async def uart_timing_grid_baseline(dut):
    metrics_path = Path(os.environ["UART_BASELINE_METRICS"])
    setting = os.environ.get("UART_BASELINE_CONTRACT")
    contract_path = Path(setting) if setting else None
    if contract_path is not None and contract_path.resolve() == metrics_path.resolve():
        raise ValueError("metrics path must not overwrite the contract")
    report = {"suite": "uart_timing_grid_baseline", "status": "incomplete",
              "contract_sha256": None, "contract_satisfied": None,
              "program_loads": 0, "restarts": 0, "frame_count": 0,
              "cases": [], "rows": [], "core_period_ps": CORE_PS,
              "bit_period_unit_ps": BIT_UNIT_PS}
    metrics_path.parent.mkdir(parents=True, exist_ok=True)

    def save_report():
        metrics_path.write_text(json.dumps(report, separators=(",", ":")) + "\n")

    save_report()
    try:
        if contract_path is None:
            raise ValueError("UART_BASELINE_CONTRACT is required")
        contract = json.loads(contract_path.read_text())
        commands, periods, guard = validate_contract(contract)
        report["contract_sha256"] = canonical_digest(contract)
        report["expected_frames"] = sum(len(phase_representatives(period)) * len(commands)
                                        for period in periods)
        pins = Pins(dut)
        pins.set_external(15, 1)
        await pins.reset()
        await pins.load(contract["program"])
        report["program_loads"] = 1
        for period in periods:
            phases = phase_representatives(period)
            row = {"bit_period_units": period, "cases": 0, "passed": True,
                   "failed_cases_by_requirement": dict(data=0, completion=0, ownership=0)}
            report["rows"].append(row)
            for command in commands:
                for phase in phases:
                    observed = await _measure_frame(pins, command, period, phase, guard)
                    report["restarts"] += 1
                    report["frame_count"] += 1
                    report["cases"].append(observed)
                    row["cases"] += 1
                    verdict = assess(observed, command)
                    for requirement, passed in verdict.items():
                        row["failed_cases_by_requirement"][requirement] += not passed
                    row["passed"] &= all(verdict.values())
                    if not all(verdict.values()) and "first_counterexample" not in report:
                        report["first_counterexample"] = dict(
                            **observed, violated=[key for key, passed in verdict.items() if not passed])
                    if report["frame_count"] % 256 == 0:
                        save_report()
            save_report()
            dut._log.info("UART RTL baseline period %d: %d frames, contract %s",
                          period, row["cases"], "satisfied" if row["passed"] else "violated")
        assert report["frame_count"] == report["expected_frames"]
        assert len(report["cases"]) == report["frame_count"]
        report["contract_satisfied"] = all(row["passed"] for row in report["rows"])
        report["status"] = "passed"
        save_report()
    except BaseException as error:
        report["exception"] = type(error).__name__ + ": " + str(error)
        save_report()
        raise
