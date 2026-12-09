"""Fixed simulation-only test of hidden failure after custom echo recovery."""

from collections import Counter
import copy
import hashlib
import json
from pathlib import Path
import time

from byte_population_reference import EchoHost, pack, simulate, step_echo, unpack
from recovery_frontier_adapter import compare


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "results/population_recovery_gate.json"
N, D, L, H, Q = 64, 2, 2, 70, 140
PAYLOADS = (0, 255, 105, 165)
POLICIES = ("release", "stop", "nine_clocks_stop")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def recovery(policy):
    host = []
    if policy == "nine_clocks_stop":
        for _ in range(9):
            host += [1] * H + [3] * H
    if policy in ("stop", "nine_clocks_stop"):
        host += [0] * H + [2] * H + [3] * H
    return host + [3] * Q


def waveform(width, interrupt, policy, payload):
    initial = EchoHost(H)
    initial.frame(165)
    start = 9 * H + H // 2
    initial.host[start:start + width] = [initial.host[start] & 1] * width
    before = initial.host[:interrupt * H] + recovery(policy)
    probe = EchoHost(H)
    probe.frame(payload)
    checks = []
    for item in probe.checks:
        item = dict(item)
        if "tick" in item:
            item["tick"] += len(before)
        if "ticks" in item:
            item["ticks"] = [t + len(before) for t in item["ticks"]]
        checks.append(item)
    return before + probe.host, len(before) - 1, checks


def evaluate(records, checks):
    observations = []
    for check in checks:
        if check["kind"] == "saved":
            actual = sorted({c >> 18 for c in records[check["tick"]]["contexts"]})
            passed = actual == [check["value"]]
        elif check["kind"] == "ack":
            actual = records[check["tick"]]["pad"] & 1
            passed = actual == check["value"]
        else:
            actual = 0
            for tick in check["ticks"]:
                actual = (actual << 1) | (records[tick]["pad"] & 1)
            passed = actual == check["value"]
        observations.append(dict(check, actual=actual, passed=passed))
    return {
        "all_saved_bytes_correct": all(o["passed"] for o in observations if o["kind"] == "saved"),
        "public_ack_reply_correct": all(o["passed"] for o in observations if o["kind"] != "saved"),
        "observations": observations,
    }


def boundary_state(records, tick):
    final = records[tick]
    quiet = records[tick - Q + 1:tick + 1]
    public_idle = len(quiet) == Q and all(r["pad"] == 3 for r in quiet)
    settled = (final["sample"] == 3 and final["drive"] == 0
               and all(((c >> 2) & 3) == 3 and (c & 3) == 0 for c in final["contexts"]))
    if public_idle and not settled:
        raise AssertionError("quiet interval did not settle filters and drive")
    cohorts = []
    for theta, context in enumerate(final["contexts"], 1):
        if cohorts and cohorts[-1]["context"] == context:
            cohorts[-1]["theta_last"] = theta
        else:
            cohorts.append({"theta_first": theta, "theta_last": theta,
                            "context": context, "decoded": unpack(context)})
    return {"tick": tick, "public_idle_for_140_ticks": public_idle,
            "final_pad": final["pad"], "settled_context_and_drive": settled,
            "distinct_contexts": len(set(final["contexts"])),
            "saved_bytes": sorted({c >> 18 for c in final["contexts"]}),
            "phases": sorted({(c >> 4) & 7 for c in final["contexts"]}),
            "cohorts": cohorts}


def normalization_control():
    # Exercise the code-based argument across all phase/count pairs and
    # deliberately varied saved/shift bytes; this is not a universal proof.
    total = 0
    for value in PAYLOADS:
        results = set()
        for index in range(64):
            context = pack(saved=(37 * index) & 255, shift=(19 * index + 3) & 255,
                           phase=index // 8, count=index % 8, pins=3, drive=0)
            context = step_echo(context, 2)
            fields = unpack(context)
            assert (fields["phase"], fields["count"], fields["drive"]) == (1, 7, 0)
            for bit in range(7, -1, -1):
                data = (value >> bit) & 1
                context = step_echo(context, data)
                context = step_echo(context, 2 | data)
            fields = unpack(context)
            assert fields["saved"] == fields["shift"] == value
            assert (fields["phase"], fields["count"], fields["drive"]) == (2, 7, 0)
            results.add(context)
            total += 1
        assert len(results) == 1
    return {"prior_context_payload_pairs": total, "passed": True,
            "scope": "Direct semantic START plus eight received bits; no injected-state physical simulation or universal formal proof"}


def main():
    sources = [Path(__file__), ROOT / "experiments/recovery_frontier_adapter.py",
               ROOT / "experiments/byte_population_reference.py",
               ROOT / "experiments/causal_frontier.py", ROOT / "experiments/causal_population.py",
               ROOT / "docs/archive/plans/population-recovery-experiment-plan.md"]
    hashes = {str(p.relative_to(ROOT)): digest(p) for p in sources}
    started = time.monotonic()
    report = {"scope": "Custom echo simulation, not I2C or a commercial-device failure",
              "source_sha256": hashes,
              "configuration": {"n": N, "d": D, "l": L, "phase_ticks": H,
                                "quiet_ticks": Q, "xor": 0, "tw": 16},
              "normalization_control": normalization_control(), "cases": [],
              "independent_comparisons": [], "errors": [], "complete": False}

    def save():
        report["elapsed_seconds"] = round(time.monotonic() - started, 3)
        OUTPUT.write_text(json.dumps(report, indent=2) + "\n")

    save()
    try:
        sensitivity_done = False
        for width in (0, 32, 63):
            for interrupt in (10, 20, 32, 40):
                for policy in POLICIES:
                    for payload in PAYLOADS:
                        host, boundary, checks = waveform(width, interrupt, policy, payload)
                        records = simulate(host, N, l=L, d=D, tw=16)
                        assert not any(row["fault_time"] for row in records)
                        state = boundary_state(records, boundary)
                        result = evaluate(records, checks)
                        ident = "w%d-cut%d-%s-next%02x" % (width, interrupt, policy, payload)
                        row = {"id": ident, "width": width, "interrupt_phase": interrupt,
                               "policy": policy, "payload": payload, "ticks": len(host),
                               "host_sha256": hashlib.sha256(bytes(host)).hexdigest(),
                               "boundary": state, "probe": result,
                               "peak_materialized_regions": max(
                                   (r["regions"] for r in records if r["sample_changed"]), default=1),
                               "peak_distinct_contexts": max(len(set(r["contexts"])) for r in records)}
                        row["qualifying_public_failure"] = (state["public_idle_for_140_ticks"]
                                                            and not result["public_ack_reply_correct"])
                        report["cases"].append(row)
                        if not sensitivity_done and result["public_ack_reply_correct"] and result["all_saved_bytes_correct"]:
                            mutated = list(records)
                            reply_tick = next(c for c in checks if c["kind"] == "reply")["ticks"][0]
                            mutated[reply_tick] = dict(records[reply_tick], pad=records[reply_tick]["pad"] ^ 1)
                            assert not evaluate(mutated, checks)["public_ack_reply_correct"]
                            mutated = list(records)
                            saved_tick = next(c for c in checks if c["kind"] == "saved")["tick"]
                            contexts = list(records[saved_tick]["contexts"])
                            contexts[0] ^= 1 << 18
                            mutated[saved_tick] = dict(records[saved_tick], contexts=tuple(contexts))
                            assert not evaluate(mutated, checks)["all_saved_bytes_correct"]
                            report["evaluator_controls"] = {"source_case": ident,
                                "wrong_reply_bit_detected": True, "wrong_receiver_saved_byte_detected": True,
                                "scope": "Copied oracle-record mutations only"}
                            sensitivity_done = True
                print("Checked width=%d interrupt=%d cases=%d" %
                      (width, interrupt, len(report["cases"])), flush=True)
                save()
        assert sensitivity_done and len(report["cases"]) == 144
        cases = report["cases"]
        selected = [cases[0]]
        predicates = [lambda r: r["boundary"]["public_idle_for_140_ticks"] and r["boundary"]["distinct_contexts"] > 1,
                      lambda r: not r["boundary"]["public_idle_for_140_ticks"] and r["boundary"]["final_pad"] != 3,
                      lambda r: len(r["boundary"]["saved_bytes"]) > 1]
        for predicate in predicates:
            found = next((r for r in cases if predicate(r)), None)
            if found and found not in selected:
                selected.append(found)
        failures = [r for r in cases if r["qualifying_public_failure"]]
        for row in failures[:2]:
            if row not in selected:
                selected.append(row)
        assert len(selected) <= 6
        for row in selected:
            host, _, _ = waveform(row["width"], row["interrupt_phase"], row["policy"], row["payload"])
            records = simulate(host, N, l=L, d=D, tw=16)
            report["independent_comparisons"].append(dict(id=row["id"], **compare(host, records, N, D, L)))
            print("Independent frontier comparison " + row["id"], flush=True)
        corrections = []
        for failed in failures:
            for fixed in cases:
                if (fixed["width"], fixed["interrupt_phase"], fixed["payload"]) != (
                        failed["width"], failed["interrupt_phase"], failed["payload"]):
                    continue
                if (fixed["policy"] != failed["policy"] and fixed["boundary"]["public_idle_for_140_ticks"]
                        and fixed["probe"]["public_ack_reply_correct"] and fixed["probe"]["all_saved_bytes_correct"]):
                    corrections.append({"failed": failed["id"], "corrected": fixed["id"]})
        report["summary"] = {
            "cases": len(cases),
            "qualified_idle": sum(r["boundary"]["public_idle_for_140_ticks"] for r in cases),
            "qualified_idle_with_differing_contexts": sum(r["boundary"]["public_idle_for_140_ticks"] and
                                                         r["boundary"]["distinct_contexts"] > 1 for r in cases),
            "qualified_idle_with_differing_saved_bytes": sum(r["boundary"]["public_idle_for_140_ticks"] and
                                                           len(r["boundary"]["saved_bytes"]) > 1 for r in cases),
            "qualified_idle_public_failures": len(failures),
            "qualified_idle_saved_byte_failures": sum(r["boundary"]["public_idle_for_140_ticks"] and
                                                      not r["probe"]["all_saved_bytes_correct"] for r in cases),
            "all_case_public_failures": sum(not r["probe"]["public_ack_reply_correct"] for r in cases),
            "by_policy": {policy: dict(Counter(
                "qualified_idle" if r["boundary"]["public_idle_for_140_ticks"] else "not_qualified_idle"
                for r in cases if r["policy"] == policy)) for policy in POLICIES},
            "corrections": corrections,
            "application_survives": bool(corrections),
            "decision": ("Review qualifying failure/correction; originality remains unestablished" if corrections else
                         "Reject hidden recovery failure as motivation for this unchanged echo population"),
        }
        for path, expected in hashes.items():
            assert digest(ROOT / path) == expected, path
        report["complete"] = True
    except Exception as error:
        report["errors"].append(str(error))
        save()
        raise
    save()
    print(json.dumps(report["summary"], indent=2), flush=True)


if __name__ == "__main__":
    main()
