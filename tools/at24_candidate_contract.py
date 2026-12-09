"""Check a candidate AT24 helper against saved public-pin evidence.

This is a bounded, one-byte regression contract, not a general I2C or Zephyr
validator. Only the independent saved-transition decoder is imported; neither
the device model nor a simulator is executed. Failed evidence is never edited.
"""

from copy import deepcopy

from tools.audit_eeprom_breakpoint_traces import Decoded


CLOCKS_PER_MS = 20000
WRITE_CLOCKS = 40000
CASE_CONTRACTS = {
    "instant_ready": dict(selected="instant", sleep_ms=5, control=None),
    "normal_wakeup": dict(selected="busy", sleep_ms=1, control=None),
    "delayed_wakeup": dict(selected="busy", sleep_ms=5, control=None),
    "permanently_busy": dict(selected="busy", sleep_ms=5, control="stuck_busy_fixed"),
}


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _integer(value):
    return type(value) is int


def _groups(wire):
    groups, pending = [], []
    for segment in wire.segments:
        _require(segment["bytes"] and len(segment["bytes"]) == len(segment["acks"]),
                 "empty or incompletely acknowledged wire segment")
        pending.append(segment)
        if "stop_cycle" in segment:
            groups.append(pending)
            pending = []
    _require(not pending, "unfinished wire transaction")
    _require(all("ack" in packet for packet in wire.bytes), "incomplete wire byte")
    return groups


def _transfer(request, segments):
    op = request["op"]
    _require(op in ("write", "write_read") and request.get("addr") == 0x50,
             "unsupported native I/O address or operation")
    expected = [3, 0xCA] if op == "write" else [3]
    _require(request.get("tx") == expected, "native offset/data differs from one-byte fixture")
    if op == "write_read":
        _require(type(request.get("read_len")) is int and request["read_len"] == 1,
                 "unsupported native read length")
    for segment in segments:
        _require(segment["trailing_boundary_bits"] == ([0] if "stop_cycle" in segment else [1]),
                 "unexpected trailing clocks at STOP/repeated START")
    if len(segments) == 1 and segments[0]["bytes"] == [0xA0] and segments[0]["acks"] == [1]:
        return -5, 0
    if op == "write":
        _require(len(segments) == 1 and segments[0]["bytes"] == [0xA0, 3, 0xCA]
                 and segments[0]["acks"] == [0, 0, 0], "wire write differs from native request")
        return 0, 0
    _require(len(segments) == 2 and segments[0]["bytes"] == [0xA0, 3]
             and segments[0]["acks"] == [0, 0] and len(segments[1]["bytes"]) == 2
             and segments[1]["bytes"][0] == 0xA1 and segments[1]["acks"] == [0, 1],
             "wire random read differs from native request or controller NACK")
    return 0, segments[1]["bytes"][1]


def _ipc(trace, wire, runtime, contract):
    groups = _groups(wire)
    pending = final = scheduler = None
    requests = sleeps = matched = 0
    io = []
    previous = runtime["begin_cycle"]
    final_cycle = None
    for entry in trace["driver_ipc"]:
        cycle = entry["cycle"]
        _require(_integer(cycle) and previous <= cycle <= runtime["begin_cycle"] + runtime["elapsed_clocks"],
                 "native IPC timestamp is invalid or out of order")
        previous = cycle
        _require(final is None, "native IPC continues after final report")
        direction = entry["direction"]
        if direction == "request":
            _require(pending is None, "native request arrived before the preceding reply")
            payload = entry["payload"]
            _require(isinstance(payload, dict), "native request is not an object")
            op = payload["op"]
            _require(op in ("time", "sleep", "write", "write_read", "final"),
                     "unsupported native request")
            if op == "final":
                final, final_cycle = payload, cycle
            else:
                pending = entry
                requests += 1
                _require(requests <= 256, "native request budget exceeded")
        elif direction == "scheduler":
            _require(pending is not None and pending["payload"] == {"op": "sleep", "request_ms": 1}
                     and scheduler is None, "scheduler advance lacks one pending native sleep")
            _require(entry["requested_ms"] == 1
                     and _integer(entry["actual_clocks"])
                     and entry["actual_clocks"] == contract["sleep_ms"] * CLOCKS_PER_MS
                     and cycle - pending["cycle"] == entry["actual_clocks"],
                     "scheduler did not advance the declared actual sleep interval")
            scheduler = entry
        elif direction == "reply":
            _require(pending is not None and isinstance(entry["payload"], str),
                     "native reply lacks a pending request")
            request = pending["payload"]
            op, now = request["op"], (cycle - runtime["begin_cycle"]) // CLOCKS_PER_MS
            words = entry["payload"].split()
            if op == "time":
                _require(words == ["TIME", str(now)], "native clock reply differs from pin cycles")
            elif op == "sleep":
                _require(scheduler is not None and scheduler["cycle"] == cycle
                         and words == ["SLEEP", str(now)], "native sleep reply lacks the saved clock advance")
                sleeps += 1
                scheduler = None
            else:
                _require(matched < len(groups), "native I/O reply has no complete wire transaction")
                segments = groups[matched]
                _require(pending["cycle"] < segments[0]["start_cycle"]
                         and cycle >= segments[-1]["stop_cycle"],
                         "wire transaction is outside its native request/reply interval")
                result, byte = _transfer(request, segments)
                _require(words == ["IO", str(result), str(now), str(byte)],
                         "native I/O reply disagrees with decoded ACK/data")
                io.append(dict(request=deepcopy(request), result=result, byte=byte,
                               request_cycle=pending["cycle"], reply_cycle=cycle,
                               segments=deepcopy(segments)))
                matched += 1
            pending = None
        else:
            raise ValueError("unsupported native IPC direction")
    _require(pending is None and scheduler is None and final is not None,
             "native invocation did not finish its request/reply sequence")
    _require(matched == len(groups), "wire transaction has no corresponding native I/O reply")
    _require(final == trace["driver_final"], "final native IPC differs from the reported result")
    _require(final.get("op") == "final", "native final marker missing")
    return dict(io=io, requests=requests, sleeps=sleeps, final=final, final_cycle=final_cycle)


def _provenance(trace, wire):
    history = trace["model_history"]
    _require(isinstance(history, list), "model history is not a list")
    _require([r["index"] for r in history] == list(range(len(history))),
             "model history indices are not consecutive")
    _require(all(_integer(r["cycle"]) for r in history)
             and [r["cycle"] for r in history] == sorted(r["cycle"] for r in history),
             "model input times are invalid or out of order")
    _require(all(r["kind"] in ("start", "stop", "byte", "master_ack") for r in history),
             "unexpected model-history operation or aborted session")
    for kind in ("start", "stop"):
        observed = [r for r in history if r["kind"] == kind]
        physical = [r["cycle"] for r in wire.events if r["event"] == kind]
        _require([r["cycle"] for r in observed] == physical
                 and all(r["source"] == "frontend_and_observed_" + kind and r["value"] is None for r in observed),
                 "model " + kind + " observations differ from physical boundaries")
    for kind, packets in (("byte", [p for p in wire.bytes if not p["target_data"]]),
                          ("master_ack", [p for p in wire.bytes if p["target_data"]])):
        observed = [r for r in history if r["kind"] == kind]
        _require(len(observed) == len(packets), "model/decoded " + kind + " counts differ")
        for event, packet in zip(observed, packets):
            expected = packet["value"] if kind == "byte" else packet["ack"]
            _require(event["source"] == "public_rx" and event["value"] == expected,
                     "model input is not supported by decoded public pins")
            if kind == "byte":
                _require(packet["eighth_fall"] <= event["cycle"] < packet["ack_cycle"],
                         "model byte observation is outside the completed-byte response window")
            else:
                _require(expected == 1 and event["cycle"] >= packet["ack_fall"],
                         "controller NACK observation precedes the wire sample")


def _response_evidence(trace, wire, contract):
    rows = trace["responses"]
    _require(isinstance(rows, list) and len(rows) == len(wire.bytes),
             "response records do not cover each decoded byte")
    first, identifiers = None, set()
    for row, packet in zip(rows, wire.bytes):
        proposal, grant = row["proposal"], row["grant"]
        kind = "read" if packet["target_data"] else "ack"
        candidates = proposal["candidates"]
        _require(isinstance(candidates, (list, tuple)) and 1 <= len(candidates) <= 2,
                 "invalid candidate response list")
        names = [p[0] for p in candidates]
        _require(len(set(names)) == len(names) and all(n in ("instant", "busy") for n in names)
                 and all(_integer(p[1]) and 0 <= p[1] <= (255 if kind == "read" else 1) for p in candidates),
                 "invalid candidate model or response")
        divergent = len({p[1] for p in candidates}) > 1
        _require(proposal["kind"] == grant["kind"] == kind
                 and row["divergent"] is divergent, "response kind or disagreement marker is inconsistent")
        _require(_integer(proposal["identifier"]) and proposal["identifier"] not in identifiers,
                 "response proposal identifiers are invalid or reused")
        identifiers.add(proposal["identifier"])
        _require(grant["proposal_id"] == proposal["identifier"], "grant refers to another response")
        cycles = [proposal["cycle"], row["authorized_cycle"], row["launch_cycle"]]
        _require(all(_integer(v) for v in cycles) and cycles == sorted(cycles)
                 and row["cycle"] == proposal["cycle"] and grant["cycle"] == row["authorized_cycle"],
                 "proposal, authorization and launch times disagree")
        sample = packet["bit_cycles"][0] if kind == "read" else packet["ack_cycle"]
        _require(row["launch_cycle"] <= sample, "wire response predates its recorded authorization")
        value = packet["value"] if kind == "read" else packet["ack"]
        _require(grant["value"] == value, "granted response differs from independently decoded wire")
        if divergent:
            _require(row["selected"] == contract["selected"]
                     and dict(candidates)[contract["selected"]] == value,
                     "disagreement selected the wrong declared device interpretation")
            if first is None:
                first = dict(cycle=proposal["cycle"], kind=kind,
                             candidates=deepcopy(candidates), selected=row["selected"],
                             proposal_id=proposal["identifier"], authorized_cycle=row["authorized_cycle"],
                             launch_cycle=row["launch_cycle"], observed_byte=packet["value"])
    return first


def _behavior(case_id, native, wire, runtime):
    final, io = native["final"], native["io"]
    writes = [r for r in io if r["request"]["op"] == "write"]
    reads = [r for r in io if r["request"]["op"] == "write_read"]
    _require(len(writes) == 1 and io[0] is writes[0] and writes[0]["result"] == 0,
             "candidate must perform the initial successful one-byte write once")
    _require(bool(reads), "candidate returned without observing a native read transaction")
    for field, expected in (("write_ret", 1), ("write_attempts", len(writes)),
                            ("read_attempts", len(reads)), ("sleep_calls", native["sleeps"]),
                            ("requests", native["requests"])):
        _require(type(final.get(field)) is int and final[field] == expected,
                 "native final " + field + " differs from actual callbacks")
    _require(final.get("read_called") is True, "native final says the read was not invoked")
    _require(type(final.get("virtual_ms")) is int
             and final["virtual_ms"] == (native["final_cycle"] - runtime["begin_cycle"]) // CLOCKS_PER_MS,
             "native final clock differs from actual pin cycles")
    _require(type(final.get("read_ret")) is int and final["read_ret"] == reads[-1]["result"],
             "candidate final read status is not supported by its last observed read")
    expected_buffer = reads[-1]["byte"] if reads[-1]["result"] == 0 else 0x35
    _require(type(final.get("read_byte")) is int and final["read_byte"] == expected_buffer,
             "candidate read buffer is not supported by wire data or preserved initial byte")
    expected_ret, expected_byte = (-5, 0x35) if case_id == "permanently_busy" else (0, 0xCA)
    _require(final["read_ret"] == expected_ret and final["read_byte"] == expected_byte,
             ("candidate did not retry successfully after the delayed wakeup; a valid read of CA is required"
              if case_id == "delayed_wakeup" else
              "candidate outcome does not satisfy the declared readiness/fault condition"))


def _device_timing(case_id, native):
    writes = [r for r in native["io"] if r["request"]["op"] == "write"]
    _require(len(writes) == 1 and writes[0]["result"] == 0, "missing unique successful programming write")
    ready = writes[0]["segments"][-1]["stop_cycle"] + WRITE_CLOCKS
    for transfer in native["io"]:
        if transfer["request"]["op"] != "write_read":
            continue
        address = transfer["segments"][0]
        busy = (case_id == "permanently_busy" or
                (case_id != "instant_ready" and address["byte_cycles"][0] < ready))
        _require(address["acks"][0] == int(busy),
                 "decoded address reply violates the declared programming-time behavior")
        if not busy:
            _require(transfer["result"] == 0 and transfer["byte"] == 0xCA,
                     "ready device did not supply the programmed byte on the decoded wire")


def assess_case(spec, trace, runtime):
    """Return a JSON-compatible verdict; malformed or incomplete evidence fails.

    Runtime/evidence failures are kept distinct from completed-but-wrong helper
    behavior. They can be caused by a candidate or the harness, so the label
    deliberately does not assign infrastructure blame. No fixed retry count or
    breakpoint occurrence is required. The caller separately binds source files.
    """
    result = dict(case_id=spec.get("id") if isinstance(spec, dict) else None,
                  passed=False, verdict="execution_or_evidence_failure", failures=[],
                  observed={}, first_disagreement=None, independently_decoded_wire=None)

    def stage(code, category, function):
        try:
            return function()
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError) as error:
            result["failures"].append(dict(code=code, category=category, message=str(error)))
            return None

    def inputs():
        _require(isinstance(spec, dict) and spec.get("id") in CASE_CONTRACTS, "unknown case identifier")
        _require(isinstance(trace, dict) and isinstance(runtime, dict), "trace/runtime must be objects")
        contract = CASE_CONTRACTS[spec["id"]]
        for key, expected in contract.items():
            _require(key not in spec or (type(spec[key]) is type(expected) and spec[key] == expected),
                     "case configuration disagrees with declared " + key)
        _require(_integer(runtime["begin_cycle"]) and runtime["begin_cycle"] >= 0
                 and _integer(runtime["elapsed_clocks"]) and 0 < runtime["elapsed_clocks"] < 262144,
                 "invalid runtime or core execution bound exceeded")
        for key in ("fault", "error"):
            _require(runtime["end_status"][key] is False, "core " + key + " or missing boolean status")
        _require(runtime["released"] is True, "target pins were not released")
        return contract

    contract = stage("input_contract", "execution_or_evidence", inputs)
    if contract is None:
        return result
    result["observed"] = dict(native_final=deepcopy(trace.get("driver_final")),
                              elapsed_clocks=runtime["elapsed_clocks"],
                              helper_returncode=trace.get("helper_returncode"),
                              execution_error=trace.get("failure"))

    def execution():
        _require(trace["failure"] is None, "candidate/harness execution error: " + str(trace["failure"]))
        _require(type(trace["helper_returncode"]) is int and trace["helper_returncode"] == 0,
                 "native candidate did not exit cleanly")
        _require(trace["helper_stderr"] == "", "native candidate emitted error output")
    stage("execution", "execution_or_evidence", execution)
    wire = stage("decode", "execution_or_evidence", lambda: Decoded(trace["transitions"]))
    if wire is None:
        return result
    result["independently_decoded_wire"] = dict(segments=deepcopy(wire.segments),
        byte_count=len(wire.bytes), transition_count=len(wire.transitions),
        violations=deepcopy(wire.violations), completed_transfers=sum("stop_cycle" in s for s in wire.segments))

    def pin_integrity():
        _require(not wire.violations, "independent pin decoder found authorization/timing violations")
        _require(trace["wire_violations"] == wire.violations, "saved and decoded pin violations differ")
        _require(wire.events == [e for e in trace["wire_events"] if e["event"] in ("start", "stop", "byte")],
                 "saved wire events differ from independently decoded transitions")
        _require(runtime["begin_cycle"] <= wire.transitions[0]["cycle"]
                 and wire.transitions[-1]["cycle"] <= runtime["begin_cycle"] + runtime["elapsed_clocks"],
                 "pin trace extends outside the recorded runtime")
        _require(wire.transitions[-1]["target_enable"] == 0 and wire.transitions[-1]["resolved"] == 3,
                 "final saved pins do not show a released idle bus")
    stage("pin_integrity", "execution_or_evidence", pin_integrity)
    stage("model_input_provenance", "execution_or_evidence", lambda: _provenance(trace, wire))
    result["first_disagreement"] = stage("response_evidence", "execution_or_evidence",
                                         lambda: _response_evidence(trace, wire, contract))
    native = stage("native_wire_consistency", "execution_or_evidence", lambda: _ipc(trace, wire, runtime, contract))
    if native is not None:
        result["observed"].update(write_attempts=sum(r["request"]["op"] == "write" for r in native["io"]),
            read_attempts=sum(r["request"]["op"] == "write_read" for r in native["io"]),
            sleep_calls=native["sleeps"], requests=native["requests"],
            read_results=[dict(result=r["result"], byte=r["byte"], reply_cycle=r["reply_cycle"])
                          for r in native["io"] if r["request"]["op"] == "write_read"])
        stage("device_timing", "execution_or_evidence", lambda: _device_timing(spec["id"], native))
        stage("candidate_behavior", "behavioral", lambda: _behavior(spec["id"], native, wire, runtime))
    result["passed"] = not result["failures"]
    result["verdict"] = ("passed" if result["passed"] else "execution_or_evidence_failure"
                         if any(f["category"] == "execution_or_evidence" for f in result["failures"])
                         else "behavioral_failure")
    return result
