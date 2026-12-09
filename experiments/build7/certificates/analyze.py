# SPDX-License-Identifier: Apache-2.0
"""Conservative timing of a finite interval in a loaded Build 7 word image."""
from __future__ import annotations
from dataclasses import dataclass
from graphlib import TopologicalSorter, CycleError

from tools import protocol_program as op
from tools.hardware_profile import WIDE


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


@dataclass(frozen=True)
class State:
    pc: int
    count: int | None
    until_slot: int


def edges(words, state, predicates, qualified):
    pc, count, slot = state.pc, state.count, state.until_slot
    opcode, arg = divmod(words[pc], 4096)
    dest, cost = [pc + 1], 1
    if opcode in (0, 13, 14):
        raise ValueError(f"stop, pause or watchdog change at {pc}")
    if opcode == 2:
        cost += arg
    elif opcode == 3:
        dest = [arg]
    elif opcode == 4 and arg >= 0xC00:
        # One accepted store clock. A load has a pending return clock too.
        cost += slot + int(arg < 0xE00)
    elif opcode == 6:
        count = arg
    elif opcode == 7:
        require(count, f"zero or unknown loop count at {pc}")
        count -= 1
        if count:
            dest = [arg]
    elif opcode == 8:
        require(qualified, f"unbounded external wait at {pc}")
    elif opcode in (10, 12):
        # True means execute the skip (RX != literal) or take the pin branch.
        taken = pc + 2 if opcode == 10 else ((arg >> 9) << 6) | (arg & 63)
        dest.append(taken)
        if pc in predicates:
            dest = [dest[int(predicates[pc])]]
    for place in dest:
        require(0 <= place < len(words), "unwritten instruction")
        yield State(place, count, (slot - cost) % 4), cost


def interval(words, start, stop, *, count=None, predicates=None, matched=False,
             armed=False, phase=None):
    """Earliest and latest execution of stop relative to start, per reachable PC.

    External waits may qualify only at entry. Do not silently drop a branch
    that cannot complete. Merge elapsed times only at identical machine states.
    """
    words = op.validate_words(words, WIDE, instruction_set=op.WORD_INSTRUCTION_SET)
    require(0 <= start < len(words) and 0 <= stop < len(words), "invalid interval")
    require(count is None or 0 <= count <= 255, "invalid counter")
    require(phase is None or phase in range(4), "invalid phase")
    require(matched == (words[start] >> 12 == 8), "missing or unexpected wait qualification")
    require(armed == (words[start] & 0xFFE0 == 0x8100), "missing or unexpected edge arm")
    require(words[stop] >> 12 in (1, 5, 9, 11, 12, 15)
            or (armed and start == stop), "endpoint is not a pin operation")
    predicates = predicates or {}
    for pc, decision in predicates.items():
        require(0 <= pc < len(words) and words[pc] >> 12 in (10, 12)
                and type(decision) is bool, "invalid branch predicate")
    entries = [State(start, count, s) for s in (range(4) if phase is None else [phase])]
    pending, graph, order = entries.copy(), {}, TopologicalSorter()
    while pending:
        state = pending.pop()
        if state in graph:
            continue
        require(len(graph) < 200000, "analysis budget exceeded")
        order.add(state)
        graph[state] = []
        if state.pc != stop:
            for child, cost in edges(words, state, predicates, state.pc == start and matched):
                require(child.pc != start or not matched, "re-entered qualified wait")
                graph[state].append((child, cost))
                order.add(child, state)
                pending.append(child)
    try:
        sequence = list(order.static_order())
    except CycleError as exc:
        raise ValueError("reachable unbounded cycle") from exc
    times = {entry: (0, 0) for entry in entries}
    for state in sequence:
        low, high = times[state]
        for child, cost in graph[state]:
            a, b = times.get(child, (low + cost, high + cost))
            times[child] = min(a, low + cost), max(b, high + cost)
    require(set(predicates) <= {s.pc for s in graph}, "unreachable assumption")
    terminal = [t for s, t in times.items() if s.pc == stop]
    require(terminal, "no reachable endpoint")
    return (min(t[0] for t in terminal), max(t[1] for t in terminal)), times
