# SPDX-License-Identifier: Apache-2.0
"""The declared recipe preflight traffic; no expected DUT outcome is supplied.

These are ideal resolved wire levels, not an analog bus or native driver.
The independent observer reconstructs frames and event windows from raw pins.
"""
import itertools

from experiments.robust_trigger.stimulus import Bus, generate as robust_stimulus

PREFIXES = ("none", "other_address", "other_register", "address_nack",
            "pointer_nack", "partial_stop", "restart_other_address")
HALF_PERIODS = (5_000_000, 1_300_000)
PHASES = (0, 25_000, 37_500)
LIFETIME = ("short_idle", "short_unrelated_stop", "short_target_stop",
            "short_unrelated_restart", "short_target_restart", "full_target")


def lifetime(spec, recipe):
    """Terminate a one-byte read by NACK before optional subsequent traffic.

The same trace family applies to both byte selections: a byte-0 trigger may
correctly fire during the first read, whereas byte 1 must await another read.
That distinction belongs to the independent oracle, not this generator.
    """
    half = spec["half_period_ps"]
    bus = Bus(half, spec["phase_ps"])
    address, pointer = recipe["address"], recipe["pointer"]
    condition = spec["condition"]
    if condition not in LIFETIME:
        raise ValueError("Unknown lifetime condition")
    if condition == "full_target":
        bus.read(address, pointer, [0, 0])
    else:
        bus.start()
        bus.byte(address << 1)
        bus.byte(pointer)
        bus.start()
        bus.byte(address << 1 | 1)
        bus.byte(0, 1)
        if not condition.endswith("restart"):
            bus.stop()
            if condition != "short_idle":
                bus.wait(4 * half)
        if condition != "short_idle":
            following_address = address ^ 2 if "unrelated" in condition else address
            bus.read(following_address, pointer, [0, 0])
    bus.wait(10 * half)
    return dict(spec=spec, events=bus.events, duration_ps=bus.t)


def generate(recipe):
    """Return the complete 84 recognition + 36 transaction lifetime cases."""
    output = []
    for prefix, present, half, phase in itertools.product(PREFIXES, (False, True), HALF_PERIODS, PHASES):
        spec = dict(id=f"robust-{prefix}-target{int(present)}-h{half}-p{phase}",
                    family="robust", prefix=prefix, target_present=present,
                    recipe="user", half_period_ps=half, phase_ps=phase)
        output.append(robust_stimulus(spec, recipe))
    for condition, half, phase in itertools.product(LIFETIME, HALF_PERIODS, PHASES):
        spec = dict(id=f"lifetime-{condition}-h{half}-p{phase}", family="lifetime",
                    condition=condition, recipe="user", half_period_ps=half, phase_ps=phase)
        output.append(lifetime(spec, recipe))
    if len(output) != 120 or len({case["spec"]["id"] for case in output}) != 120:
        raise RuntimeError("Preflight family size changed")
    return output
