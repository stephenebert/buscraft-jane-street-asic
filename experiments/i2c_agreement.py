"""Passive I2C receiver-family experiment, not a physical receiver model.

Python 3.9+, standard library only. Common integer inertial threshold on SCL
and SDA, known stable initial idle, and final levels held for maximum ticks.
"""

from typing import NamedTuple


IDLE = (1, 1)


class State(NamedTuple):
    pins: tuple = IDLE
    active: bool = False
    bits: int = 0
    value: int = 0


def advance(state, pins):
    """Decode START/repeated START, bytes, ACK bits, and STOP.

    A simultaneous SCL/SDA change is a digital test convention: START/STOP
    requires SCL high before AND after the change; rising SCL samples new SDA.
    This does not claim a physical device resolves setup/hold violations so.
    ACK value is the sampled bit: 0 means ACK, 1 means NACK.
    """
    if state.pins[0] and pins[0] and state.pins[1] != pins[1]:
        if not pins[1]:
            return State(pins, True), ("restart" if state.active else "start", None)
        return State(pins), ("stop", None)
    if state.active and not state.pins[0] and pins[0]:
        if state.bits == 8:
            return State(pins, True), ("ack", pins[1])
        value = state.value * 2 + pins[1]
        if state.bits == 7:
            return State(pins, True, 8), ("byte", value)
        return State(pins, True, state.bits + 1, value), None
    return state._replace(pins=pins), None


def validate(changes, maximum):
    if type(maximum) is not int or maximum < 1:
        raise ValueError("maximum must be a positive integer")
    previous = -1
    for tick, pins in changes:
        if type(tick) is not int or tick <= previous:
            raise ValueError("ticks must be nonnegative and strictly increasing")
        if len(pins) != 2 or any(type(v) is not int or v not in (0, 1) for v in pins):
            raise ValueError("pins must be two integer binary levels")
        previous = tick


def transitions(changes, maximum):
    """Offline classification shared by BOTH measured host algorithms.

    It uses the captured future, not a causal live output path. A streaming
    realization would need at least maximum ticks of observation delay.
    """
    validate(changes, maximum)
    wires = [[], []]
    previous = IDLE
    for tick, pins in changes:
        for wire, level in enumerate(pins):
            if previous[wire] != level:
                wires[wire].append((tick, level))
        previous = pins
    batches = {}
    for wire, events in enumerate(wires):
        for i, (tick, level) in enumerate(events):
            dwell = maximum if i + 1 == len(events) else min(maximum, events[i + 1][0] - tick)
            batches.setdefault(tick, []).append((wire, level, dwell))
    return sorted(batches.items())


def mask(low, high):
    return ((1 << (high - low + 1)) - 1) << (low - 1)


def semantic(state, output):
    return state.active, state.bits, state.value, output


def append_group(groups, low, high, state):
    if groups and groups[-1][1] + 1 == low and groups[-1][2] == state:
        groups[-1] = (groups[-1][0], high, state)
    else:
        groups.append((low, high, state))


def analyze(changes, maximum, method="grouped", capacity=None, snapshots=False, thresholds=None):
    """Equivalent-output interval implementation and normalized explicit bank.

    The bank gets the same timing reduction and preprocessed dwell information.
    Both retain receipts as (tick, threshold_bitmask, kind, value), including
    observations emitted before states reconverge. Neither is optimized C/RTL.
    """
    if method not in ("grouped", "bank"):
        raise ValueError("unknown method")
    if capacity is not None and (type(capacity) is not int or capacity < 1):
        raise ValueError("capacity must be a positive integer")
    validate(changes, maximum)
    if thresholds is None:
        thresholds = tuple(range(1, maximum + 1))
    elif method != "bank" or not thresholds or any(
        type(t) is not int or not 1 <= t <= maximum for t in thresholds
    ) or list(thresholds) != sorted(set(thresholds)):
        raise ValueError("selected thresholds require a sorted unique bank subset")
    groups = [(1, maximum, State())]
    states = [State() for _ in thresholds] if method == "bank" else None
    if method == "bank":
        groups = []
        for theta in thresholds:
            append_group(groups, theta, theta, State())
    receipts, history = [], []
    peak, visits, first_split = 1, 0, None
    batches = transitions(changes, maximum)
    for tick, events in batches:
        updated, observations, emitted = [], [], {}
        if method == "bank":
            # A flat loop avoids imposing interval split/sort overhead on the
            # baseline. It gets exactly the same normalized dwell information.
            for index, (theta, state) in enumerate(zip(thresholds, states)):
                pins = list(state.pins)
                for wire, level, dwell in events:
                    if theta <= dwell:
                        pins[wire] = level
                next_state, output = advance(state, tuple(pins))
                visits += 1
                observations.append((theta, theta, next_state, output))
                if output is not None:
                    emitted[output] = emitted.get(output, 0) | mask(theta, theta)
                append_group(updated, theta, theta, next_state)
                states[index] = next_state
            regions = []
        else:
            regions = groups
        for low, high, state in regions:
            cuts = {low, high + 1}
            for wire, level, dwell in events:
                if level != state.pins[wire] and low <= dwell < high:
                    cuts.add(dwell + 1)
            bounds = sorted(cuts)
            for start, end in zip(bounds, bounds[1:]):
                visits += 1
                pins = list(state.pins)
                for wire, level, dwell in events:
                    if start <= dwell:
                        pins[wire] = level
                next_state, output = advance(state, tuple(pins))
                observations.append((start, end - 1, next_state, output))
                if output is not None:
                    emitted[output] = emitted.get(output, 0) | mask(start, end - 1)
                append_group(updated, start, end - 1, next_state)
        groups = updated
        peak = max(peak, len(groups))
        for (kind, value), members in sorted(emitted.items()):
            receipts.append((tick, members, kind, value))
        if first_split is None and len({semantic(s, out) for _, _, s, out in observations}) > 1:
            regions = []
            for low, high, state, output in observations:
                entry = {"thresholds": [low, high], "active": state.active,
                         "bits": state.bits, "value": state.value, "output": output}
                if regions and regions[-1]["thresholds"][1] + 1 == low and all(
                    regions[-1][key] == entry[key] for key in ("active", "bits", "value", "output")
                ):
                    regions[-1]["thresholds"][1] = high
                else:
                    regions.append(entry)
            first_split = {"normalized_tick": tick, "earliest_observation_tick": tick + maximum,
                           "raw_events": events, "regions": regions}
        if capacity is not None and len(groups) > capacity:
            return {"status": "inconclusive", "overflow_tick": tick,
                    "peak_groups": peak, "capacity": capacity}
        if snapshots:
            history.append((tick, list(groups)))
    return {"status": "complete", "groups": groups, "events": receipts,
            "first_split": first_split, "peak_groups": peak,
            "state_visits": visits, "raw_batches": len(batches), "snapshots": history}


def signature(result):
    """All required observable results, independent of the execution method."""
    return result["status"], result["groups"], result["events"], result["first_split"]


class Trace:
    def __init__(self):
        self.tick = 0
        self.pins = list(IDLE)
        self.changes = []

    def set(self, scl=None, sda=None, hold=1):
        pins = (self.pins[0] if scl is None else scl, self.pins[1] if sda is None else sda)
        if pins != tuple(self.pins):
            self.changes.append((self.tick, pins))
            self.pins = list(pins)
        self.tick += hold

    def start(self, hold):
        self.set(sda=0, hold=hold)
        self.set(scl=0, hold=hold)

    def byte(self, value, hold, ack=0, glitch=None):
        for bit in range(7, -1, -1):
            self.set(sda=(value >> bit) & 1, hold=hold)
            self.set(scl=1, hold=hold)
            self.set(scl=0, hold=hold)
            if glitch is not None and bit == 4:
                self.set(scl=1, hold=glitch)
                self.set(scl=0, hold=hold)
        self.set(sda=ack, hold=hold)
        self.set(scl=1, hold=hold)
        self.set(scl=0, hold=hold)

    def stop(self, hold):
        self.set(sda=0, hold=hold)
        self.set(scl=1, hold=hold)
        self.set(sda=1, hold=hold)


def write_trace(maximum, frames=8, glitch=False):
    """Externally specified passive waveform; not an interactive bus model."""
    trace = Trace()
    hold = 125  # 1.25 us at the report's assumed 10 ns/tick, independent of N.
    for frame in range(frames):
        trace.start(hold)
        trace.byte(0xA0, hold)
        for i in range(8):
            trace.byte((frame * 37 + i * 53) & 255, hold,
                       glitch=6 if glitch and i == 3 else None)
        trace.stop(hold)
    return trace.changes, trace.tick + maximum


def fragmentation_trace(maximum, repeats=8, random_widths=False):
    import random
    rng = random.Random(1701)
    trace = Trace()
    hold = maximum + 2
    for _ in range(repeats):
        trace.start(hold)
        for width in range(1, maximum + 1):
            trace.set(scl=1, hold=rng.randint(1, maximum) if random_widths else width)
            trace.set(scl=0, hold=hold)
        trace.stop(hold)
    return trace.changes, trace.tick + maximum
