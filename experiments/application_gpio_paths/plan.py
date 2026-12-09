# SPDX-License-Identifier: Apache-2.0
"""Previously uncovered logical polarity and V2 event paths, declared before execution."""
import copy
from experiments.both_edge_repair.plan import make_plan as previous_plan

# All modes retain the prior physical GPA0 stimulus. Edges below are logical
# userspace directions, after the active-low flag, not physical pin directions.
CASES = (
    ("v2-rising-pulse", "v2", False, "rising", "both-1500us", [1]),
    ("v2-falling-pulse", "v2", False, "falling", "both-1500us", [2]),
    ("v2-falling-persistent", "v2", False, "falling", "persistent", []),
    ("v2-both-no-event", "v2", False, "both", "no-event", []),
    ("v2-low-both-1500us", "v2", True, "both", "both-1500us", [2, 1]),
    ("v2-low-both-1800us", "v2", True, "both", "both-1800us", [2, 1]),
    ("v2-low-rising-pulse", "v2", True, "rising", "both-1500us", [1]),
    ("v2-low-falling-persistent", "v2", True, "falling", "persistent", [2]),
    ("v2-low-rising-persistent", "v2", True, "rising", "persistent", []),
    ("v2-low-both-no-event", "v2", True, "both", "no-event", []),
    ("v1-low-rising-pulse", "v1", True, "rising", "both-1500us", [1]),
    ("v1-low-falling-pulse", "v1", True, "falling", "both-1500us", [2]),
)


def make_plan():
    plan = copy.deepcopy(previous_plan())
    previous = {case["id"]: case for case in plan["cases"]}
    cases = []
    for name, abi, low, edge, original, ids in CASES:
        spec = copy.deepcopy(previous[original])
        spec.update(id=name, abi=abi, active_low=low, edge_request=edge,
                    allowed_event_ids={"rising": [1], "falling": [2], "both": [1, 2]}[edge],
                    expected_event_ids=ids,
                    expected_live_value=int(spec["output_mode"] == "persistent") ^ int(low))
        for variant in plan["variants"]:
            spec["expected"][variant]["notifications"] = len(ids)
        cases.append(spec)
    plan.update(schema="application-gpio-paths-plan-v1", cases=cases,
                declared_boot_count=24,
                scope="GPA0-only real Linux V1/V2 subscription and polarity paths with unchanged paired drivers, kernel and RTL.",
                added_observations="V2 offset, request sequence and per-line sequence fields from real gpio_v2_line_event records.",
                expected_v2_metadata="One requested line: offset 0; seqno and line_seqno start at 1 and increment for every delivered record.")
    return plan
