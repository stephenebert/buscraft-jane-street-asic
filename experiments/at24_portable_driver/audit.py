"""Saved-pin/IPC audit; imports no executing fixture, device model or driver."""
from copy import deepcopy

from tools.audit_eeprom_breakpoint_traces import Decoded, input_provenance, responses, model_timing
from tools.at24_candidate_contract import _provenance, _response_evidence

CASES = {
    "instant_ready": ("instant", None),
    "normal_busy": ("busy", None),
    "permanently_busy": ("busy", "stuck_busy_fixed"),
}


def audit_case(row, trace):
    checks = 0

    def require(value, message):
        nonlocal checks
        checks += 1
        if not value:
            raise ValueError(message)

    spec, runtime = row["spec"], row["runtime"]
    case = spec["id"]
    require(case in CASES and (spec["selected"], spec["control"]) == CASES[case]
            and spec["mode"] == "paired" and spec["delay"] == 0, "case contract changed")
    begin, end = runtime["begin_cycle"], runtime["begin_cycle"] + runtime["elapsed_clocks"]
    require(type(begin) is int and begin >= 0 and type(end) is int and 0 < end-begin < 262144,
            "invalid execution clock budget")
    require(runtime["end_status"]["fault"] is False and runtime["end_status"]["error"] is False
            and runtime["released"] is True and runtime["controller_completed"] is True,
            "core fault or incomplete/released bus state")
    require(trace["case_id"] == case and trace["failure"] is None
            and trace["helper_returncode"] == 0, "native or fixture execution failed")
    wire = Decoded(trace["transitions"])
    require(not wire.violations and wire.violations == trace["wire_violations"], "wire violation")
    require(wire.setups == trace["sample_setups"] and wire.holds == trace["target_holds"],
            "independent timing decoder disagrees")
    require(all("ack" in packet for packet in wire.bytes), "incomplete wire byte")
    require(wire.transitions[-1]["target_enable"] == 0 and wire.keys[-1][0] <= end,
            "pins not released or trace exceeds runtime")
    for measurements in (wire.setups, wire.holds):
        values = [item["clocks"] for item in measurements if item["clocks"] is not None]
        require(values and min(values) >= 6, "six-clock setup/hold not met")
    _provenance(trace, wire)
    first_disagreement = _response_evidence(trace, wire, dict(selected=spec["selected"]))
    combined = dict(spec, **runtime)
    combined.update({key: row[key] for key in ("public_rx", "first_reply_divergence", "selected_model", "retired")})
    mapping, outbound, write_stop = input_provenance(combined, trace, wire)
    timing = responses(combined, trace, wire, mapping, outbound, write_stop)
    model_timing(combined, trace, write_stop, timing)
    require(wire.events == [event for event in trace["wire_events"]
                            if event["event"] in ("start", "stop", "byte")],
            "decoder/observer event mismatch")

    groups, pending = [], []
    for segment in wire.segments:
        require(segment["trailing_boundary_bits"] == ([0] if "stop_cycle" in segment else [1]),
                "unexpected trailing wire clocks")
        pending.append(segment)
        if "stop_cycle" in segment:
            groups.append(pending)
            pending = []
    require(not pending and len(groups) == len(row["transfers"])
            == len(trace["controller_events"]), "incomplete/unbound wire transfers")
    io = []
    for segments, transfer, events in zip(groups, row["transfers"], trace["controller_events"]):
        request = transfer["request"]
        require(request["addr"] == 0x50 and request["op"] in ("write", "write_read"),
                "unsupported native transaction")
        require(request["tx"] == ([3, 0xCA] if request["op"] == "write" else [3]),
                "unsupported native payload")
        acks, sampled = [], []
        for segment in segments:
            reading = bool(segment["bytes"][0] & 1)
            acks.extend(segment["acks"][:1] if reading else segment["acks"])
            if reading:
                sampled.extend(segment["bytes"][1:])
        result = -5 if 1 in acks else 0
        if result:
            require(len(segments) == 1 and segments[0]["bytes"] == [0xA0]
                    and acks == [1] and not sampled, "traffic continued after address NACK")
        elif request["op"] == "write":
            require(len(segments) == 1 and segments[0]["bytes"] == [0xA0, 3, 0xCA]
                    and acks == [0, 0, 0] and not sampled, "write wire shape differs")
        else:
            require(request["read_len"] == 1 and len(segments) == 2
                    and segments[0]["bytes"] == [0xA0, 3]
                    and segments[1]["bytes"] == [0xA1, 0xCA]
                    and segments[1]["acks"] == [0, 1] and acks == [0, 0, 0],
                    "read wire shape/value differs")
        require(transfer["wire"] == segments and transfer["result"] == result
                and transfer["sampled_acks"] == acks and transfer["sampled_read_bytes"] == sampled,
                "transfer receipt disagrees with independent decoder")
        observed_acks, observed_bits = [], []
        for event in events:
            if event["event"] in ("sample_ack", "sample_read") and "bit" in event:
                state = wire.state(event["cycle"], before_controller=True)
                require(state["resolved"] & 2 and state["resolved"] & 1 == event["bit"],
                        "controller sample lacks matching pin evidence")
                (observed_acks if event["event"] == "sample_ack" else observed_bits).append(event["bit"])
        values = [sum(bit << (7-i) for i, bit in enumerate(observed_bits[start:start+8]))
                  for start in range(0, len(observed_bits), 8)]
        require(len(observed_bits) % 8 == 0 and observed_acks == acks and values == sampled,
                "controller samples disagree with decoded complete bytes")
        require(events[-1]["event"] == "completed"
                and events[-1]["cycle"] == transfer["completed_cycle"] >= segments[-1]["stop_cycle"],
                "callback returned before observed STOP/controller completion")
        io.append(dict(request=request, result=result, byte=sampled[0] if sampled else 0,
                       cycle=transfer["completed_cycle"], start=segments[0]["start_cycle"], segments=segments))

    require(io and io[0]["request"]["op"] == "write" and io[0]["result"] == 0,
            "missing initial successful write")
    require(sum(item["request"]["op"] == "write" for item in io) == 1, "unexpected extra write")
    stop = io[0]["segments"][-1]["stop_cycle"]
    require(stop == write_stop, "write STOP binding differs")

    pending, final, advance = None, None, None
    previous, matched, requests, sleeps = begin, 0, 0, []
    for entry in trace["driver_ipc"]:
        cycle = entry["cycle"]
        require(type(cycle) is int and previous <= cycle <= end and final is None,
                "invalid native IPC ordering")
        previous = cycle
        if entry["direction"] == "request":
            require(pending is None, "overlapping native requests")
            if entry["payload"]["op"] == "final":
                final = entry["payload"]
            else:
                pending = entry
                requests += 1
        elif entry["direction"] == "scheduler":
            require(pending is not None and pending["payload"]["op"] == "sleep" and advance is None,
                    "delay without a native request")
            duration = pending["payload"]["request_ms"]
            require(type(duration) is int and 0 <= duration <= 10
                    and entry["requested_ms"] == duration
                    and entry["actual_clocks"] == duration*20000 == cycle-pending["cycle"],
                    "requested delay was not honored in real RTL clocks")
            advance = entry
        elif entry["direction"] == "reply":
            require(pending is not None, "reply without request")
            op, now = pending["payload"]["op"], (cycle-begin)//20000
            if op == "sleep":
                require(advance is not None and advance["cycle"] == cycle
                        and entry["payload"] == "SLEEP %d" % now, "delay reply clock differs")
                sleeps.append(deepcopy(advance))
                advance = None
            else:
                require(op in ("write", "write_read") and matched < len(io), "unknown/unbound native IO")
                transfer = io[matched]
                require(pending["payload"] == transfer["request"] and pending["cycle"] < transfer["start"]
                        and cycle == transfer["cycle"]
                        and entry["payload"] == "IO %d %d %d" % (transfer["result"], now, transfer["byte"]),
                        "native IO reply differs from actual sampled wire or clock")
                matched += 1
            pending = None
        else:
            raise ValueError("unknown IPC direction")
    require(pending is None and advance is None and matched == len(io) and final == trace["driver_final"]
            and final is not None and requests <= 256, "incomplete native result/traffic")
    reads = [item for item in io if item["request"]["op"] == "write_read"]
    require(reads and all(final[name] == 0 for name in ("type_ret", "address_ret", "init_ret", "deinit_ret"))
            and final["variant"] == "libdriver-complete", "driver did not complete its public API sequence")
    require(final["write_attempts"] == 1 and final["read_attempts"] == len(reads)
            and final["sleep_calls"] == len(sleeps) and final["requests"] == requests
            and final["virtual_ms"] == (end-begin)//20000, "native counters/clock mismatch")
    expected_error = case == "permanently_busy"
    reasons = []
    if final["write_ret"] != 0:
        reasons.append("public write failed")
    if final["read_ret"] != (1 if expected_error else 0):
        reasons.append("public read result violates the declared readiness contract")
    expected_byte = 0x35 if expected_error else 0xCA
    if final["read_byte"] != expected_byte:
        reasons.append("public read buffer violates the declared readiness contract")
    if final["read_ret"] == 0 and (reads[-1]["result"] != 0 or final["read_byte"] != reads[-1]["byte"]):
        reasons.append("driver invented success or data unsupported by sampled pins")
    return dict(case_id=case, checks=checks, passed=not reasons, failures=reasons,
                final=deepcopy(final), delays=sleeps, elapsed_clocks=end-begin,
                first_disagreement=first_disagreement,
                decoded_transfers=len(io), read_transport_results=[r["result"] for r in reads],
                minimum_setup_clocks=min(r["clocks"] for r in wire.setups if r["clocks"] is not None),
                minimum_hold_clocks=min(r["clocks"] for r in wire.holds if r["clocks"] is not None))


def corruption_controls(rows, traces):
    """Reject bad saved evidence or diagnose its fabricated behavioral result."""
    controls = []
    for name, index, mutate in (
        ("wrong_final_byte", 0, lambda t: t["driver_final"].update(read_byte=0xAB)),
        ("invented_busy_success", 2, lambda t: t["driver_final"].update(read_ret=0)),
        ("shortened_delay", 0, lambda t: next(e for e in t["driver_ipc"] if e["direction"] == "scheduler").update(actual_clocks=1)),
        ("corrupted_model_input", 0, lambda t: next(e for e in t["model_history"] if e["kind"] == "byte").update(value=0xA2)),
    ):
        trace = deepcopy(traces[index])
        mutate(trace)
        # Keep final IPC and summary consistent for behavioral-result controls;
        # the independent wire binding, rather than a redundant copy, must reject.
        if name in ("wrong_final_byte", "invented_busy_success"):
            trace["driver_ipc"][-1]["payload"] = deepcopy(trace["driver_final"])
        try:
            observed = audit_case(rows[index], trace)
            rejected = not observed["passed"]
            reason = "; ".join(observed["failures"])
        except (ValueError, KeyError, TypeError, IndexError) as error:
            rejected, reason = True, str(error)
        if not rejected:
            raise ValueError("Auditor accepted corrupted receipt: " + name)
        controls.append(dict(name=name, rejected=True, reason=reason))
    return controls
