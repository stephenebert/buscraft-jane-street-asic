#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Reduce a known local firmware regression using two declared search orders.

This is development on a previously found defect, not automatic discovery.
Both search orders use the same legal grammar and public-pin oracle.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.witness_reduction.grammar import canonical, key, neighbors, rank, size
from experiments.witness_reduction.replay import ReplayOracle

PLAN_SHA = "29a122d2c6cc0394042ad848fc13343a73a8887f54ee67009b5813432acbd3f6"


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2) + "\n")


def reduce_history(oracle, seed, algorithm, budget):
    groups = {purpose: [] for purpose in ("search", "certification", "repair")}
    accepted = []
    evaluated = set()

    def evaluate(actions, purpose="search", variant="original"):
        # A cache hit remains a recorded request, but does not consume a replay.
        identity = (variant, key(actions))
        if oracle.execution_count >= budget and identity not in evaluated:
            raise RuntimeError("frozen replay budget exhausted; no completed result")
        response = oracle.evaluate(actions, variant=variant, purpose=purpose)
        evaluated.add(identity)
        groups[purpose].append(response["call_id"])
        if response["classification"] == "invalid":
            raise RuntimeError("generated history failed the independent legality audit")
        return response

    current = canonical(seed)
    first = evaluate(current)
    if first["classification"] != "same_fault":
        raise RuntimeError("original unpadded seed does not reproduce the declared fault")
    current_response = first

    def attempt(operation, candidate):
        nonlocal current, current_response
        if not rank(candidate) < rank(current):
            raise AssertionError("candidate is not smaller")
        response = evaluate(candidate)
        if response["classification"] != "same_fault":
            return False
        accepted.append(dict(operation=operation, before=current, after=candidate,
                             request_id=response["call_id"]))
        current, current_response = canonical(candidate), response
        return True

    def ddmin_actions():
        """Ordinary subset/complement ddmin, followed by grammar reduction."""
        nonlocal current
        if not current:
            return
        granularity = 2
        while len(current) >= 2:
            n = len(current)
            granularity = min(granularity, n)
            partitions = [(i * n // granularity, (i + 1) * n // granularity)
                          for i in range(granularity)]
            changed = False
            for start, stop in partitions:
                if attempt(dict(kind="keep_chunk", start=start, stop=stop), current[start:stop]):
                    granularity = max(2, granularity - 1)
                    changed = True
                    break
            if changed:
                continue
            for start, stop in partitions:
                if attempt(dict(kind="delete_chunk", start=start, stop=stop),
                           current[:start] + current[stop:]):
                    granularity = max(2, granularity - 1)
                    changed = True
                    break
            if changed:
                continue
            if granularity == n:
                break
            granularity = min(n, granularity * 2)

    while True:
        if algorithm == "ordinary":
            ddmin_actions()
            # Source order: shorten data first, then replace that read by a probe.
            candidates = [n for n in neighbors(current) if n["operation"]["kind"] != "delete"]
        else:
            failure_action = current_response["audit"]["fault_signature"]["following_action"]
            candidates = list(neighbors(current))
            def priority(candidate):
                operation = candidate["operation"]
                at_event = operation["index"] == failure_action and operation["kind"] != "delete"
                return (0 if at_event else 1 if operation["kind"] == "delete" else 2,
                        0 if at_event and operation["kind"] == "probe" else 1,
                        operation["index"])
            candidates.sort(key=priority)
        if not any(attempt(c["operation"], c["actions"]) for c in candidates):
            break

    final_original = evaluate(current, purpose="certification")
    certification = []
    for candidate in neighbors(current):
        response = evaluate(candidate["actions"], purpose="certification")
        if response["classification"] == "same_fault":
            raise RuntimeError("search failed final one-operation minimality certification")
        certification.append(dict(**candidate, request_id=response["call_id"]))
    repaired = evaluate(current, purpose="repair", variant="repaired")
    if repaired["classification"] != "pass":
        raise RuntimeError("minimized regression does not pass with repaired firmware")
    return dict(seed=canonical(seed), final_actions=current, initial_request_id=first["call_id"],
                accepted_steps=accepted, certification=certification,
                final_original_request_id=final_original["call_id"],
                repair_request_id=repaired["call_id"], request_ids_by_purpose=groups)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--algorithm", choices=("ordinary", "event_priority"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    plan_path = ROOT / "experiments/witness_reduction/plan.json"
    if hashlib.sha256(plan_path.read_bytes()).hexdigest() != PLAN_SHA:
        raise ValueError("frozen plan changed")
    plan = json.loads(plan_path.read_text())
    start = time.monotonic()
    oracle = ReplayOracle(args.output, source_root=ROOT)
    result = reduce_history(oracle, plan["seed"], args.algorithm,
                            plan["budget"]["maximum_uncached_replays_per_algorithm"])
    summary = dict(initial_size=size(plan["seed"]), final_size=size(result["final_actions"]),
                   total_replays=oracle.execution_count, total_requests=oracle.request_count,
                   total_cache_hits=oracle.cache_hits, wall_seconds=time.monotonic() - start)
    for purpose, ids in result["request_ids_by_purpose"].items():
        requests = [r for r in oracle.requests if r["call_id"] in ids]
        summary[purpose + "_replays"] = sum(not r["cache_hit"] for r in requests)
        summary[purpose + "_cache_hits"] = sum(r["cache_hit"] for r in requests)
        summary[purpose + "_seconds"] = sum(r["elapsed_s"] for r in requests)
    receipt = oracle.finish()
    result.update(schema="witness-reduction-result-v1", algorithm=args.algorithm,
                  plan_sha256=PLAN_SHA, summary=summary, source_unchanged=receipt["source_unchanged"])
    save(oracle.output / "result.json", result)
    save(oracle.output / "witness.json", result["final_actions"])
    print(json.dumps(dict(algorithm=args.algorithm, output=str(oracle.output), **summary)), flush=True)


if __name__ == "__main__":
    main()
