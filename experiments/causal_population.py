"""Two causal models of active participants with filter thresholds 1..N.

Pins are (SCL, SDA). External levels are open-drain intents: 1 releases, 0
pulls low. Callback drives use 1 for pull-low. Initial bus and filters are high,
and all participants release both pins. ``step(state, old, new)`` returns a new
immutable state and two drive bits; callbacks must not mutate existing states.

Each integer tick expires filters, batches both pins per participant, executes
callbacks, commits drive commands issued ``output_latency`` ticks earlier, then
resolves the bus with that tick's external intent. Latency zero is supported and
explicit; latency is never hidden in filter thresholds. Raw feedback starts new
filter deadlines. Width exactly theta passes. One tick has one atomic bus
resolution, so this models neither sub-tick edges nor analog electrical effects.

Only filter events run callbacks. Independent device timers, repeated threshold
values, and different thresholds on the two pins are outside this experiment.
Snapshot capture costs O(N) per tick and must be disabled for work benchmarks.
Work counters report the named algorithm operations, not Python instructions or
callback cost. Target histories and counters are diagnostic software state, not
a proposed finite hardware register allocation.
"""

from dataclasses import dataclass, replace
from typing import NamedTuple


class Frame(NamedTuple):
    tick: int
    raw: tuple
    filtered: tuple
    states: tuple
    commands: tuple
    drives: tuple


def _inputs(external, maximum, output_latency):
    if type(maximum) is not int or maximum < 1:
        raise ValueError("maximum must be a positive integer")
    if type(output_latency) is not int or output_latency < 0:
        raise ValueError("output_latency must be a nonnegative integer")
    levels = tuple(tuple(pins) for pins in external)
    if not levels or any(len(p) != 2 or any(type(v) is not int or v not in (0, 1)
                                          for v in p) for p in levels):
        raise ValueError("external must contain nonempty pairs of integer bits")
    return levels


def _drive(value):
    bits = tuple(value)
    if len(bits) != 2 or any(v not in (0, 1) for v in bits):
        raise ValueError("callback drives must contain two bits")
    return tuple(map(int, bits))


def _frame(tick, raw, filtered, states, commands, drives):
    return Frame(tick, tuple(raw), tuple(map(tuple, filtered)), tuple(states),
                 tuple(commands), tuple(drives))


def reference(external, maximum, step, initial=lambda _: (), output_latency=1,
              capture=True):
    """Independent bank of pending deadlines and per-participant drive queues."""
    levels = _inputs(external, maximum, output_latency)
    filtered = [[1, 1] for _ in range(maximum)]
    pending = [[None, None] for _ in range(maximum)]
    states = [initial(i + 1) for i in range(maximum)]
    commands = [(0, 0)] * maximum
    drives = [(0, 0)] * maximum
    queues = [[] for _ in range(maximum)]
    raw, frames, updates = (1, 1), [], []
    stats = dict(filter_checks=0, raw_schedule_checks=0, drive_checks=0,
                 decoder_calls=0, command_commits=0, raw_edges=0)
    for tick, ext in enumerate(levels):
        count = 0
        for i in range(maximum):
            old = tuple(filtered[i])
            for wire in range(2):
                stats["filter_checks"] += 1
                event = pending[i][wire]
                if event is not None and event[0] == tick:
                    filtered[i][wire] = event[1]
                    pending[i][wire] = None
            new = tuple(filtered[i])
            if old != new:
                count += 1
                states[i], drive = step(states[i], old, new)
                drive = _drive(drive)
                if drive != commands[i]:
                    commands[i] = drive
                    queues[i].append((tick + output_latency, drive))
        for i in range(maximum):
            stats["drive_checks"] += 1
            if queues[i] and queues[i][0][0] == tick:
                drives[i] = queues[i].pop(0)[1]
                stats["command_commits"] += 1
        resolved = tuple(int(ext[w] and not any(d[w] for d in drives))
                         for w in range(2))
        for wire in range(2):
            if resolved[wire] != raw[wire]:
                stats["raw_edges"] += 1
                for i in range(maximum):
                    stats["raw_schedule_checks"] += 1
                    pending[i][wire] = (
                        (tick + i + 1, resolved[wire])
                        if resolved[wire] != filtered[i][wire] else None)
        raw = resolved
        updates.append(count)
        stats["decoder_calls"] += count
        if capture:
            frames.append(_frame(tick, raw, filtered, states, commands, drives))
    return dict(frames=tuple(frames), final=_frame(
        tick, raw, filtered, states, commands, drives), stats=stats,
        updates_per_tick=tuple(updates))


def indexed(external, maximum, step, initial=lambda _: (), output_latency=1,
            capture=True):
    """Raw-edge ages directly select contexts, without individual filter timers."""
    levels = _inputs(external, maximum, output_latency)
    ages = [maximum + 1, maximum + 1]
    filtered = [[1, 1] for _ in range(maximum)]
    states = [initial(i + 1) for i in range(maximum)]
    commands = [(0, 0)] * maximum
    drives = [(0, 0)] * maximum
    low_count, queue = [0, 0], {}
    raw, frames, updates = (1, 1), [], []
    stats = dict(age_checks=0, candidate_visits=0, decoder_calls=0,
                 command_commits=0, raw_edges=0, peak_context_visits=0)
    for tick, ext in enumerate(levels):
        due = {}
        for wire in range(2):
            stats["age_checks"] += 1
            ages[wire] = min(maximum + 1, ages[wire] + 1)
            if ages[wire] <= maximum:
                due.setdefault(ages[wire] - 1, []).append(wire)
        stats["candidate_visits"] += len(due)
        stats["peak_context_visits"] = max(stats["peak_context_visits"], len(due))
        count = 0
        for i, wires in due.items():
            old = tuple(filtered[i])
            for wire in wires:
                filtered[i][wire] = raw[wire]
            new = tuple(filtered[i])
            if new != old:
                count += 1
                states[i], drive = step(states[i], old, new)
                drive = _drive(drive)
                if drive != commands[i]:
                    commands[i] = drive
                    queue.setdefault(tick + output_latency, []).append((i, drive))
        for i, drive in queue.pop(tick, ()):
            for wire in range(2):
                low_count[wire] += drive[wire] - drives[i][wire]
            drives[i] = drive
            stats["command_commits"] += 1
        resolved = (int(ext[0] and low_count[0] == 0),
                    int(ext[1] and low_count[1] == 0))
        for wire in range(2):
            if resolved[wire] != raw[wire]:
                ages[wire] = 0
                stats["raw_edges"] += 1
        raw = resolved
        updates.append(count)
        stats["decoder_calls"] += count
        if capture:
            frames.append(_frame(tick, raw, filtered, states, commands, drives))
    return dict(frames=tuple(frames), final=_frame(
        tick, raw, filtered, states, commands, drives), stats=stats,
        updates_per_tick=tuple(updates))


@dataclass(frozen=True)
class Target:
    """Minimal write-only I2C target, ported from i2c_bus._Target."""
    address: int = 0x50
    phase: str = "idle"
    kind: str = "address"
    bits: int = 0
    value: int = 0
    selected: bool = False
    low: bool = False
    received: tuple = ()
    starts: int = 0
    stops: int = 0
    ack_assertions: int = 0
    ack_releases: int = 0


def target_step(state, old, new):
    """START/STOP require SCL high before and after the transition.

    This deliberately omits reads, clock stretching, arbitration, timeouts,
    analog effects, and application registers. ACK spans eighth to ninth fall.
    """
    if old[0] == new[0] == 1 and old[1] != new[1]:
        if new[1] == 0:
            state = replace(state, phase="receive", kind="address", bits=0,
                            value=0, selected=False, low=False, starts=state.starts + 1)
        else:
            state = replace(state, phase="idle", bits=0, value=0, low=False,
                            stops=state.stops + 1)
    elif old[0] == 0 and new[0] == 1:
        if state.phase == "receive":
            value, bits = (state.value << 1) | new[1], state.bits + 1
            state = replace(state, value=value, bits=bits)
            if bits == 8:
                selected = (value == (state.address << 1)
                            if state.kind == "address" else state.selected)
                state = replace(state, selected=selected,
                                phase="ack_pending" if selected else "ignore",
                                received=state.received + ((state.kind, value),))
        elif state.phase == "ack_low":
            state = replace(state, phase="ack_high")
    elif old[0] == 1 and new[0] == 0:
        if state.phase == "ack_pending":
            state = replace(state, phase="ack_low", low=True,
                            ack_assertions=state.ack_assertions + 1)
        elif state.phase == "ack_high":
            state = replace(state, phase="receive", kind="data", bits=0,
                            value=0, low=False, ack_releases=state.ack_releases + 1)
    return state, (0, int(state.low))


def write_waveform(address=0x50, data=(0x0A,), phase=80):
    """External controller intent for one write, including released ACK slots.

    This fixed controller does not react to ACK or stretch. Return its waveform
    and ACK sampling ticks. Choose phase longer than N plus output latency.
    """
    levels, ack_ticks = [], []

    def hold(scl, sda):
        levels.extend([(scl, sda)] * phase)

    hold(1, 1)
    hold(1, 0)
    hold(0, 0)
    for word in (address << 1,) + tuple(data):
        for shift in range(7, -1, -1):
            bit = (word >> shift) & 1
            hold(0, bit)
            hold(1, bit)
            hold(0, bit)
        hold(0, 1)
        ack_ticks.append(len(levels) + phase // 2)
        hold(1, 1)
        hold(0, 1)
    hold(0, 0)
    hold(1, 0)
    hold(1, 1)
    hold(1, 1)
    return levels, tuple(ack_ticks)
