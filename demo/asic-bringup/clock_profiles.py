# SPDX-License-Identifier: Apache-2.0
"""Explicit controller timing contracts; imports perform no I/O.

This file is shared with the Linux host and copied beside continuous.py on
MicroPython. The experimental profile is not board or silicon qualification.
"""
DEFAULT = "supported-20mhz-v1"
EXPERIMENTAL = "experimental-40mhz-v1"
SIMULATION = "simulated-50mhz-v1"
NAMES = (DEFAULT, EXPERIMENTAL, SIMULATION)
WATCHDOG_CLOCKS = 4095 * 256


def profile(name=DEFAULT):
    if type(name) is not str or name not in NAMES:
        raise ValueError("unknown explicit clock profile")
    if name == SIMULATION:
        frequency, active_limit = 50_000_000, 19_000
    elif name == EXPERIMENTAL:
        frequency, active_limit = 40_000_000, 24_000
    else:
        frequency, active_limit = 20_000_000, 50_000
    return {"clock_profile": name, "frequency_hz": frequency,
            "active_limit_us": active_limit,
            "clocks_per_us": frequency // 1_000_000,
            "core_period_ns": 1_000_000_000 // frequency,
            "watchdog_us": WATCHDOG_CLOCKS * 1_000_000 // frequency,
            "peer_uart_period_clocks": 128 * frequency // 20_000_000}


def identity(name=DEFAULT):
    selected = profile(name)
    return {key: selected[key] for key in ("clock_profile", "frequency_hz", "active_limit_us")}


def validate_identity(receipt, name=DEFAULT, allow_legacy=False):
    selected = identity(name)
    if not isinstance(receipt, dict):
        raise ValueError("clock profile receipt must be an object")
    for key, value in selected.items():
        if allow_legacy and name == DEFAULT and key != "frequency_hz" and key not in receipt:
            continue
        if type(receipt.get(key)) is not type(value) or receipt[key] != value:
            raise ValueError("clock profile identity mismatch: " + key)
    return selected


def clock_sleep_us(clocks, name=DEFAULT):
    if type(clocks) is not int or clocks < 0:
        raise ValueError("clocks must be a nonnegative integer")
    per_us = profile(name)["clocks_per_us"]
    return max(2, (clocks + per_us - 1) // per_us)
