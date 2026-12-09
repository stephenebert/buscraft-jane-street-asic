"""Ordinary pin-level SPI assertions, independent of ISA timing analysis.

Main cases collect verdicts without expected results. Controls must reproduce
their declared failures. A passing test means complete, checked observations;
it does not mean every main case satisfies the receiver requirements.
"""

import json
import os
from pathlib import Path

import cocotb

from test_spi_timing_contract import _replay

UNIT_PS = 3125
REQUIREMENTS = {"response", "capture", "drive", "completion", "setup", "hold"}


def validate_case(case):
    fields = {"id", "program", "command", "high_clocks", "low_clocks", "phase_units",
              "required_setup_ps", "required_hold_ps", "kind"}
    assert case["kind"] in ("main", "control")
    assert set(case) == fields | ({"expected_failures"} if case["kind"] == "control" else set())
    assert isinstance(case["id"], str) and case["id"]
    assert isinstance(case["program"], list) and 0 < len(case["program"]) <= 64
    assert all(type(word) is int and 0 <= word <= 65535 for word in case["program"])
    for field, minimum, maximum in (("command", 0, 255), ("phase_units", 0, 15),
                                    ("high_clocks", 1, 4096), ("low_clocks", 1, 4096)):
        assert type(case[field]) is int and minimum <= case[field] <= maximum
    for field in ("required_setup_ps", "required_hold_ps"):
        assert type(case[field]) is int and case[field] >= 0
    if case["kind"] == "control":
        failures = case["expected_failures"]
        assert isinstance(failures, list) and all(isinstance(x, str) for x in failures)
        assert len(failures) == len(set(failures)) and set(failures) <= REQUIREMENTS


def assess(case, raw):
    samples = raw["response_sample_units"]
    transitions = [event["time_units"] for event in raw["miso_transitions"]]
    end = raw["observation_end_units"]
    assert len(samples) == 8 and samples == sorted(set(samples))
    assert transitions and transitions == sorted(set(transitions))
    assert all(type(t) is int and 0 <= t <= end for t in samples + transitions)
    setup_ps, hold_ps, censored = [], [], []
    for sample in samples:
        previous = max(t for t in transitions if t <= sample)
        following = next((t for t in transitions if t > sample), None)
        setup_ps.append((sample - previous) * UNIT_PS)
        hold_ps.append(((end if following is None else following) - sample) * UNIT_PS)
        censored.append(following is None)
    assert setup_ps == [value * UNIT_PS for value in raw["setup_units"]]
    assert hold_ps == [value * UNIT_PS for value in raw["hold_units"]]
    assert censored == raw["hold_lower_bound"]
    assert all(not bound or duration >= case["required_hold_ps"]
               for duration, bound in zip(hold_ps, censored)), "Insufficient hold observation window"
    requirements = dict(response=raw["response"] == case["command"],
                        capture=raw["command_readback"] == case["command"],
                        drive=all(raw["response_enabled"]) and raw["ownership_ok"] and raw["released"],
                        completion=raw["paused"] and not raw["fault"],
                        setup=min(setup_ps) >= case["required_setup_ps"],
                        hold=min(hold_ps) >= case["required_hold_ps"])
    return dict(**raw, kind=case["kind"], required_setup_ps=case["required_setup_ps"],
                required_hold_ps=case["required_hold_ps"], setup_ps=setup_ps, hold_ps=hold_ps,
                requirements=requirements,
                failed_requirements=[name for name, passed in requirements.items() if not passed])


@cocotb.test()
async def spi_datasheet_peer(dut):
    document = json.loads(Path(os.environ["SPI_DATASHEET_CASES"]).read_text())
    output = Path(os.environ["SPI_DATASHEET_METRICS"])
    report = dict(suite="spi_datasheet_peer", status="incomplete", core_period_ps=50000,
                  unit_ps=UNIT_PS, cases=[], control_mismatches=[])
    output.parent.mkdir(parents=True, exist_ok=True)

    def save():
        output.write_text(json.dumps(report, indent=2) + "\n")

    save()
    try:
        assert set(document) == {"cases"} and isinstance(document["cases"], list) and document["cases"]
        cases = document["cases"]
        for case in cases:
            validate_case(case)
        assert len({case["id"] for case in cases}) == len(cases), "Duplicate case ids"
        for index, case in enumerate(cases, 1):
            observed = assess(case, await _replay(dut, case))
            report["cases"].append(observed)
            if case["kind"] == "control" and set(observed["failed_requirements"]) != set(case["expected_failures"]):
                report["control_mismatches"].append(dict(id=case["id"], expected=case["expected_failures"],
                                                         actual=observed["failed_requirements"]))
            if index % 64 == 0:
                save()
        report["status"] = "failed" if report["control_mismatches"] else "passed"
        save()
        assert not report["control_mismatches"], report["control_mismatches"]
    except BaseException as error:
        report.update(status="failed", exception=f"{type(error).__name__}: {error}")
        save()
        raise
