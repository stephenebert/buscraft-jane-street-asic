#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Audit source-to-recipient GPIO interventions from saved pin/native evidence.

No assembler, peer, native bridge or bench is imported. The existing independent
I2C decoder and live-case auditor are reused unchanged; intervention physics and
native transport correspondence are checked here against the raw observations.
"""
import argparse
import bisect
import copy
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.mcp23017_autonomous import audit as legacy

PLAN_SHA256 = "7398530f520434239f5a7c229c053210ec66fd6a6268d37f05e50b90c4697d57"
# These shared inputs match the retained mcp-autonomous-rtl-01 source manifest.
UNCHANGED = {
    "test/test_programmable_output.py": "8cbcb2ce30e0adc11169c13f26fe96317df033ac67530716dfc3e5308b0346b6",
    "tools/uart_program.py": "17ea53e92102eb2ea312ca3022d5b11db229e1e68b20dde2fb0e62e954cfcb64",
    "tools/protocol_program.py": "34f2ccd64301666c9edc547b50023127f4a7ea2cdf6b378d28c0d5195b160c56",
    "experiments/mcp23017_autonomous/program.py": "4d28b417b0fbfe0303ddb3e79941c7cbc798640c571ebde2bbae0a4a2ee5e107",
    "experiments/mcp23017_autonomous/bench.py": "acb12aed574a870b14d7d65e075960fb9d25e7d93869fbf9121b9e1bef4d27f2",
    "experiments/mcp23017_autonomous/peer.py": "20008bc686f6ad5c282cc01acbf18b9134eca420f6e347d9d2c45906f8c1a0da",
    "experiments/mcp23017_autonomous/tb.v": "8d7460ffe0faf02d6c851af18213ff60817e3f227561b01aafc03f74e9756556",
    "experiments/mcp23017_autonomous/native.py": "d6251a4e9943e42a6577a3614e504aaf7bd734ecbf65d11caec506609d087a21",
    "experiments/mcp23017_autonomous/shim.c": "0c0d70cb8ae5bc3323ba26dbc0639ba06ffa9107c40b516fcc316b7b5abcc7f7",
    "experiments/mcp23017_autonomous/audit.py": "ad00611d9d53164c9ce8e931b2cde5b9081d5a40c6b9e3515b3c11c4a4017979",
}
VARIANTS = ("old", "complete_fix")
COUPLINGS = ("correct", "recipient_bypass_mutant")
CONDITIONS = ("no_event", "before_handler", "during_intfb")
require, sha, edges = legacy.require, legacy.sha, legacy.edges


def json_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def at(rows, t):
    require(rows[0]["t_ps"] <= t <= rows[-1]["t_ps"], "record outside observed interval")
    return rows[bisect.bisect_right([r["t_ps"] for r in rows], t) - 1]


def edge_program(rows, field, origin):
    result = [dict(offset_ps=rows[0]["t_ps"] - origin, value=rows[0][field])]
    result.extend(dict(offset_ps=b["t_ps"] - origin, value=b[field])
                  for a, b in zip(rows, rows[1:]) if a[field] != b[field])
    return result


def native_audit(case, reads, condition):
    """Bind every native reply to decoded bytes or the actual observed IRQ."""
    rows, ipc = case["pin_rows"], case["native_ipc"]
    expected = legacy.expected_case(case["spec"]["variant"], condition)
    require([r["register"] for r in reads] == expected["registers"], "native register path changed")
    require(all(a["t_ps"] <= b["t_ps"] for a, b in zip(ipc, ipc[1:])), "native chronology reversed")
    pending, completed, index = None, None, 0
    requests, returns, notifications, summaries, queries = [], [], [], [], []
    for record in ipc:
        t, payload = record["t_ps"], record["payload"]
        actual = at(rows, t)
        if record["direction"] == "reply":
            require(pending is not None and type(payload) is int, "unmatched native reply")
            if pending["payload"]["kind"] == "read":
                read = reads[index]
                require(pending["t_ps"] <= read["begin_ps"] < read["end_ps"] <= t,
                        "native request/reply does not enclose wire read")
                require(payload == read["value"], "decoded value did not reach native reply")
                completed = pending["payload"]
                index += 1
            else:
                require(payload == 1 - actual["irq_n"], "native IRQ reply differs from actual pin")
            pending = None
            continue
        require(record["direction"] == "request" and isinstance(payload, dict), "bad native record")
        kind = payload["kind"]
        if kind in ("read", "irq_query"):
            require(pending is None and completed is None, "overlapping native request")
            if kind == "read":
                require(index < len(reads) and payload["register"] == reads[index]["register"],
                        "native register differs from decoded pointer")
                require(payload["number"] == index + 1, "native read numbering changed")
                requests.append(payload)
            else:
                require(len(returns) == len(queries) + 1 and payload["invocation"] == len(returns),
                        "IRQ service query not after matching return")
                queries.append(payload)
            pending = record
        elif kind == "read_result":
            require(completed is not None, "native result without completed read")
            require(payload["register"] == completed["register"] and
                    payload["invocation"] == completed["invocation"] and
                    payload["value"] == reads[index - 1]["value"], "native result differs from wire")
            completed = None
        elif kind == "return":
            require(pending is None and completed is None, "return during incomplete read")
            returns.append(record)
        elif kind == "notification":
            require(payload["pin"] == 0, "wrong notified child IRQ")
            notifications.append(payload)
        elif kind == "summary":
            summaries.append(payload)
        else:
            raise ValueError("unknown native record kind: " + str(kind))
    require(pending is None and completed is None and index == len(reads), "native correspondence incomplete")
    require(len(summaries) == 1 and summaries[0] == case["native_final"], "native summary binding failed")
    final = case["native_final"]
    require(all(final[k] == expected[k] for k in ("calls", "delivered", "lock")), "native outcome changed")
    require(final["reads"] == len(reads) and final["irq"] == expected["pending"], "native final state changed")
    require(len(returns) == len(queries) == expected["calls"] and
            len(notifications) == expected["delivered"], "native records do not support summary")
    for i, record in enumerate(returns):
        payload, last = record["payload"], i == len(returns) - 1
        require(payload["invocation"] == i + 1, "native return numbering changed")
        require(payload["delivered"] == (expected["delivered"] if last else 0) and
                payload["lock"] == (expected["lock"] if last else 0), "native return state changed")
        require(payload["cached_gpio"] == int(condition != "no_event" and last and expected["lock"] == 0),
                "native cached GPIO changed")
        if condition == "during_intfb" and case["spec"]["variant"] == "complete_fix" and not last:
            require(at(rows, record["t_ps"])["irq_n"] == 0, "first return did not preserve actual IRQ")
    invocations = ([1] + [2] * 5 if condition == "during_intfb" and
                   case["spec"]["variant"] == "complete_fix" else [1] * len(reads))
    require([r["invocation"] for r in requests] == invocations, "native invocation/read mapping changed")
    if notifications:
        require(notifications[0]["invocation"] == expected["calls"], "notification in wrong invocation")
    require(len(case["transfers"]) == len(reads), "bench transfer count differs from decoded count")
    for transfer, read, request in zip(case["transfers"], reads, requests):
        require(transfer["request"] == request and transfer["sampled_bytes"] == read["bytes"] and
                transfer["acks"] == [0, 0, 0], "bench/native transfer differs from decoded wire")
        require(transfer["begin_ps"] <= read["begin_ps"] < read["end_ps"] <= transfer["end_ps"],
                "decoded transfer outside recorded interval")


def peer_audit(case, reads):
    """Check model event records against independent wire decoding and pin state."""
    events, rows = case["peer_events"], case["pin_rows"]
    require(all(a["t_ps"] <= b["t_ps"] for a, b in zip(events, events[1:])), "peer chronology reversed")
    inputs = [e for e in events if e["kind"] == "input"]
    require(len(inputs) <= 1 and all(e["gpio"] == e["capture"] == e["pending"] == 1 for e in inputs),
            "peer input fixture changed")
    serialized = [e for e in events if e["kind"] == "read_byte"]
    expected_serialized = [(r["register"] + j, value) for r in reads for j, value in enumerate(r["bytes"])]
    require([(e["register"], e["value"]) for e in serialized] == expected_serialized,
            "peer serialized event values differ from decoded bytes")
    for event, read in zip(serialized[::2], reads):
        require(read["data_frame"]["begin_ps"] < event["t_ps"] < read["port_a_end_ps"],
                "peer read preparation outside its wire byte")
    clears = [e for e in events if e["kind"] == "clear"]
    expected_clears = [r for r in reads if r["register"] in (0x10, 0x12)]
    require(len(clears) == len(expected_clears), "peer clear count differs from decoded opportunities")
    for event, read in zip(clears, expected_clears):
        require(event["register"] == read["register"] and event["after"] == 0 and
                abs(event["t_ps"] - read["port_a_end_ps"]) <= 1, "peer clear outside terminal Port A edge")
    gpio, capture, pending, pos = 0, 0xA5, 0, 0
    for row in rows:
        while pos < len(events) and events[pos]["t_ps"] <= row["t_ps"]:
            event = events[pos]
            if event["kind"] == "input":
                gpio, capture, pending = 1, 1, 1
            elif event["kind"] == "clear":
                require(event["before"] == pending, "peer clear prior state disagrees")
                pending = 0
            pos += 1
        require((row["peer_gpio"], row["peer_capture"], row["peer_pending"]) == (gpio, capture, pending),
                "peer state rows disagree with input/clear events")
        require(row["irq_n"] == 1 - pending, "actual IRQ differs from independently reconstructed pending state")
    require(pos == len(events), "peer event extends beyond pin trace")
    return inputs


def outcome(case, reads):
    """Timing-independent full downstream outcome for the declared finite fixture."""
    last = case["pin_rows"][-1]
    return dict(register_reads=[[r["register"], r["value"]] for r in reads],
        native_ipc=[dict(direction=r["direction"], payload=r["payload"]) for r in case["native_ipc"]],
        native_final=case["native_final"],
        peer_events=[{k: v for k, v in event.items() if k != "t_ps"} for event in case["peer_events"]],
        final={k: last[k] for k in ("irq_n", "peer_gpio", "peer_capture", "peer_pending")})


def audit_case(case):
    spec, rows = case["spec"], case["pin_rows"]
    require(spec["variant"] in VARIANTS and spec["condition"] in CONDITIONS and
            spec["coupling"] in COUPLINGS and spec["mode"] in ("live", "cut", "replay"), "unknown case")
    require(spec["half_period_clocks"] == 26 and spec["phase_ns"] == 0, "undeclared cadence/phase")
    require(spec["mode"] == "live" or spec["condition"] == "during_intfb", "undeclared intervention condition")
    require(case["failure"] is None and case["native_returncode"] == 0 and not case["native_stderr"],
            "execution failed; not a causal detection")
    require(len(rows) > 20 and rows[0]["t_ps"] == case["begin_ps"] == case["armed_ps"] and
            rows[-1]["t_ps"] == case["end_ps"], "pin trace boundaries missing")
    require(all(a["t_ps"] < b["t_ps"] for a, b in zip(rows, rows[1:])), "pin timestamps not increasing")
    require(case["end_ps"] - case["begin_ps"] < 4095 * 256 * 50000, "watchdog bound exceeded")
    require(case["end_status"]["running"] == 1 and
            not any(case["end_status"][k] for k in ("done", "fault", "error", "paused")), "ASIC stopped or faulted")
    require({k: case["model_initial"][k] for k in ("gpio", "capture", "pending")} ==
            dict(gpio=0, capture=0xA5, pending=0), "declared peripheral fixture seed changed")
    host = rows[0]["ui_in"], rows[0]["uio_in"] & 15
    for row in rows:
        require(all(type(row[k]) is int and row[k] in (0, 1)
                    for k in legacy.BIT_FIELDS + ("source_gpio", "recipient_gpio", "peer_gpio", "peer_pending")),
                "nonbinary pin/model state")
        require(row["rst_n"] == row["ena"] == 1 and (row["ui_in"], row["uio_in"] & 15) == host,
                "host/reset/enable changed during observation")
        require(row["uio_oe"] & 15 == 8 and row["uio_oe"] >> 4 == 4 and
                row["uio_out"] >> 4 in (0, 4), "ASIC output ownership changed")
        require(row["gpa0"] == row["source_gpio"] == (row["uio_out"] >> 6) & 1,
                "source GPIO is not actual ASIC output")
        require(row["controller_drive"] in range(4) and
                row["scl"] == (row["controller_drive"] >> 1) & 1 and
                row["sda"] == (row["controller_drive"] & 1) * (1 - row["peer_sda_low"]), "bus resolution changed")
        require(row["irq_n"] == 1 - row["peer_irq_low"], "IRQ resolution changed")
        upper = row["sda"] | row["scl"] << 1 | row["source_gpio"] << 2 | row["irq_n"] << 3
        require(row["uio_in"] >> 4 == upper, "actual ASIC input loopback binding changed")
        if spec["mode"] == "live":
            require(row["recipient_gpio"] == row["source_gpio"], "live wire not connected")
        elif spec["mode"] == "cut":
            require(row["recipient_gpio"] == 0, "cut recipient is not clamped")
    frames, reads = legacy.decode(rows)
    require(reads, "no completed legal I2C reads")
    for frame in frames:
        for i, pulse in enumerate(frame["pulses"]):
            high = pulse["fall_ps"] - pulse["rise_ps"]
            require(abs(high - 1300000) <= 1 and high >= 600000, "illegal or changed SCL HIGH")
            if i:
                low = pulse["rise_ps"] - frame["pulses"][i - 1]["fall_ps"]
                require(abs(low - 1300000 * (2 if i % 9 == 0 else 1)) <= 1 and low >= 1300000,
                        "illegal or changed SCL LOW")
    source_edges = edges(rows, "source_gpio", 0, 1)
    require(not edges(rows, "source_gpio", 1, 0) and len(source_edges) == int(spec["condition"] != "no_event"),
            "actual ASIC stimulus event changed")
    require(rows[0]["source_gpio"] == 0 and rows[-1]["source_gpio"] == int(spec["condition"] != "no_event"),
            "source endpoint changed")
    if spec["condition"] == "during_intfb":
        pulses = reads[0]["data_frame"]["pulses"]
        require(reads[0]["value"] == 0 and pulses[20]["fall_ps"] < source_edges[0] < pulses[21]["rise_ps"],
                "source ASIC event missed declared INTFB slot")
    elif spec["condition"] == "before_handler":
        require(source_edges[0] < reads[0]["begin_ps"], "early source event was not early")
    inputs = peer_audit(case, reads)
    effective = spec["condition"] if inputs else "no_event"
    require(effective == "no_event" or source_edges, "peripheral event without source stimulus")
    assertions, releases = edges(rows, "irq_n", 1, 0), edges(rows, "irq_n", 0, 1)
    require(len(assertions) == len(releases) == len(inputs), "IRQ assertion/clear count inconsistent")
    if inputs:
        require(len(source_edges) == 1 and 0 <= inputs[0]["t_ps"] - source_edges[0] <= 1,
                "peripheral event does not align with actual stimulus in this fixture")
        require(0 <= assertions[0] - inputs[0]["t_ps"] <= 600000, "input-to-IRQ exceeds bound")
        captures = [r for r in reads if r["register"] == 0x10]
        require(len(captures) == 1 and 0 <= releases[0] - captures[0]["port_a_end_ps"] <= 600000,
                "IRQ release not tied to decoded INTCAPA clear")
    for i, read in enumerate(reads):
        reg = read["register"]
        value = (int(effective == "before_handler" or effective == "during_intfb" and i > 0) if reg == 0x0E
                 else (0xA5 if effective == "no_event" else 1) if reg == 0x10
                 else int(effective != "no_event") if reg == 0x12 else 0)
        require(read["value"] == value, "decoded register value violates bounded fixture")
    native_audit(case, reads, effective)
    causal_failures = []
    recipient_events = edges(rows, "recipient_gpio", 0, 1)
    if bool(recipient_events) != bool(inputs):
        causal_failures.append("peripheral_input_event_does_not_match_recipient")
    if inputs and not recipient_events and assertions:
        causal_failures.append("IRQ_asserted_while_recipient_remained_low")
    if spec["mode"] == "cut" and (assertions or rows[-1]["peer_gpio"] or rows[-1]["peer_capture"] != 0xA5):
        causal_failures.append("cut_preserved_downstream_GPIO_capture_or_IRQ_effect")
    if inputs and recipient_events:
        require(0 <= inputs[0]["t_ps"] - recipient_events[0] <= 1, "peer input not aligned with recipient event")
    old_result = legacy.audit_case(case) if spec["mode"] == "live" else None
    return dict(id=spec["id"], spec=spec, legal_bus=True, native_correspondence=True,
        legacy_live_passed=old_result is not None, source_events=len(source_edges),
        recipient_events=len(recipient_events), peripheral_events=len(inputs), irq_assertions=len(assertions),
        decoded_reads=len(reads), public_pin_rows=len(rows), native_final=case["native_final"],
        downstream_outcome=outcome(case, reads), causal_failures=causal_failures,
        causal_link_passed=not causal_failures)


def ordinary_comparator(case):
    """Ordinary directed fault-injection table; same raw observations, no verdict reuse.

    This checks expected GPIO/IRQ/notification effects directly. It intentionally
    shares no claim of comparative novelty or speed with the causal audit.
    """
    spec, rows = case["spec"], case["pin_rows"]
    event = spec["condition"] != "no_event" and spec["mode"] != "cut"
    delivered = int(event and (spec["condition"] == "before_handler" or spec["variant"] == "complete_fix"))
    observed = dict(source=int(bool(edges(rows, "source_gpio", 0, 1))),
        recipient=int(bool(edges(rows, "recipient_gpio", 0, 1))),
        irq=int(bool(edges(rows, "irq_n", 1, 0))), gpio=rows[-1]["peer_gpio"],
        capture=rows[-1]["peer_capture"], delivered=case["native_final"]["delivered"],
        final_irq=1 - rows[-1]["irq_n"], lock=case["native_final"]["lock"])
    expected = dict(source=int(spec["condition"] != "no_event"), recipient=int(event), irq=int(event),
        gpio=int(event), capture=1 if event else 0xA5, delivered=delivered, final_irq=0, lock=0)
    differences = {k: dict(expected=expected[k], observed=observed[k]) for k in expected if expected[k] != observed[k]}
    return dict(id=spec["id"], passed=not differences, differences=differences)


def source_audit(directory):
    require(sha(directory / "plan.json") == PLAN_SHA256, "frozen plan changed")
    execution = json.loads((directory / "execution.json").read_text())
    require(execution["returncode"] == 0 and execution["suite_passed"] is True, "simulation did not complete")
    finish = json.loads((directory / "finish.json").read_text())
    require(finish["returncode"] == 0 and finish["sources_unchanged"] is True,
            "runtime source preservation failed")
    manifest = json.loads((directory / "source-manifest.json").read_text())
    required = {"src/project.v", "src/programmable_output.v", "test/test_programmable_output.py",
                "tools/uart_program.py", "tools/protocol_program.py", "LICENSE"}
    required.update("experiments/mcp23017_autonomous/" + name for name in
                    ("program.py", "bench.py", "peer.py", "tb.v", "native.py", "shim.c", "audit.py"))
    required.update("experiments/causal_link/" + name for name in ("plan.json", "bench.py", "run.py"))
    require(set(manifest) == required, "incomplete runtime source snapshot")
    for name, digest in manifest.items():
        require(sha(directory / "source" / name) == digest, "source snapshot changed: " + name)
        require(sha(ROOT / name) == digest, "runtime source changed since execution: " + name)
    require(sha(legacy.__file__) == manifest["experiments/mcp23017_autonomous/audit.py"],
            "active legacy auditor differs from execution source snapshot")
    require(all(manifest[name] == digest for name, digest in UNCHANGED.items()),
            "shared implementation differs from preserved autonomous experiment")
    require(manifest["src/project.v"] == "d761b29cf37bff2ba279a21dd6c356adc9a19d249278ea2dc0afb794e704904c" and
            manifest["src/programmable_output.v"] == "c8301dd599873c0a52191b9777cffdf721e52d1c5760f30e5cb931a39f891f7a",
            "production RTL changed")
    require(manifest["experiments/causal_link/plan.json"] == PLAN_SHA256, "snapshot plan changed")
    native = json.loads((directory / "native/manifest.json").read_text())
    for variant in VARIANTS:
        revision, source_hash, excerpt_hash = legacy.UPSTREAM[variant]
        path, record = directory / "native" / variant, native["variants"][variant]
        require(record["revision"] == revision and record["returncode"] == 0, "native revision/compile changed")
        require(sha(path / "source.c") == record["source_sha256"] == source_hash and
                sha(path / "handler.inc") == record["excerpt_sha256"] == excerpt_hash, "native source/excerpt identity changed")
        require((path / "handler.inc").read_bytes() in (path / "source.c").read_bytes(), "native excerpt not contiguous")
        require(sha(path / "shim.c") == record["shim_sha256"] ==
                manifest["experiments/mcp23017_autonomous/shim.c"], "native shim binding changed")
        require(sha(path / "LICENSE.GPL-2.0") == record["license_sha256"] ==
                "f6b78c087c3ebdf0f3c13415070dd480a3f35d8fc76f3d02180a407c1c812f79", "native license changed")
    return dict(passed=True, manifest_sha256=sha(directory / "source-manifest.json"),
                manifest=manifest, unchanged_prior_shared_inputs=len(UNCHANGED),
                role="provenance only; source hashes do not detect the seeded coupling fault")


def audit(directory):
    directory = Path(directory).resolve()
    provenance = source_audit(directory)
    cases = json.loads((directory / "observations.json").read_text())
    expected = {(v, c, condition, "live") for v in VARIANTS for c in COUPLINGS for condition in CONDITIONS}
    expected |= {(v, c, "during_intfb", mode) for v in VARIANTS for c in COUPLINGS for mode in ("cut", "replay")}
    def key(case):
        s = case["spec"]
        return s["variant"], s["coupling"], s["condition"], s["mode"]
    require(len(cases) == len(expected) == 20 and {key(c) for c in cases} == expected,
            "incomplete or changed experiment matrix")
    require(len({c["spec"]["id"] for c in cases}) == 20, "duplicate case ID")
    by_key, reports = {key(c): c for c in cases}, [audit_case(c) for c in cases]
    by_id = {r["id"]: r for r in reports}
    for case in cases:
        require(json.loads((directory / "cases" / (case["spec"]["id"] + ".json")).read_text()) == case,
                "individual case differs from aggregate")
        s = case["spec"]
        reference = by_key[(s["variant"], "correct", s["condition"], "live")]
        require(case["program_words"] == reference["program_words"], "intervention changed firmware")
        require(edge_program(case["pin_rows"], "source_gpio", case["armed_ps"]) ==
                edge_program(reference["pin_rows"], "source_gpio", reference["armed_ps"]),
                "intervention changed actual source stimulus timing")
        if s["mode"] == "replay":
            replay_audit(directory, case, reference)
            require(by_id[s["id"]]["downstream_outcome"] == by_id[reference["spec"]["id"]]["downstream_outcome"],
                    "replay did not restore full downstream outcome")
        if s["mode"] == "cut":
            cut_prefix_audit(case, reference)
    require(sum(r["legacy_live_passed"] for r in reports) == 12, "not all live cases pass existing audit")
    detected = sorted(r["id"] for r in reports if not r["causal_link_passed"])
    wanted = sorted(c["spec"]["id"] for c in cases if c["spec"]["coupling"] == "recipient_bypass_mutant" and c["spec"]["mode"] == "cut")
    require(detected == wanted and len(detected) == 2, "causal detection differs from frozen expectation")
    comparator = [ordinary_comparator(c) for c in cases]
    ordinary_detected = sorted(r["id"] for r in comparator if not r["passed"])
    controls = corruption_controls(cases, directory)
    return dict(schema="causal-link-independent-audit-v1", passed=True, cases=20, source_binding=provenance,
        legacy_live_cases=12, legal_bus_cases=sum(r["legal_bus"] for r in reports),
        decoded_register_reads=sum(r["decoded_reads"] for r in reports),
        public_pin_rows=sum(r["public_pin_rows"] for r in reports), results=reports,
        functional_causal_detections=detected, ordinary_comparator=dict(results=comparator,
            detections=ordinary_detected, matched=ordinary_detected == detected,
            conclusion=("tie on identical cases and observations" if ordinary_detected == detected
                        else "different detection sets; no superiority inferred")),
        corruption_controls=controls, plan_sha256=PLAN_SHA256, audit_source_sha256=sha(__file__),
        original_decoder_sha256=sha(legacy.__file__), observation_sha256=sha(directory / "observations.json"),
        limitations=["One bounded digital GPIO connection, cadence, phase, peer and two native handler excerpts.",
          "The fault is seeded in a simulation coupling adapter; production RTL is unchanged.",
          "Replay equality concerns the complete downstream outcome, not absolute global simulation timestamps.",
          "The bypass also passes replay because the live source follows the same schedule; the cut distinguishes it.",
          "Conventional directed fault injection achieves the same detections; no new-method or superiority claim.",
          "No silicon, full Linux system, universal causal proof or developer-time measurement."])


def cut_prefix_audit(case, reference):
    """Before the first source transition, only the intended link may differ."""
    fields = ("sda", "scl", "source_gpio", "irq_n", "ui_in", "uio_in", "uio_out", "uio_oe",
              "rst_n", "ena", "controller_drive", "peer_sda_low", "peer_irq_low")
    def prefix(c):
        boundary = edges(c["pin_rows"], "source_gpio", 0, 1)[0]
        return [(r["t_ps"] - c["armed_ps"], tuple(r[f] for f in fields))
                for r in c["pin_rows"] if r["t_ps"] < boundary]
    require(prefix(case) == prefix(reference), "cut changed an unrelated interface before intervention")


def replay_audit(directory, case, reference):
    binding = case["replay_reference"]
    path = directory / binding["path"]
    require(sha(path) == binding["sha256"], "replay reference hash changed")
    record = json.loads(path.read_text())
    require(record["source_case_id"] == binding["source_case_id"] == reference["spec"]["id"],
            "wrong replay source case")
    require(record["alignment"] == "arm-relative" and record["time_unit"] == "ps", "replay unit/alignment changed")
    source = directory / record["source_case_path"]
    require(sha(source) == record["source_case_sha256"] and json.loads(source.read_text()) == reference,
            "replay does not bind actual prior case data")
    require(record["source_armed_ps"] == reference["armed_ps"] and record["source_end_ps"] == reference["end_ps"],
            "replay source boundaries changed")
    require(reference["end_ps"] < case["armed_ps"], "replay reference is not an earlier actual run")
    expected = edge_program(reference["pin_rows"], "source_gpio", reference["armed_ps"])
    require(record["edges"] == expected, "replay waveform was not extracted from actual GPIO")
    require(edge_program(case["pin_rows"], "recipient_gpio", case["armed_ps"]) == expected,
            "recipient waveform does not reproduce recorded GPIO timing")
    alignment = case["replay_alignment"]
    require(alignment["current_armed_ps"] == case["armed_ps"] and
            alignment["source_armed_ps"] == reference["armed_ps"] and alignment["offset_ps"] == 0,
            "replay alignment changed")


def corruption_controls(cases, directory):
    baseline = next(c for c in cases if c["spec"]["variant"] == "complete_fix" and
                    c["spec"]["coupling"] == "correct" and c["spec"]["mode"] == "cut")
    controls = {}
    for name in ("fabricated_recipient", "native_reply", "illegal_scl_timing"):
        altered = copy.deepcopy(baseline)
        if name == "fabricated_recipient":
            altered["pin_rows"][-1]["recipient_gpio"] = 1
        elif name == "native_reply":
            next(r for r in altered["native_ipc"] if r["direction"] == "reply")["payload"] ^= 1
        else:
            frames, _ = legacy.decode(altered["pin_rows"])
            boundary = frames[0]["pulses"][10]["fall_ps"]
            for row in altered["pin_rows"]:
                if row["t_ps"] >= boundary:
                    row["t_ps"] += 50000
            altered["end_ps"] += 50000
        try:
            audit_case(altered)
        except (ValueError, KeyError, IndexError, TypeError) as error:
            controls[name] = dict(rejected=True, reason=str(error))
        else:
            raise ValueError("corrupted observation accepted: " + name)
    labels = []
    for coupling in COUPLINGS:
        original = next(c for c in cases if c["spec"]["variant"] == "complete_fix" and
                        c["spec"]["coupling"] == coupling and c["spec"]["mode"] == "cut")
        renamed = copy.deepcopy(original)
        renamed["spec"]["coupling"] = COUPLINGS[1 - COUPLINGS.index(coupling)]
        original_result, renamed_result = audit_case(original), audit_case(renamed)
        original_ordinary, renamed_ordinary = ordinary_comparator(original), ordinary_comparator(renamed)
        require(original_result["causal_failures"] == renamed_result["causal_failures"] and
                original_ordinary["differences"] == renamed_ordinary["differences"],
                "functional classifier depends on coupling label")
        labels.append(dict(original_label=coupling, relabeled=renamed["spec"]["coupling"],
                           decision_unchanged=True, causal_link_passed=renamed_result["causal_link_passed"],
                           ordinary_passed=renamed_ordinary["passed"]))
    controls["coupling_label_swap"] = dict(passed=True, cases=labels)
    replay = copy.deepcopy(next(c for c in cases if c["spec"]["variant"] == "old" and
                                c["spec"]["coupling"] == "correct" and c["spec"]["mode"] == "replay"))
    reference = next(c for c in cases if c["spec"]["id"] == replay["replay_reference"]["source_case_id"])
    replay["replay_alignment"]["offset_ps"] += 50000
    try:
        replay_audit(directory, replay, reference)
    except (ValueError, KeyError, IndexError, TypeError) as error:
        controls["false_replay_alignment"] = dict(rejected=True, reason=str(error))
    else:
        raise ValueError("false replay alignment accepted")
    return controls


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    require(not args.output.exists(), "refusing to overwrite an existing audit")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    source_copy = args.output.parent / (args.output.stem + "-source.py")
    require(not source_copy.exists(), "refusing to overwrite an auditor source snapshot")
    source_copy.write_bytes(Path(__file__).read_bytes())
    try:
        report = audit(args.directory)
    except (ValueError, KeyError, IndexError, TypeError) as error:
        report = dict(schema="causal-link-independent-audit-v1", passed=False, error=str(error),
                      audit_source_sha256=sha(__file__))
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: report[k] for k in ("passed", "cases", "legacy_live_cases", "functional_causal_detections", "error") if k in report}))
    raise SystemExit(0 if report["passed"] else 1)
