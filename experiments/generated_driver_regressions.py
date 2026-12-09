#!/usr/bin/env python3
"""Find short regressions in two hand-written peripheral/driver abstractions.

The common search is ordinary breadth-first search of a product graph. It is
not a new algorithm, a datasheet parser, or a compiler to physical pin programs.
Pinned Linux C decision functions are provided by the two source adapters.
"""

from collections import deque
from dataclasses import asdict, dataclass, replace
import json
from pathlib import Path
import platform
import random
import statistics

from shared_pin_irq import build_handlers
from mcp23x17_source import build_accessors


ROOT = Path(__file__).resolve().parents[1]


def shortest_witness(model, old=0, new=1):
    """Unit-cost BFS, retaining one shortest history per exact product state."""
    initial = (model.initial(), model.initial())
    queue = deque([initial])
    parent = {initial: None}
    edges = 0
    while queue:
        pair = queue.popleft()
        if model.failed(pair[0]) and model.succeeded(pair[1]):
            actions = []
            cursor = pair
            while parent[cursor] is not None:
                cursor, action = parent[cursor]
                actions.append(action)
            return {"actions": list(reversed(actions)), "states": len(parent),
                    "edges": edges, "exhausted": False}
        # The same externally chosen action must be legal for both versions.
        right_actions = set(model.actions(pair[1]))
        for action in model.actions(pair[0]):
            if action not in right_actions:
                continue
            following = (model.step(pair[0], action, old),
                         model.step(pair[1], action, new))
            edges += 1
            if following not in parent:
                parent[following] = (pair, action)
                queue.append(following)
    return {"actions": None, "states": len(parent), "edges": edges,
            "exhausted": True}


def replay(model, actions, old=0, new=1):
    pair = (model.initial(), model.initial())
    trace = []
    for action in actions:
        assert all(action in model.actions(state) for state in pair)
        pair = (model.step(pair[0], action, old), model.step(pair[1], action, new))
        trace.append({"action": action, "before_fix": asdict(pair[0]),
                      "after_fix": asdict(pair[1])})
    return {"old_fails": model.failed(pair[0]),
            "fixed_succeeds": model.succeeded(pair[1]), "trace": trace}


def random_baseline(model, trials=100, attempts=100, depth=40):
    """No bug-specific guidance: choose uniformly among jointly legal actions."""
    found = []
    for seed in range(trials):
        rng = random.Random(seed)
        for attempt in range(1, attempts + 1):
            pair = (model.initial(), model.initial())
            for _ in range(depth):
                if model.failed(pair[0]) and model.succeeded(pair[1]):
                    break
                legal = [a for a in model.actions(pair[0]) if a in model.actions(pair[1])]
                if not legal:
                    break
                action = rng.choice(legal)
                pair = (model.step(pair[0], action, 0), model.step(pair[1], action, 1))
            if model.failed(pair[0]) and model.succeeded(pair[1]):
                found.append(attempt)
                break
    return {"seed_count": trials, "successful_seeds": len(found),
            "attempt_limit": attempts, "action_limit_per_attempt": depth,
            "median_attempts_when_found": statistics.median(found) if found else None,
            "maximum_attempts_when_found": max(found) if found else None}


@dataclass(frozen=True)
class ADCState:
    bits: int = 0
    line: int = 0
    pending: bool = False
    enabled: bool = False
    finished: bool = False
    unmasked: bool = False
    ready: bool = False
    bad: bool = False
    delivered: bool = False


class ADC:
    """Payload-bit and IRQ model; read command and physical timing are assumed."""

    def __init__(self, invoke, width=24, shared=True, latch=True):
        self.invoke, self.width, self.shared, self.latch = invoke, width, shared, latch

    initial = staticmethod(ADCState)
    failed = staticmethod(lambda state: state.bad)
    succeeded = staticmethod(lambda state: state.delivered and not state.bad)

    def actions(self, state):
        if state.bits < self.width:
            return ("bit_0", "bit_1")
        if not state.finished:
            return ("finish_read",)
        return tuple(name for name, allowed in (
            ("enable_irq", not state.unmasked), ("conversion_ready", not state.ready))
                     if allowed)

    def step(self, state, action, version):
        assert action in self.actions(state)
        following = state
        level = state.line
        if action.startswith("bit_"):
            level = int(action[-1]) if self.shared else 0
            following = replace(state, bits=state.bits + 1)
        elif action == "finish_read":
            level = 1
            following = replace(state, finished=True)
        elif action == "enable_irq":
            following = replace(state, enabled=True, unmasked=True)
        elif action == "conversion_ready":
            level = 0
            following = replace(state, ready=True)
        falling = state.line == 1 and level == 0
        pending = state.pending or (falling and (following.enabled or self.latch))
        following = replace(following, line=level, pending=pending)
        if following.enabled and following.pending:
            accepted = self.invoke(version, 1, following.line)
            assert accepted in (0, 1)
            following = replace(following, pending=False)
            if accepted:
                following = replace(following, enabled=False,
                                    bad=following.bad or not following.ready,
                                    delivered=following.ready)
        return following


@dataclass(frozen=True)
class GPIOState:
    injected: bool = False
    pending: bool = False
    serviced: bool = False
    bad: bool = False
    delivered: bool = False


class GPIOExpander:
    """One enabled pin-change event; BANK=0, INTCON=0, 16-bit read-clear."""

    def __init__(self, printable, clear_on_read=True):
        self.printable = printable
        self.clear_on_read = clear_on_read

    initial = staticmethod(GPIOState)
    failed = staticmethod(lambda state: state.bad)
    succeeded = staticmethod(lambda state: state.delivered and not state.bad)

    def actions(self, state):
        if state.serviced:
            return ()
        return (("input_event",) if not state.injected else ()) + ("debug_dump", "service_irq")

    def step(self, state, action, version):
        assert action in self.actions(state)
        if action == "input_event":
            return replace(state, injected=True, pending=True)
        if action == "service_irq":
            # Abstract normal service consumes the event if it remains pending.
            # This is not an execution of the full MCP interrupt handler.
            return replace(state, serviced=True, pending=False, delivered=state.pending)
        pending, bad = state.pending, state.bad
        # Actual debugfs uses stride two. A word at 0x10 covers both INTCAP banks.
        for register in range(0, 0x15, 2):
            if self.printable(version, register) and register in (0x10, 0x12):
                if self.clear_on_read:
                    bad = bad or pending
                    pending = False
        return replace(state, pending=pending, bad=bad)


def small_adc_oracle(invoke):
    # Enumerate every bit string independently at small widths. A falling data
    # edge from initial low exists iff its string contains 10. It is premature
    # only if enable precedes the next conversion.
    cases = 0
    for width in range(1, 9):
        model = ADC(invoke, width)
        for word in range(1 << width):
            bits = format(word, "0%db" % width)
            for order in (("enable_irq", "conversion_ready"),
                          ("conversion_ready", "enable_irq")):
                actions = ["bit_" + bit for bit in bits] + ["finish_read"] + list(order)
                outcome = replay(model, actions)
                assert outcome["old_fails"] == ("10" in bits and order[0] == "enable_irq")
                assert outcome["fixed_succeeds"]
                cases += 1
        result = shortest_witness(model)
        assert (result["actions"] is None) == (width == 1)
        if width >= 2:
            assert len(result["actions"]) == width + 3
    return cases


def main():
    invoke, adc_provenance = build_handlers()
    printable, gpio_provenance = build_accessors()
    models = {"ad7124": ADC(invoke), "mcp23x17": GPIOExpander(printable)}
    action_roles = {
        "ad7124": {
            "bit_0/bit_1": "Peripheral supplies data when the host clocks the read.",
            "finish_read": "Assumed completed host read and settled data-to-ready transition.",
            "enable_irq": "Internal host action; peripheral cannot command or directly observe it.",
            "conversion_ready": "Peripheral-controlled event with an assumed order relative to enable_irq.",
        },
        "mcp23x17": {
            "input_event": "Configured peripheral input change, controllable by a test fixture.",
            "debug_dump": "Host harness must request a debugfs register dump.",
            "service_irq": "Abstract host service opportunity, requiring a scheduling assumption.",
        },
    }
    report = {
        "scope": "Ordinary product BFS on hand-written finite models with isolated Linux C decisions; no full kernel or physical test generation",
        "python": platform.python_version(),
        "sources": {"ad7124": adc_provenance, "mcp23x17": gpio_provenance},
        "small_adc_oracle_cases": small_adc_oracle(invoke), "models": {},
    }
    for name, model in models.items():
        result = shortest_witness(model)
        assert result["actions"] is not None
        outcome = replay(model, result["actions"])
        assert outcome["old_fails"] and outcome["fixed_succeeds"]
        controls = {}
        for label, old, new in (("original_vs_itself", 0, 0), ("fixed_vs_itself", 1, 1)):
            control = shortest_witness(model, old, new)
            assert control["exhausted"] and control["actions"] is None
            controls[label] = control
        if name == "ad7124":
            weakened = {"separate_ready": ADC(invoke, shared=False),
                        "drop_masked_edges": ADC(invoke, latch=False)}
            supplied_word = int("".join(a[-1] for a in result["actions"]
                                       if a.startswith("bit_")), 2)
            result["generated_payload_hex"] = "%06x" % supplied_word
        else:
            weakened = {"omit_read_clear": GPIOExpander(printable, clear_on_read=False)}
        for label, weakened_model in weakened.items():
            control = shortest_witness(weakened_model)
            assert control["exhausted"] and control["actions"] is None
            controls[label] = control
        report["models"][name] = {"search": result, "replay": outcome,
                                   "action_roles": action_roles[name],
                                   "peripheral_only_physical_replay_established": False,
                                   "controls": controls, "random_baseline": random_baseline(model)}
        print("%s: %d actions, %d visited states, %d transitions" % (
            name, len(result["actions"]), result["states"], result["edges"]))
        print("  " + ", ".join(result["actions"]))
        print("  random baseline: " + str(report["models"][name]["random_baseline"]))
    output = ROOT / "results" / "generated_driver_regressions.json"
    output.write_text(json.dumps(report, indent=2) + "\n")
    print("Saved " + str(output.relative_to(ROOT)))


if __name__ == "__main__":
    main()
