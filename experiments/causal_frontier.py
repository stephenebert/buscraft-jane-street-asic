"""Causal interval experiment with a common fixed output transport delay.

One region [low, high] has a uniform base context and at most two provisional
transitions at anchor + theta. A context contains protocol state, filtered pins,
and pull-low intents. Both pending wires at the same anchor form one transition.
All theta values are consecutive integers 1..N and share the same initial state.

For a pull-low phase [a+theta, b+theta), its union across a region is exactly
[a+low, b+high). Integer anchors a < b ensure adjacent theta intervals touch.
Only these support endpoints need command scheduling. Since OR and a common
transport delay commute, only aggregate command changes enter the output delay
queue. Those committed changes survive cancellation of future speculative plans.
A real raw-pin transition
first materializes the current moving frontiers, then cancels/rebuilds pending
plans from committed state. Thus canceled speculative predecessors cannot leak
into a still-pending successor on the other wire. No future input is consulted.

The worst case is N regions. There is no area, cycle, or novelty claim here.
Callbacks must be pure and have no independent timers. Work counters exclude
snapshot expansion and callback internals. Capture expands N contexts for tests;
capture=False expands them only once for the final result.
"""

from collections import deque
from typing import NamedTuple

from causal_population import Frame


class Context(NamedTuple):
    state: object
    pins: tuple
    drive: tuple


class Region(NamedTuple):
    low: int
    high: int
    base: Context
    plan: tuple


def _at(region, theta, tick):
    context = region.base
    for anchor, successor in region.plan:
        if anchor + theta <= tick:
            context = successor
    return context


def _materialize(regions, tick, stats):
    result = []
    for region in regions:
        stats["region_visits"] += 1
        cuts = {region.low, region.high + 1}
        for anchor, _ in region.plan:
            cut = tick - anchor + 1
            if region.low < cut <= region.high:
                cuts.add(cut)
        cuts = sorted(cuts)
        for low, end in zip(cuts, cuts[1:]):
            context = _at(region, low, tick)
            if result and result[-1].high + 1 == low and result[-1].base == context:
                result[-1] = Region(result[-1].low, end - 1, context, ())
            else:
                result.append(Region(low, end - 1, context, ()))
                stats["regions_created"] += 1
    stats["peak_regions"] = max(stats["peak_regions"], len(result))
    return result


def _plan(regions, tick, raw, anchors, step, stats):
    result = []
    for region in regions:
        stats["region_visits"] += 1
        pending = {}
        for wire in range(2):
            if region.base.pins[wire] != raw[wire]:
                anchor = anchors[wire]
                assert anchor is not None and anchor + region.low > tick
                pending.setdefault(anchor, []).append(wire)
        context, plan = region.base, []
        for anchor, wires in sorted(pending.items()):
            pins = list(context.pins)
            for wire in wires:
                pins[wire] = raw[wire]
            pins = tuple(pins)
            state, drive = step(context.state, context.pins, pins)
            drive = tuple(drive)
            if len(drive) != 2 or any(v not in (0, 1) for v in drive):
                raise ValueError("callback drives must contain two bits")
            context = Context(state, pins, tuple(map(int, drive)))
            plan.append((anchor, context))
            stats["decoder_calls"] += 1
        result.append(Region(region.low, region.high, region.base, tuple(plan)))
    return result


def _schedule(regions, tick, stats):
    active, calendar = [0, 0], {}
    for region in regions:
        stats["region_visits"] += 1
        contexts = [region.base] + [context for _, context in region.plan]
        times = [anchor for anchor, _ in region.plan]
        for j, context in enumerate(contexts):
            start = times[j - 1] + region.low if j else None
            end = times[j] + region.high if j < len(times) else None
            for wire in range(2):
                if not context.drive[wire]:
                    continue
                if (start is None or start <= tick) and (end is None or tick < end):
                    active[wire] += 1
                for when, delta in ((start, 1), (end, -1)):
                    if when is not None and when > tick:
                        calendar.setdefault(when, [0, 0])[wire] += delta
                        stats["scheduled_endpoints"] += 1
    stats["peak_calendar_ticks"] = max(stats["peak_calendar_ticks"], len(calendar))
    return active, calendar


def _snapshot(regions, tick, raw, drive_version):
    contexts = [_at(r, theta, tick) for r in regions
                for theta in range(r.low, r.high + 1)]
    commands = tuple(c.drive for c in contexts)
    if drive_version is None:
        drives = ((0, 0),) * len(contexts)
    else:
        drive_tick, drive_regions = drive_version
        drives = tuple(_at(r, theta, drive_tick).drive for r in drive_regions
                       for theta in range(r.low, r.high + 1))
    return Frame(tick, raw, tuple(c.pins for c in contexts),
                 tuple(c.state for c in contexts), commands, drives)


def frontier(external, maximum, step, initial=(), output_latency=0, capture=True):
    """Match causal_population.indexed with initial=lambda _: initial.

    External entries are per-tick open-drain release levels (SCL, SDA); callback
    drives are pull-low bits. Filter expiry precedes new external/raw changes.
    ``stats`` counts speculative decoder executions too, even if later canceled.
    """
    if type(maximum) is not int or maximum < 1:
        raise ValueError("maximum must be a positive integer")
    if type(output_latency) is not int or output_latency < 0:
        raise ValueError("output_latency must be a nonnegative integer")
    levels = tuple(tuple(p) for p in external)
    if not levels or any(len(p) != 2 or any(type(v) is not int or v not in (0, 1)
                                          for v in p) for p in levels):
        raise ValueError("external must contain nonempty pairs of integer bits")
    regions = [Region(1, maximum, Context(initial, (1, 1), (0, 0)), ())]
    raw, anchors, active, calendar = (1, 1), [None, None], [0, 0], {}
    command, applied, output_queue = (0, 0), (0, 0), deque()
    # Immutable version references are retained only to reconstruct individual
    # delayed drives in snapshots/final output. This never expands N contexts.
    versions = deque(maxlen=output_latency + 1)
    frames = []
    stats = dict(decoder_calls=0, region_visits=0, regions_created=1,
                 peak_regions=1, scheduled_endpoints=0, peak_calendar_ticks=0,
                 raw_edges=0, input_ticks=len(levels), command_endpoint_batches=0,
                 command_batches=0, applied_output_batches=0, peak_output_queue=0)
    for tick, ext in enumerate(levels):
        delta = calendar.pop(tick, None)
        if delta is not None:
            active = [active[w] + delta[w] for w in range(2)]
            stats["command_endpoint_batches"] += 1
            assert min(active) >= 0
        next_command = tuple(int(value > 0) for value in active)
        if next_command != command:
            command = next_command
            output_queue.append((tick + output_latency, command))
            stats["command_batches"] += 1
            stats["peak_output_queue"] = max(stats["peak_output_queue"], len(output_queue))
        if output_queue and output_queue[0][0] == tick:
            applied = output_queue.popleft()[1]
            stats["applied_output_batches"] += 1
        resolved = tuple(int(ext[w] and not applied[w]) for w in range(2))
        if resolved != raw:
            regions = _materialize(regions, tick, stats)
            for wire in range(2):
                if resolved[wire] != raw[wire]:
                    anchors[wire] = tick
                    stats["raw_edges"] += 1
            raw = resolved
            regions = _plan(regions, tick, raw, anchors, step, stats)
            active, calendar = _schedule(regions, tick, stats)
            assert command == tuple(int(value > 0) for value in active)
        versions.append((tick, regions))
        drive_version = versions[0] if len(versions) > output_latency else None
        if capture:
            frames.append(_snapshot(regions, tick, raw, drive_version))
    # Report the final number of distinct contiguous committed contexts, without
    # issuing callbacks or changing the retained moving-frontier representation.
    final_regions = _materialize(regions, tick, stats)
    stats["final_regions"] = len(final_regions)
    return dict(frames=tuple(frames), final=_snapshot(regions, tick, raw, drive_version),
                stats=stats)
