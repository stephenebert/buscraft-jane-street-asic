# SPDX-License-Identifier: Apache-2.0
"""Small legal I2C action grammar for the frozen reduction development case.

Transform complete actions rather than deleting arbitrary waveform edges.
The separate raw-wire auditor does not import this module.
"""
import copy
import json

from experiments.robust_trigger.stimulus import Bus


def canonical(actions):
    if type(actions) is not list:
        raise ValueError("actions must be a list")
    result = copy.deepcopy(actions)
    for action in result:
        if type(action) is not dict or action.get("kind") not in ("read", "probe"):
            raise ValueError("unknown action")
        if type(action.get("address")) is not int or not 8 <= action["address"] <= 119:
            raise ValueError("use an ordinary 7-bit address")
        fields = {"kind", "address"}
        if action["kind"] == "read":
            fields |= {"pointer", "data"}
            if type(action.get("pointer")) is not int or not 0 <= action["pointer"] <= 255:
                raise ValueError("invalid register pointer")
            data = action.get("data")
            if type(data) is not list or data not in ([0], [0, 0]) or any(type(v) is not int for v in data):
                raise ValueError("this pilot uses one or two zero-valued data bytes")
        if set(action) != fields:
            raise ValueError("unexpected action fields")
    return result


def validate(actions, recipe):
    canonical(actions)
    if recipe != dict(id="mcp", address=32, pointer=14, data_byte=1,
                      fall_in_byte=3, output_pin=2, output_level=1):
        raise ValueError("outside the frozen recipe")


def key(actions):
    return json.dumps(canonical(actions), sort_keys=True, separators=(",", ":"))


def size(actions):
    actions = canonical(actions)
    return dict(clocked_bits=sum(9 if a["kind"] == "probe" else 9 * (3 + len(a["data"])) for a in actions),
                actions=len(actions), frames=sum(1 if a["kind"] == "probe" else 2 for a in actions))


def rank(actions):
    value = size(actions)
    return value["clocked_bits"], value["actions"]


def neighbors(actions):
    """Every declared single-operation reduction, deduplicated by history."""
    actions = canonical(actions)
    candidates = []
    for i in range(len(actions)):
        candidates.append((dict(kind="delete", index=i), actions[:i] + actions[i + 1:]))
    for i, action in enumerate(actions):
        if action["kind"] != "read":
            continue
        if len(action["data"]) == 2:
            reduced = copy.deepcopy(actions)
            reduced[i]["data"] = reduced[i]["data"][:-1]
            candidates.append((dict(kind="shorten", index=i), reduced))
        reduced = copy.deepcopy(actions)
        reduced[i] = dict(kind="probe", address=action["address"])
        candidates.append((dict(kind="probe", index=i), reduced))
    seen = set()
    for operation, reduced in candidates:
        identity = key(reduced)
        if identity not in seen:
            if not rank(reduced) < rank(actions):
                raise AssertionError("reduction did not decrease size")
            seen.add(identity)
            yield dict(operation=operation, actions=reduced)


def stimulus(actions, recipe, half_period_ps, phase_ps):
    validate(actions, recipe)
    if half_period_ps != 5_000_000 or phase_ps != 0:
        raise ValueError("outside the frozen cadence and phase")
    actions = canonical(actions)
    bus = Bus(half_period_ps, phase_ps)
    for i, action in enumerate(actions):
        if i:
            bus.wait(4 * bus.half)
        bus.start()
        if action["kind"] == "probe":
            bus.byte(action["address"] << 1, 1)
        else:
            bus.byte(action["address"] << 1)
            bus.byte(action["pointer"])
            bus.start()
            bus.byte(action["address"] << 1 | 1)
            for n, byte in enumerate(action["data"]):
                bus.byte(byte, int(n == len(action["data"]) - 1))
        bus.stop()
    bus.wait(10 * bus.half)
    return dict(spec=dict(id="witness", recipe=recipe["id"], half_period_ps=half_period_ps,
                          phase_ps=phase_ps), events=bus.events, duration_ps=bus.t)
