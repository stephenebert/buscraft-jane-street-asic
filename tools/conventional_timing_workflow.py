#!/usr/bin/env python3
"""Enumerate a timing contract and serialize every concrete representative.

This conventional comparator deliberately shares the instruction interpreter,
waveform models and phase reasoning. Requirements, row aggregation and export
are implemented here, without the candidate analyzer or bundle machinery.
It is not an independently reconstructed timing engine.
"""

import argparse
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.program_timing import ProgramMachine, UartCase, run_uart_case, uart_phase_cells
from tools.spi_timing_contract import TimingCase, run_case, phase_bounds


SPI_FIELDS = (
    "response", "command_readback", "setup_units", "hold_units",
    "response_sample_units", "response_enabled", "ownership_ok",
    "fault", "paused", "released",
)
UART_FIELDS = ("readback", "paused", "fault", "released", "ownership_ok")
SPI_REQUIREMENTS = ("response", "capture", "drive", "completion", "setup", "hold")
UART_REQUIREMENTS = ("data", "completion", "ownership")


def digest(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"),
                         allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _integer(value, minimum, maximum, label):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{label} must be an integer in [{minimum}, {maximum}]")


def _fields(value, expected, label):
    if type(value) is not dict or set(value) != set(expected):
        raise ValueError(f"{label} must contain exactly {sorted(expected)}")


def _axis(values, minimum, maximum, label):
    if type(values) is not list or not 1 <= len(values) <= 256:
        raise ValueError(f"{label} must list 1..256 explicit values")
    for value in values:
        _integer(value, minimum, maximum, label)
    if values != sorted(set(values)):
        raise ValueError(f"{label} must be strictly increasing")


def _validate_contract(contract):
    _fields(contract, ("schema_version", "name", "protocol", "program",
                       "commands", "timing", "model"), "contract")
    _integer(contract["schema_version"], 1, 1, "schema_version")
    if type(contract["name"]) is not str or not contract["name"]:
        raise ValueError("name must be a nonempty string")
    if contract["protocol"] not in ("spi_echo", "uart_rx"):
        raise ValueError("unsupported protocol")
    if contract["model"] != "ideal_two_stage_common_phase":
        raise ValueError("unsupported model")

    words = contract["program"]
    if type(words) is not list or not 1 <= len(words) <= 64:
        raise ValueError("program must list 1..64 instruction words")
    for word in words:
        _integer(word, 0, 65535, "instruction word")
    # The permitted shared interpreter rejects reserved ISA encodings.
    ProgramMachine(words)

    supplied = contract["commands"]
    if supplied == "all":
        commands = list(range(256))
    else:
        if type(supplied) is not list or not 1 <= len(supplied) <= 256:
            raise ValueError("commands must be 'all' or a nonempty byte list")
        for value in supplied:
            _integer(value, 0, 255, "command")
        if len(set(supplied)) != len(supplied):
            raise ValueError("commands must be unique")
        commands = list(supplied)

    timing = contract["timing"]
    if contract["protocol"] == "spi_echo":
        _fields(timing, ("high_clocks", "low_clocks", "setup_clocks", "hold_clocks"),
                "SPI timing")
        for name in ("high_clocks", "low_clocks"):
            _axis(timing[name], 1, 256, name)
        if len(timing["high_clocks"]) * len(timing["low_clocks"]) > 256:
            raise ValueError("SPI timing may contain at most 256 width pairs")
        for name in ("setup_clocks", "hold_clocks"):
            _integer(timing[name], 1, 64, name)
    else:
        _fields(timing, ("bit_period_units", "end_guard_clocks"), "UART timing")
        _axis(timing["bit_period_units"], 16, 4096, "bit_period_units")
        _integer(timing["end_guard_clocks"], 0, 1024, "end_guard_clocks")
    return commands


def _spi_verdict(observed, command, setup, hold):
    return {
        "response": observed["response"] == command,
        "capture": observed["command_readback"] == command,
        "drive": (all(observed["response_enabled"]) and observed["ownership_ok"]
                  and observed["released"]),
        "completion": observed["paused"] and not observed["fault"],
        "setup": all(duration >= setup for duration in observed["setup_units"]),
        "hold": all(duration >= hold for duration in observed["hold_units"]),
    }


def _uart_verdict(observed, command):
    return {
        "data": observed["readback"] == command,
        "completion": observed["paused"] and not observed["fault"],
        "ownership": observed["released"] and observed["ownership_ok"],
    }


def _case(words, identity, observed, verdict, fields, extra=None):
    entry = {
        "id": digest(identity)[:24],
        "reason": "passing_control" if all(verdict.values()) else "counterexample",
        "program": list(words),
        **identity,
        "expected": {name: observed[name] for name in fields},
    }
    if extra:
        entry.update(extra)
    return entry


def _spi_rows(contract, commands):
    words, timing = contract["program"], contract["timing"]
    setup, hold = timing["setup_clocks"] * 16, timing["hold_clocks"] * 16
    rows, cases = [], []
    for high in timing["high_clocks"]:
        for low in timing["low_clocks"]:
            failures = {name: 0 for name in SPI_REQUIREMENTS}
            setup_limits, hold_limits = [], []
            count = 0
            for command in commands:
                for phase in (0, 8):
                    stimulus = TimingCase(command, high, low, phase)
                    observed = run_case(
                        words, stimulus,
                        machine_type=lambda program: ProgramMachine(program, initial_inputs=10),
                    )
                    concrete = _spi_verdict(observed, command, setup, hold)
                    setup_bound, hold_bound = phase_bounds(observed, phase)
                    bounded = dict(concrete)
                    bounded["setup"] = setup_bound >= setup
                    bounded["hold"] = hold_bound >= hold
                    # Whole-clock limits make each failing affine bound
                    # concrete at the enumerated midpoint. Fail closed if
                    # that assumption ceases to hold for either requirement.
                    for name in ("setup", "hold"):
                        if not bounded[name] and concrete[name]:
                            raise ValueError(f"{name} bound lacks a concrete representative failure")
                    for name in failures:
                        failures[name] += int(not bounded[name])
                    setup_limits.append(setup_bound)
                    hold_limits.append(hold_bound)
                    count += 1
                    cases.append(_case(
                        words, asdict(stimulus), observed, concrete, SPI_FIELDS,
                        {"required_setup_units": setup, "required_hold_units": hold},
                    ))
            rows.append({
                "high_clocks": high,
                "low_clocks": low,
                "cases": count,
                "passed": not any(failures.values()),
                "failed_cases_by_requirement": failures,
                "setup_infimum_units": min(setup_limits),
                "hold_infimum_units": min(hold_limits),
            })
    return rows, cases


def _uart_rows(contract, commands):
    words, timing = contract["program"], contract["timing"]
    rows, cases = [], []
    for period in timing["bit_period_units"]:
        cells = uart_phase_cells(period)
        failures = {name: 0 for name in UART_REQUIREMENTS}
        count = 0
        for command in commands:
            for cell in cells:
                stimulus = UartCase(command, period, cell["representative_ps"],
                                    timing["end_guard_clocks"])
                observed = run_uart_case(words, stimulus)
                verdict = _uart_verdict(observed, command)
                for name in failures:
                    failures[name] += int(not verdict[name])
                count += 1
                cases.append(_case(words, asdict(stimulus), observed, verdict, UART_FIELDS))
        rows.append({
            "bit_period_units": period,
            "bit_period_clocks": period / 16,
            "phase_cells": len(cells),
            "cases": count,
            "passed": not any(failures.values()),
            "failed_cases_by_requirement": failures,
        })
    return rows, cases


def produce(contract):
    """Return all rows and all cases, without running any RTL simulation."""
    commands = _validate_contract(contract)
    # Own the serialized input rather than retain mutable caller references.
    contract = json.loads(json.dumps(contract, allow_nan=False))
    rows, cases = (_spi_rows(contract, commands) if contract["protocol"] == "spi_echo"
                   else _uart_rows(contract, commands))
    if len({case["id"] for case in cases}) != len(cases):
        raise ValueError("enumerated case identities are not unique")
    if sum(row["cases"] for row in rows) != len(cases):
        raise ValueError("export does not contain every enumerated case")
    return {
        "schema_version": 1,
        "protocol": contract["protocol"],
        "contract": contract,
        "contract_sha256": digest(contract),
        "program_sha256": digest(contract["program"]),
        "rows": rows,
        "cases": cases,
        "cases_sha256": digest(cases),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contract", type=Path, required=True,
                        help="JSON file containing one exact timing contract")
    parser.add_argument("--output", type=Path, required=True,
                        help="new JSON artifact; existing files are never overwritten")
    args = parser.parse_args()
    try:
        if args.output.exists():
            raise FileExistsError(f"output already exists: {args.output}")
        contract = json.loads(args.contract.read_text(encoding="utf-8"))
        artifact = produce(contract)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as handle:
            json.dump(artifact, handle, indent=2, allow_nan=False)
            handle.write("\n")
    except (OSError, ValueError, TypeError) as error:
        print(f"conventional timing workflow: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
