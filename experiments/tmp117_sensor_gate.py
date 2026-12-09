#!/usr/bin/env python3
"""Reproducible transaction-level sensor/controller demonstration and comparison."""

import copy
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.tmp117_reference import Sensor as Reference
from experiments.tmp117_conventional import Sensor as Conventional


DURATION = 310000
READ_SPACING = 10000  # A transaction-harness choice, not an I2C timing proof.
PAIRS = ((0x0C80, 0x0C81), (0x0000, 0xF380), (0xF380, 0x3200), (0x3200, 0x0000))
POLICIES = ("completion_first", "read_first")


def require(condition, message):
    if not condition:
        raise AssertionError(message)


class Compared:
    def __init__(self, old=0x0C80, policy="completion_first", duration=DURATION):
        self.reference = Reference(old, duration, policy)
        self.conventional = Conventional(old, duration, policy)
        self.comparisons = 0
        self.operations = []

    def step(self, tick, operation=None):
        first = self.reference.process(tick, operation)
        second = self.conventional.process(tick, operation)
        require(first == second, ("read mismatch", tick, operation, first, second))
        require(self.reference.snapshot() == self.conventional.snapshot(),
                ("state mismatch", tick, operation, self.reference.snapshot(), self.conventional.snapshot()))
        require(self.reference.events == self.conventional.events, ("event mismatch", tick, operation))
        self.comparisons += 1
        self.operations.append(dict(tick=tick, operation=operation, response=first,
                                    state=self.reference.snapshot()))
        return first

    def reject(self, tick, operation):
        for model in (self.reference, self.conventional):
            before = copy.deepcopy(model.__dict__)
            try:
                model.process(tick, operation)
            except ValueError:
                require(model.__dict__ == before, "invalid operation mutated state")
            else:
                raise AssertionError(("invalid operation accepted", tick, operation))


def boundary_case(old, new, policy, register, offset):
    pair = Compared(old, policy)
    pair.step(0, ("write_config", 0x0C04, new))
    first = pair.step(DURATION + offset, ("read", register))
    completion_before_read = offset > 0 or offset == 0 and policy == "completion_first"
    expected = (new if completion_before_read else old) if register == 0 else (
        0x2404 if completion_before_read else 0x0C04)
    require(first == expected, ("wrong boundary read", register, offset, policy, first, expected))
    pair.step(DURATION + 3)
    settled = pair.reference.snapshot()
    require(settled["temperature"] == new and not settled["busy"], "conversion did not finish")
    require(settled["ready"] == (not completion_before_read), "wrong ready/read-clear ordering")
    followup = pair.step(DURATION + 4, ("read", 1))
    require(bool(followup & 0x2000) == (not completion_before_read), "wrong followup ready")
    require(pair.step(DURATION + 5, ("read", 1)) == 0x0404, "ready did not clear")
    require(pair.step(DURATION + 6, ("read", 0)) == new, "wrong final temperature")
    return dict(old=old, new=new, tie_policy=policy, register=register, offset=offset,
                first_read=first, expected_first_read=expected, settled_state=settled,
                comparisons=pair.comparisons, passed=True)


def lifecycle_case(old, new, policy, polarity, stalled):
    pair = Compared(old, policy)
    pair.step(0, ("write_config", 0x0C04 | (polarity << 3), new))
    if stalled:
        pair.step(DURATION - 1000, ("bus", 0))
    pair.step(DURATION - 1)
    require(not pair.reference.ready, "conversion completed early")
    pair.step(DURATION)
    at_deadline = pair.reference.snapshot()
    require(at_deadline["temperature"] == new and at_deadline["ready"], "conversion missed deadline")
    require(at_deadline["alert_level"] == polarity, "ALERT has wrong active level")
    if stalled:
        require(at_deadline["scl"] == 0, "bus unexpectedly resumed")
        pair.reject(DURATION + 1, ("read", 1))
        pair.reject(DURATION + 1, ("write_config", 0x0404, old))
    pair.step(DURATION + 6000, ("bus", 1))
    require(pair.step(DURATION + 6001, ("read", 1)) & 0x2000, "first post-completion read not ready")
    require(pair.reference.alert_level == 1 - polarity, "read-clear did not deassert ALERT")
    require(not pair.step(DURATION + 6002, ("read", 1)) & 0x2000, "second read still ready")
    require(pair.step(DURATION + 6003, ("read", 0)) == new, "wrong post-stall result")
    completions = [e for e in pair.reference.events if e["event"] == "complete"]
    require(len(completions) == 1 and completions[0]["tick"] == DURATION, "completion followed bus progress")
    return dict(old=old, new=new, tie_policy=policy, polarity=polarity, stalled=stalled,
                at_deadline=at_deadline, completion_events=completions,
                comparisons=pair.comparisons, passed=True)


def controller_case(old, new, policy, offset, faulty=False, stalled=False, keep_trace=False):
    pair = Compared(old, policy)
    pair.step(0, ("write_config", 0x0C04, new))
    if stalled:
        pair.step(DURATION - 1000, ("bus", 0))
        pair.step(DURATION)
        require(pair.reference.ready and pair.reference.alert_level == 0, "no ready during stall")
        pair.step(DURATION + 6000, ("bus", 1))
        tick = DURATION + 6001
    else:
        tick = DURATION + offset
    result = None
    examined, discarded = [], []
    for iteration in range(4):
        first = pair.step(tick, ("read", 1))
        decision_tick = tick
        if faulty:
            # Constructed bug: the logging read acknowledges the event, then
            # the controller polls again instead of examining that same word.
            discarded.append(first)
            decision_tick += READ_SPACING
            status = pair.step(decision_tick, ("read", 1))
        else:
            status = first
        examined.append(status)
        if status & 0x2000:
            result = pair.step(decision_tick + READ_SPACING, ("read", 0))
            require(result == new, "controller consumed a stale temperature")
            break
        tick += 2 * READ_SPACING
    expected_timeout = faulty and (stalled or offset > 0 or offset == 0 and policy == "completion_first")
    require((result is None) == expected_timeout, "controller result differs from declared event ordering")
    row = dict(old=old, new=new, tie_policy=policy, offset=offset, faulty=faulty, stalled=stalled,
               outcome="timeout" if result is None else "completed", temperature=result,
               examined_status=examined, discarded_status=discarded, iterations=iteration + 1,
               comparisons=pair.comparisons, passed=True)
    if keep_trace:
        row["operations"] = pair.operations
        row["device_events"] = pair.reference.events
    return row


def controls():
    names, comparisons = [], 0
    for policy in POLICIES:
        # Shutdown before expiry cancels; writes do not clear an unread ready.
        pair = Compared(policy=policy, duration=10)
        pair.step(0, ("write_config", 0x0C04, 0x3200))
        pair.reject(9, ("write_config", 0x0C04, 0x0000))
        pair.step(9, ("write_config", 0x0404, 0))
        pair.step(11)
        require(pair.reference.temperature == 0x0C80 and not pair.reference.ready, "shutdown did not cancel")
        names.append(policy + ":shutdown_cancels_and_early_retrigger_rejects_atomically")
        pair.step(12, ("write_config", 0x0C04, 0x3200))
        pair.step(22, ("write_config", 0x0C04, 0))
        require(pair.reference.ready and pair.reference.temperature == 0x3200,
                "exact-deadline rearm lost previous result")
        pair.step(23, ("write_config", 0x0404, 0))
        require(pair.reference.ready, "shutdown write improperly cleared ready")
        require(pair.step(24, ("read", 0)) == 0x3200 and not pair.reference.ready, "temperature read did not clear")
        names.append(policy + ":exact_deadline_rearm_and_write_preserves_ready")
        pair.step(25, ("write_config", 0x0C00, 0xF380))
        pair.step(35)
        require(pair.reference.ready and pair.reference.alert_level == 1, "DR-disabled output asserted")
        names.append(policy + ":DR_disabled_has_no_thermal_alert_model")
        for tick, operation in ((34, None), (40, ("read", 2)), (40, ("read", True)),
                                (40, ("write_config", 0, 0)), (40, ("write_config", 0x0C24, 0)),
                                (40, ("write_config", 0x0C04, 65536)), (40, ("bus", 2)),
                                (40, ("read",)), (True, None), (40, ["read", 1])):
            pair.reject(tick, operation)
        names.append(policy + ":ten_invalid_calls_leave_time_state_and_trace_unchanged")
        comparisons += pair.comparisons
    return dict(passed=True, groups=names, comparisons=comparisons,
                scope="Declared subset lifecycle and validation, not full TMP117 compliance")


def main():
    boundary = [boundary_case(old, new, policy, register, offset)
                for old, new in PAIRS for policy in POLICIES for register in (0, 1)
                for offset in (-2, -1, 0, 1, 2)]
    lifecycle = [lifecycle_case(old, new, policy, polarity, stalled)
                 for old, new in PAIRS for policy in POLICIES for polarity in (0, 1)
                 for stalled in (False, True)]
    controllers = [controller_case(old, new, policy, offset, faulty)
                   for old, new in PAIRS for policy in POLICIES for offset in (-2, -1, 0, 1, 2)
                   for faulty in (False, True)]
    stalled = [controller_case(old, new, policy, 0, faulty, stalled=True,
                               keep_trace=(old, new) == PAIRS[0])
               for old, new in PAIRS for policy in POLICIES for faulty in (False, True)]
    checks = controls()
    sources = ["experiments/tmp117_sensor_gate.py", "experiments/tmp117_reference.py",
               "experiments/tmp117_conventional.py", "docs/tmp117-experiment-contract.md",
               "docs/stateful-sensor-next-step.md"]
    summary = dict(boundary_cases=len(boundary), lifecycle_cases=len(lifecycle),
                   controller_runs=len(controllers) + len(stalled),
                   corrected_completions=sum(not r["faulty"] and r["outcome"] == "completed" for r in controllers + stalled),
                   faulty_timeouts=sum(r["faulty"] and r["outcome"] == "timeout" for r in controllers + stalled),
                   faulty_completions=sum(r["faulty"] and r["outcome"] == "completed" for r in controllers + stalled),
                   model_comparisons=sum(r["comparisons"] for r in boundary + lifecycle + controllers + stalled) + checks["comparisons"])
    report = dict(schema=1, date="2026-09-23", passed=True,
                  scope="Transaction-level reference and ordinary countdown/register comparison",
                  source_sha256={name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in sources},
                  modeled_conversion_ticks=DURATION, modeled_core_hz=20000000,
                  read_spacing_ticks=READ_SPACING, summary=summary,
                  boundary_cases=boundary, lifecycle_cases=lifecycle,
                  controller_cases=controllers, stalled_controller_cases=stalled,
                  controls=checks, conventional_state_payload=Conventional().state_bits(),
                  decision="Ordinary timer/register logic meets this transaction contract. Retain the workload; no new hardware mechanism or originality advantage is established.",
                  limitations=["Word-atomic operations and SCL stall marker, not an I2C frontend or pin-level test",
                               "Chosen read/clear ordering is an emulator policy, not physical-silicon characterization",
                               "Initial configured state and supplied digital measurements; limited registers/modes",
                               "No EEPROM, continuous conversion, averaging, thermal flags, bus timeout or electrical behavior",
                               "Constructed controller error, not third-party firmware or a discovered field bug",
                               "55-bit logical state inventory excludes I2C frontend/control/readout and does not establish mapped area",
                               "Current-core probes are separate and partial; no all-program impossibility claim"])
    target = ROOT / "results/tmp117_sensor_gate.json"
    target.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(dict(passed=True, **summary, decision=report["decision"], result=str(target)), indent=2))


if __name__ == "__main__":
    main()
