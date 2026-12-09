#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Opt-in stop/release bounds for final flex-v3 instruction images.

This is a conservative control-flow check, not a protocol validator. A proved
bound permits HALT *or FAULT*. It assumes a continuously clocked engine, an
unchanged program and ordinary RESUME only; host PC/count writes are excluded.
No existing firmware builder or loader invokes it automatically.
"""

import argparse
from collections import deque
import hashlib
import heapq
from itertools import islice
import json
from pathlib import Path
import re
import sys
try:
    from tools.protocol_program import (BASE_INSTRUCTION_SET, BYTE_INSTRUCTION_SET, EDGE_INSTRUCTION_SET,
                                        validate_instruction_set)
except ModuleNotFoundError:  # Direct script entry point.
    from protocol_program import (BASE_INSTRUCTION_SET, BYTE_INSTRUCTION_SET, EDGE_INSTRUCTION_SET,
                                  validate_instruction_set)


_MAX_WORK = 1_000_000
_OPERAND_MASKS = (0, 15, 4095, 127, 0, 15, 255, 127,
                  7, 7, 255, 15, 1023, 0, 4095, 15)


def _integer(value, minimum, maximum, name):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be an integer from {minimum} through {maximum}")
    return value


def _image(words, instruction_set=BASE_INSTRUCTION_SET):
    selected_isa = validate_instruction_set(instruction_set, "flex-v3")
    try:
        words = list(islice(words, 129))
    except TypeError as error:
        raise ValueError("image must be an iterable of 16-bit words") from error
    if not 1 <= len(words) <= 128:
        raise ValueError("flex-v3 images must contain 1 through 128 words")
    for pc, word in enumerate(words):
        _integer(word, 0, 65535, f"word {pc}")
        op, arg = word >> 12, word & 4095
        valid = not arg & ~_OPERAND_MASKS[op]
        if op == 0:
            valid = arg in (0, 1)  # HALT and the documented explicit TRAP.
        elif op == 4:
            valid = arg < 256 or arg in (0x100, 0x300)
            if selected_isa != BASE_INSTRUCTION_SET:
                valid = valid or 0x400 <= arg <= 0x4FF or 0x700 <= arg <= 0x8FF or arg in (0x500, 0x600, 0x900, 0xA00)
        elif op == 6:
            valid = valid and arg != 0
        elif op == 8 and selected_isa == EDGE_INSTRUCTION_SET:
            valid = valid or 0x100 <= arg <= 0x11F
        if not valid:
            raise ValueError(f"reserved instruction at word {pc}: {word:04x}")
    return words


def read_hex(path, *, instruction_set=BASE_INSTRUCTION_SET):
    """Read contiguous four-digit hex words, with optional # or // comments.

    Address directives, x/z bits and sparse images are deliberately rejected:
    the contract requires exactly these words valid and all others unwritten.
    """
    words = []
    with Path(path).open() as source:
        for number, line in enumerate(source, 1):
            line = re.split(r"#|//", line, maxsplit=1)[0]
            for token in line.split():
                if not re.fullmatch(r"[0-9a-fA-F]{4}", token):
                    raise ValueError(f"invalid 16-bit hex word on line {number}: {token!r}; "
                                     "expected exactly four hex digits")
                words.append(int(token, 16))
                if len(words) > 128:
                    raise ValueError("flex-v3 images must contain 1 through 128 words")
    return _image(words, instruction_set)


class _WorkLimit(Exception):
    pass


class _Analysis:
    def __init__(self, words):
        self.words = words
        self.nodes = {}
        self.work = 0
        self.faults = set()

    def node(self, state):
        """Return (successor/cycle edges, endpoint kind, endpoint operand).

        The exact loop counter is the only data needed for bounded control
        flow. Received-byte and sampled-pin comparisons take both outcomes.
        WAITPIN and EDGE_SHIFT may stall forever. PAUSE takes at least two cycles to continue
        (its fetch and a later RESUME); its self-edge permits arbitrary delay.
        """
        if state in self.nodes:
            return self.nodes[state]
        pc, count = state
        if pc >= len(self.words):
            value = ([], "unwritten_fetch", 0)
        else:
            word = self.words[pc]
            op, arg = word >> 12, word & 4095
            following = (pc + 1, count)
            if op == 0:
                value = ([], "halt" if arg == 0 else "trap", 0)
            elif op == 14:
                value = ([], "limit", arg * 256)
            elif op == 3:
                value = ([((arg, count), 1)], None, 0)
            elif op == 6:
                value = ([((pc + 1, arg), 1)], None, 0)
            elif op == 7:
                if count == 0:
                    value = ([], "empty_loop_counter", 0)
                else:
                    target = arg if count > 1 else pc + 1
                    value = ([((target, count - 1), 1)], None, 0)
            elif op == 8:
                value = ([(state, 1), (following, 1)], None, 0)
            elif op == 10:
                value = ([(following, 1), ((pc + 2, count), 1)], None, 0)
            elif op == 12:
                target = (arg & 63) | ((arg & 512) >> 3)
                value = ([(following, 1), ((target, count), 1)], None, 0)
            elif op == 13:
                value = ([(state, 1), (following, 2)], None, 0)
            else:
                value = ([(following, 1 + arg if op == 2 else 1)], None, 0)
        self.nodes[state] = value
        return value

    def epoch(self, key):
        """Bound one region between watchdog writes.

        Every LIMIT cuts a region, including LIMIT 0. An armed watchdog stops
        a region after N cycles. A later LIMIT can execute only strictly before
        cycle N, since watchdog == 1 faults before instruction dispatch.
        """
        pc, count, deadline = key
        start = (pc, count)
        graph, pending = {}, [start]
        while pending:
            state = pending.pop()
            if state in graph:
                continue
            self.work += 1
            if self.work > _MAX_WORK:
                raise _WorkLimit
            graph[state] = self.node(state)
            pending.extend(target for target, _ in graph[state][0])

        # Earliest arrival decides whether a LIMIT can beat watchdog expiry.
        shortest, queue = {start: 0}, [(0, start)]
        while queue:
            distance, state = heapq.heappop(queue)
            if distance != shortest[state]:
                continue
            for target, cost in graph[state][0]:
                candidate = distance + cost
                if candidate < shortest.get(target, float("inf")):
                    shortest[target] = candidate
                    heapq.heappush(queue, (candidate, target))

        indegree = dict.fromkeys(graph, 0)
        for edges, _, _ in graph.values():
            for target, _ in edges:
                indegree[target] += 1
        ready = deque(state for state, degree in indegree.items() if degree == 0)
        order = []
        while ready:
            state = ready.popleft()
            order.append(state)
            for target, _ in graph[state][0]:
                indegree[target] -= 1
                if indegree[target] == 0:
                    ready.append(target)
        cyclic = len(order) != len(graph)
        if cyclic and not deadline:
            stalls = sorted({state[0] for state in graph
                             if state[0] < len(self.words)
                             and self.words[state[0]] >> 12 in (8, 13)})
            if stalls and 0x8100 <= self.words[stalls[0]] <= 0x811F:
                return None, [], {"code": "unarmed_stall", "pc": stalls[0],
                                  "message": "EDGE_SHIFT can wait indefinitely for the specified edge."}
            return None, [], {
                "code": "unarmed_stall" if stalls else "unarmed_cycle",
                "pc": stalls[0] if stalls else min(s[0] for s in graph if indegree[s]),
                "message": ("An unarmed WAITPIN/PAUSE can wait indefinitely."
                            if stalls else "A control-flow cycle has no active watchdog."),
            }

        longest = {start: 0}
        if not cyclic:
            for state in order:
                for target, cost in graph[state][0]:
                    longest[target] = max(longest.get(target, 0), longest[state] + cost)
            extent = max(longest[state] + 1 for state in graph if graph[state][1])
            bound = min(deadline, extent) if deadline else extent
        else:
            # Repeating ordinary instructions or waiting cannot stop the timer.
            bound = deadline

        exits = []
        for state, (_, kind, operand) in graph.items():
            if not kind:
                continue
            earliest = shortest[state] + 1
            before_expiry = not deadline or earliest < deadline
            if kind == "limit" and before_expiry:
                # A cyclic region may delay any reachable reload until N-1.
                # This overestimate is safe even if a particular delay cannot
                # occur; it can make a requested bound fail conservatively.
                cost = deadline - 1 if cyclic else longest[state] + 1
                if deadline:
                    cost = min(cost, deadline - 1)
                exits.append(((state[0] + 1, state[1], operand), cost))
            elif kind not in ("limit", "halt") and before_expiry:
                self.faults.add((state[0], kind))
        return bound, exits, None

    def run(self, starts):
        epochs, pending = {}, list(starts)
        while pending:
            key = pending.pop()
            if key in epochs:
                continue
            bound, edges, issue = self.epoch(key)
            if issue:
                return None, [issue], len(epochs) + 1
            epochs[key] = (bound, edges)
            pending.extend(target for target, _ in edges)

        indegree = dict.fromkeys(epochs, 0)
        for _, edges in epochs.values():
            for target, _ in edges:
                indegree[target] += 1
        ready = deque(key for key, degree in indegree.items() if degree == 0)
        order = []
        while ready:
            key = ready.popleft()
            order.append(key)
            for target, _ in epochs[key][1]:
                indegree[target] -= 1
                if indegree[target] == 0:
                    ready.append(target)
        if len(order) != len(epochs):
            pc = min(key[0] for key in epochs if indegree[key])
            return None, [{
                "code": "repeatable_limit",
                "pc": pc,
                "message": "A reachable cycle can reload or disable the watchdog repeatedly.",
            }], len(epochs)

        bounds = {}
        for key in reversed(order):
            local, edges = epochs[key]
            bounds[key] = max([local] + [cost + bounds[target] for target, cost in edges])
        return max(bounds[key] for key in starts), [], len(epochs)


def analyze_timeout(words, *, entry_pc=0, max_cycles=None,
                    instruction_set=BASE_INSTRUCTION_SET):
    """Return a conservative finite-time stop/output-release certificate.

    Entry 0 starts immediately after START, with the reset loop counter and a
    disabled watchdog. Nonzero entry is a separately scoped instruction-fetch
    checkpoint, NOT a certificate from START: all 256 incoming counter values
    are considered, with no pending WAIT or PAUSE. The watchdog is assumed
    disabled; an inherited active timer can only stop that region earlier.

    Pin levels and received-byte branch decisions are unconstrained. RESUME
    may be arbitrarily late or absent. No host PC/count writes, restarts,
    reprogramming or clock stoppage are permitted during the interval.

    `proven` means a finite bound is found and meets max_cycles, if supplied.
    `not_proven` does not mean the program is unsafe: continuous operation may
    be intended, or conservative branch choices may hide a tighter bound.
    """
    words = _image(words, instruction_set)
    _integer(entry_pc, 0, len(words) - 1, "entry_pc")
    if max_cycles is not None:
        _integer(max_cycles, 1, 2**63 - 1, "max_cycles")
    counts = range(256) if entry_pc else (0,)
    analysis = _Analysis(words)
    try:
        bound, diagnostics, epochs = analysis.run([(entry_pc, count, 0) for count in counts])
    except _WorkLimit:
        bound, epochs = None, None
        diagnostics = [{"code": "analysis_limit", "message":
                        "The bounded analysis work limit was reached; no certificate was issued."}]
    meets = bound <= max_cycles if bound is not None and max_cycles is not None else None
    if meets is False:
        diagnostics.append({"code": "requested_bound_exceeded", "message":
                            f"Proved upper bound {bound} exceeds requested {max_cycles} cycles; "
                            "this does not prove an actual execution takes that long."})
    diagnostics.extend({"code": "fault_exit", "pc": pc, "kind": kind,
                        "message": "The abstract control flow includes a FAULT exit; "
                        "release does not imply successful protocol completion."}
                       for pc, kind in sorted(analysis.faults))
    proven = bound is not None and meets is not False
    result = {
        "schema": "firmware-timeout-v1",
        "profile": "flex-v3",
        "status": "proven" if proven else "not_proven",
        "proven": proven,
        "finite_bound_proven": bound is not None,
        "bound_cycles": bound,
        "requested_max_cycles": max_cycles,
        "meets_requested_bound": meets,
        "entry_pc": entry_pc,
        "scope": "instruction-fetch checkpoint; NOT from START" if entry_pc else "from START",
        "property": "running is false and core output directions are zero by the bound (HALT or FAULT)",
        "cycle_origin": "first instruction fetch is cycle 1; START itself is excluded",
        "initial_loop_counter": "any value 0..255" if entry_pc else 0,
        "assumptions": [
            "The engine remains enabled, reset deasserted and continuously clocked.",
            "Exactly the supplied contiguous image is valid; all remaining words are unwritten.",
            "Execution starts at the specified fetch boundary with no outstanding WAIT or PAUSE.",
            "The watchdog is disabled initially; an inherited active timer can only stop earlier.",
            "Only ordinary RESUME is allowed; no host register writes, restart or program changes.",
            "Pin and received-byte comparisons may take either outcome on every visit.",
        ],
        "limits": [
            "This checks a core-cycle bound, not wall time, protocol correctness or electrical behavior.",
            "FAULT counts as release; no claim of successful transaction completion is made.",
            "Not proven is not a declaration of unsafe firmware; intentional continuous programs may fail.",
        ],
        "word_count": len(words),
        "image_sha256": hashlib.sha256("".join(f"{word:04x}\n" for word in words).encode()).hexdigest(),
        "analysis": {"control_states": len(analysis.nodes), "epochs": epochs,
                     "state_visits": analysis.work, "work_limit": _MAX_WORK},
        "diagnostics": diagnostics,
    }
    if instruction_set == BYTE_INSTRUCTION_SET:
        result["schema"] = "firmware-timeout-byte-ops-v1"
        result["instruction_set"] = instruction_set
        result["hardware_scope"] = "experimental byte-operation candidate; not the frozen hardware"
        result["assumptions"].append("Byte operations execute in one core cycle on the selected candidate ISA.")
    elif instruction_set == EDGE_INSTRUCTION_SET:
        result["schema"] = "firmware-timeout-edge-shift-v1"
        result["instruction_set"] = instruction_set
        result["hardware_scope"] = "edge-shift-capable circuit"
        result["assumptions"].append("Each edge shift can stall indefinitely or complete on an observed edge. "
                                     "The watchdog keeps counting during the wait.")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path, help="final contiguous 16-bit HEX image")
    parser.add_argument("--profile", required=True, choices=("flex-v3",))
    parser.add_argument("--instruction-set", choices=(BASE_INSTRUCTION_SET, BYTE_INSTRUCTION_SET, EDGE_INSTRUCTION_SET),
                        default=BASE_INSTRUCTION_SET,
                        help="instruction set used by the image (default: base-v1)")
    parser.add_argument("--entry-pc", type=int, default=0,
                        help="default 0: START; nonzero: checkpoint only, not whole-program proof")
    parser.add_argument("--max-cycles", required=True, type=int, help="explicit stop/release contract")
    parser.add_argument("--output", type=Path, help="also save the JSON report to this path")
    args = parser.parse_args(argv)
    try:
        result = analyze_timeout(read_hex(args.image, instruction_set=args.instruction_set),
                                 entry_pc=args.entry_pc, max_cycles=args.max_cycles,
                                 instruction_set=args.instruction_set)
        result["input_file"] = str(args.image)
        text = json.dumps(result, indent=2) + "\n"
        if args.output:
            args.output.write_text(text)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print(text, end="")
    return 0 if result["proven"] else 1


if __name__ == "__main__":
    sys.exit(main())
