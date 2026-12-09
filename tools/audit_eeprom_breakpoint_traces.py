#!/usr/bin/env python3
"""Independently audit the completed EEPROM experiment's saved pin evidence.

Only Python's standard library is used. No experiment, model, assembler, or
bench is imported, and no simulation or native driver is executed. This is a
bounded audit of the declared one-byte EEPROM workload, not an I2C validator.
The report binds the trace bytes by SHA-256; that binding is not a signature.
"""

import argparse
from bisect import bisect_right
import hashlib
import json
from pathlib import Path
import sys


CLOCKS_PER_MS = 20000
WRITE_CLOCKS = 40000
INITIAL, WRITTEN, OFFSET, ADDRESS = 0x35, 0xCA, 3, 0x50
REJECTIONS = {"early_ack_rejected", "stale_choice_rejected"}


class AuditError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise AuditError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def expected_specs():
    rows = {}
    for driver in ("old", "fixed"):
        for selected in ("instant", "busy"):
            for delay in (0, 4096):
                name = "paired_{}_{}_{}".format(driver, selected, delay)
                rows[name] = ("primary", "paired", driver, selected, delay, 5, None)
            name = "fixed_{}_{}".format(driver, selected)
            rows[name] = ("primary", "fixed", driver, selected, 0, 5, None)
        rows["normal_sleep_" + driver] = (
            "control", "paired", driver, "busy", 0, 1, "normal_sleep")
    for name in ("stuck_busy_fixed", "ready_before_read_fixed",
                 "early_ack_rejected", "stale_choice_rejected"):
        rows[name] = ("control", "paired", "fixed", "busy",
                      40000 if name == "stale_choice_rejected" else 0, 5, name)
    return rows


class Decoded:
    """Decode SCL rising edges, retaining also bytes missing their ninth bit."""

    def __init__(self, transitions):
        require(bool(transitions), "empty transition evidence")
        self.transitions = transitions
        self.keys, self.segments, self.bytes, self.events = [], [], [], []
        self.rises, self.falls, self.setups, self.holds = [], [], [], []
        self.violations = []
        previous, previous_enable = 3, None
        last_sda, last_fall, segment = None, None, None
        bits, bit_cycles, packet = [], [], None
        for row in transitions:
            cycle, stage = row["cycle"], row["stage"]
            require(type(cycle) is int and cycle >= 0, "invalid transition cycle")
            require(stage in ("rtl", "controller"), "unknown transition stage")
            key = (cycle, 0 if stage == "rtl" else 1)
            require(not self.keys or key > self.keys[-1], "transition order is not strict")
            self.keys.append(key)
            for name in ("resolved", "target_output", "target_enable", "controller_drive"):
                require(type(row[name]) is int and 0 <= row[name] <= 3,
                        "invalid two-pin field " + name)
            value, enable, output = row["resolved"], row["target_enable"], row["target_output"]
            require(not (output & enable), "target drove an open-drain pin high")
            require(value == row["controller_drive"] & (~(enable & ~output) & 3),
                    "resolved pins disagree with controller/target drives")
            require(type(row["awaiting_authorization"]) is bool, "invalid response-window flag")
            if row["awaiting_authorization"]:
                if enable & 1:
                    self.violate(cycle, "target SDA driven before response authorization")
                if value & 2:
                    self.violate(cycle, "target clock released before response authorization")
            old_sda, sda = previous & 1, value & 1
            old_scl, scl = bool(previous & 2), bool(value & 2)
            if old_scl and not scl:
                self.falls.append(cycle)
                last_fall = cycle
            if sda != old_sda:
                last_sda = cycle
                if previous_enable is not None and (previous_enable ^ enable) & 1:
                    hold = None if last_fall is None else cycle - last_fall
                    self.holds.append(dict(cycle=cycle, clocks=hold))
                    if scl or hold is None or hold < 6:
                        self.violate(cycle, "target SDA hold below six core clocks after SCL fall")
            boundary = old_scl and scl and sda != old_sda
            if boundary:
                if segment is not None:
                    segment["trailing_boundary_bits"] = list(bits)
                if sda == 0:
                    segment = dict(start_cycle=cycle, bytes=[], acks=[], byte_cycles=[],
                                   trailing_boundary_bits=[])
                    self.segments.append(segment)
                    self.events.append(dict(cycle=cycle, event="start"))
                else:
                    if segment is not None:
                        segment["stop_cycle"] = cycle
                    self.events.append(dict(cycle=cycle, event="stop"))
                    segment = None
                bits, bit_cycles, packet = [], [], None
            elif not old_scl and scl:
                self.rises.append(cycle)
                if segment is not None:
                    setup = None if last_sda is None else cycle - last_sda
                    self.setups.append(dict(cycle=cycle, clocks=setup))
                    if setup is not None and setup < 6:
                        self.violate(cycle, "SDA setup below six core clocks at SCL rise")
                    bits.append(sda)
                    bit_cycles.append(cycle)
                    if len(bits) == 8:
                        value_byte = sum(bit << (7 - n) for n, bit in enumerate(bits))
                        packet = dict(value=value_byte, segment=len(self.segments) - 1,
                                      position=len(segment["bytes"]),
                                      bit_cycles=list(bit_cycles), eighth_cycle=cycle)
                        self.bytes.append(packet)
                    elif len(bits) == 9:
                        require(packet is not None, "ninth clock lacks preceding byte")
                        packet.update(ack=sda, ack_cycle=cycle)
                        segment["bytes"].append(packet["value"])
                        segment["acks"].append(sda)
                        segment["byte_cycles"].append(cycle)
                        self.events.append(dict(cycle=cycle, event="byte",
                                                value=packet["value"], ack=sda))
                        bits, bit_cycles, packet = [], [], None
            previous, previous_enable = value, enable
        for packet in self.bytes:
            for phase, edge in (("eighth", "eighth_cycle"), ("ack", "ack_cycle")):
                if edge in packet:
                    index = bisect_right(self.falls, packet[edge])
                    if index < len(self.falls):
                        packet[phase + "_fall"] = self.falls[index]
            header = next(item for item in self.bytes
                          if item["segment"] == packet["segment"] and item["position"] == 0)
            packet["target_data"] = bool(header["value"] & 1 and packet["position"] > 0)

    def violate(self, cycle, reason):
        if not any(row["reason"] == reason for row in self.violations):
            self.violations.append(dict(cycle=cycle, reason=reason))

    def state(self, cycle, before_controller=False):
        # Controller samples occur before its same-cycle drive update.
        key = (cycle, 0 if before_controller else 1)
        index = bisect_right(self.keys, key) - 1
        require(index >= 0, "sample precedes the first saved state")
        return self.transitions[index]

    def held(self, after_fall, proposal, end):
        candidates = [row for row in self.transitions
                      if after_fall <= row["cycle"] <= proposal
                      and row["target_enable"] == 2 and row["resolved"] == 1]
        require(bool(candidates), "no pre-proposal SCL hold with SDA released")
        start = candidates[0]["cycle"]
        rows = [self.state(start)] + [row for row in self.transitions
                                            if start < row["cycle"] <= end]
        require(all(row["target_enable"] == 2 and row["resolved"] == 1 for row in rows),
                "SCL hold/SDA release was broken before response authorization")
        require(not any(start <= cycle <= end for cycle in self.rises),
                "SCL rose inside the decision hold")
        return dict(start_cycle=start, proposal_cycle=proposal, end_cycle=end,
                    pre_proposal_clocks=proposal - start, total_clocks=end - start)


def compare_trace(case, trace, wire):
    require(trace["case_id"] == case["id"], "trace case identity differs")
    require(trace["failure"] is None and trace["helper_stderr"] == "", "helper/bench failure recorded")
    for key in ("driver_final", "responses", "model_history", "model_states"):
        require(trace[key] == case[key], "report/trace mismatch in " + key)
    require(wire.segments == case["wire"], "edge-decoded segments differ from report")
    actual_events = [row for row in trace["wire_events"]
                     if row["event"] in ("start", "stop", "byte")]
    require(wire.events == actual_events, "edge-decoded events differ from saved observer events")
    require(wire.setups == trace["sample_setups"], "SDA setup measurements differ")
    require(wire.holds == trace["target_holds"], "target SDA hold measurements differ")
    require(wire.violations == trace["wire_violations"], "independently found violations differ")
    for rows, field in ((wire.setups, "minimum_sda_setup_clocks"),
                        (wire.holds, "minimum_target_sda_hold_clocks")):
        values = [row["clocks"] for row in rows if row["clocks"] is not None]
        require(values and min(values) == case[field] and min(values) >= 6,
                "timing minimum differs or violates six-clock requirement: " + field)
    require(case["controller_reset_count"] == 0, "controller reset reported")
    require(0 < case["elapsed_clocks"] < 262144, "whole-case watchdog bound exceeded")
    require(not case["end_status"]["fault"] and not case["end_status"]["error"],
            "core fault/error at case end")
    require(wire.transitions[-1]["cycle"] <= case["begin_cycle"] + case["elapsed_clocks"],
            "trace extends beyond reported case")


def input_provenance(case, trace, wire):
    history, host = trace["model_history"], trace["host_events"]
    require([row["index"] for row in history] == list(range(len(history))),
            "model history indices are not consecutive")
    require([row["cycle"] for row in history] == sorted(row["cycle"] for row in history),
            "model observations are not in physical order")
    rx = [row for row in host if row["event"] == "public_rx"]
    require(rx == case["public_rx"], "public RX differs between report and trace")
    byte_inputs = [row for row in history if row["kind"] == "byte"]
    byte_rx = [row for row in rx if row["label"] != "controller_nack"]
    inbound = [row for row in wire.bytes if not row["target_data"]]
    require(len(byte_inputs) == len(byte_rx) == len(inbound), "wire/RX/model byte counts differ")
    mapping = {}
    for event, sample, packet in zip(byte_inputs, byte_rx, inbound):
        require(event["source"] == "public_rx" and event["value"] == sample["value"]
                == packet["value"] and event["cycle"] == sample["cycle"],
                "model byte does not match public RX and decoded pins")
        require(packet["eighth_fall"] <= event["cycle"], "RX snapshot precedes byte completion")
        require("ack_cycle" not in packet or event["cycle"] < packet["ack_cycle"],
                "RX snapshot follows response ninth clock")
        mapping[event["index"]] = packet
    masters = [row for row in history if row["kind"] == "master_ack"]
    nack_rx = [row for row in rx if row["label"] == "controller_nack"]
    outbound = [row for row in wire.bytes if row["target_data"]]
    require(len(masters) == len(nack_rx) == len(outbound), "master ACK provenance count differs")
    for event, sample, packet in zip(masters, nack_rx, outbound):
        require(event["source"] == "public_rx" and event["value"] == (sample["value"] & 1)
                == packet["ack"] == 1 and event["cycle"] == sample["cycle"]
                >= packet["ack_fall"], "master NACK is not supported by RX and pins")
    for kind in ("start", "stop"):
        observed = [row["cycle"] for row in history if row["kind"] == kind]
        physical = [row["cycle"] for row in wire.events if row["event"] == kind]
        require(observed == physical, "model " + kind + " timestamps differ from physical edges")
        require(all(row["source"] == "frontend_and_observed_" + kind and row["value"] is None
                    for row in history if row["kind"] == kind), "invalid boundary provenance")
    confirmations = [row for row in host if row["event"] == "confirmed_wire_stop"]
    stops = [row["cycle"] for row in wire.events if row["event"] == "stop"]
    require([row["wire_cycle"] for row in confirmations] == stops,
            "wire STOP lacks frontend confirmation")
    pauses = {row["cycle"] for row in host
              if row["event"] == "routine_pause" and row["name"] == "final_stop"}
    require(all(row["cycle"] in pauses and row["cycle"] > row["wire_cycle"]
                for row in confirmations), "STOP confirmation is not a final_stop completion")
    commands = [row for row in host if row["event"] == "command"]
    require(not any(row["command"] == 3 and row["value"] in (0, 1) for row in commands),
            "host STOP/START appeared during the supposedly continuous core session")
    require(all(not row["status"]["fault"] and not row["status"]["error"] for row in commands),
            "host command recorded core fault/error")
    aborts = [row for row in history if row["kind"] == "abort"]
    require(len(aborts) == int(case["id"] in REJECTIONS), "unexpected/missing model abort")
    if aborts:
        require(aborts[0] == history[-1] and aborts[0]["source"] == "host_abort",
                "abort is not final host-originated event")
        require(aborts[0]["cycle"] == case["begin_cycle"] + case["elapsed_clocks"],
                "rejection abort time differs from recorded case end")
    require(all(row["kind"] in ("start", "stop", "byte", "master_ack", "abort")
                for row in history), "unknown model input kind")
    require(wire.segments[0]["bytes"] == [ADDRESS << 1, OFFSET, WRITTEN]
            and wire.segments[0]["acks"] == [0, 0, 0], "initial write differs from declared workload")
    return mapping, outbound, wire.segments[0]["stop_cycle"]


def responses(case, trace, wire, mapping, outbound, write_stop):
    history = trace["model_history"]
    records = trace["responses"]
    deadline = None if case["control"] == "stuck_busy_fixed" else write_stop + WRITE_CLOCKS
    active = [case["selected"]] if case["mode"] == "fixed" else ["instant", "busy"]
    selected, retired, first = None, [], None
    holds, serial, launched, read_index = [], 0, 0, 0
    windows, authorizations = [], []
    revision = 0
    for number, row in enumerate(records):
        proposal, cycle = row["proposal"], row["cycle"]
        event = history[proposal["event_index"]]
        kind = proposal["kind"]
        require(kind in ("ack", "read") and event["kind"] == "byte", "response has wrong input event")
        packet = mapping[event["index"]]
        require(proposal["cycle"] == cycle and event["cycle"] <= cycle,
                "proposal time precedes its public input")
        require(proposal["revision"] == event["index"] + 1 + launched,
                "proposal revision does not cover prior inputs and launches")
        require(proposal["revision"] >= revision, "proposal revision moved backwards")
        revision = proposal["revision"]
        serial += 1
        require(proposal["identifier"] == serial, "proposal serial sequence changed")
        is_address = packet["position"] == 0

        def expected(name, at):
            if kind == "read":
                require(packet["value"] == (ADDRESS << 1) | 1 and is_address,
                        "read response does not follow a read address")
                require(at > write_stop and (name == "instant" or
                        (deadline is not None and at >= deadline)), "read while device still programming")
                return WRITTEN
            if is_address:
                require(packet["value"] >> 1 == ADDRESS, "unexpected EEPROM address")
            busy = (name == "busy" and at > write_stop
                    and (deadline is None or at < deadline))
            return int(is_address and busy)

        candidates = [[name, expected(name, cycle)] for name in active]
        require(proposal["candidates"] == candidates, "candidate values disagree with wire-derived STOP timer")
        divergent = len({value for name, value in candidates}) > 1
        require(row["divergent"] is divergent, "divergence flag differs from candidate values")
        require(row["held_rises"] == bisect_right(wire.rises, cycle), "held rise count differs")
        require(row["decision_delay"] == (case["delay"] if divergent else 0),
                "decision hold length differs from case")
        windows.append(dict(event="response_window", cycle=cycle, kind=kind))
        if divergent:
            require(first is None and kind == "ack" and is_address and cycle > write_stop,
                    "first disagreement is not the post-write address ACK")
            first = proposal
        after_fall = packet["eighth_fall"] if kind == "ack" else packet["ack_fall"]
        if "grant" not in row:
            require(case["id"] in REJECTIONS and number == len(records) - 1 and divergent,
                    "unexpected ungranted response")
            end = cycle if case["id"] == "early_ack_rejected" else history[-1]["cycle"]
            holds.append(wire.held(after_fall, cycle, end))
            require("authorized_cycle" not in row and "launch_cycle" not in row,
                    "rejected response was authorized/launched")
            if case["id"] == "stale_choice_rejected":
                require(deadline is not None and cycle < deadline <= end
                        and end == cycle + 40000 and row.get("stale_rejection"),
                        "stale-choice control did not cross the physical STOP deadline")
                require("ack_cycle" not in packet, "stale response reached a ninth clock")
                require(row["states_after_hold"] == trace["model_states"],
                        "stale rejection final state differs from advanced state")
            else:
                require(packet.get("ack") == 0 and packet["ack_cycle"] > cycle,
                        "early-ACK mutation did not emit an ungranted ACK")
            continue
        grant = row["grant"]
        serial += 1
        require(grant["identifier"] == serial and grant["proposal_id"] == proposal["identifier"]
                and grant["revision"] == proposal["revision"] and grant["kind"] == kind,
                "grant identity/revision does not match proposal")
        authorized, launch = row["authorized_cycle"], row["launch_cycle"]
        require(grant["cycle"] == authorized == cycle + row["decision_delay"]
                and authorized <= launch, "grant/launch timing is inconsistent")
        require([[name, expected(name, authorized)] for name in active] == candidates,
                "grant used candidates stale at authorization")
        if divergent:
            selected = case["selected"]
            retired = [name for name in active if name != selected]
            active = [selected]
        basis = "selected" if selected else ("fixed" if len(active) == 1 else "agreed")
        require(row["selected"] == selected and grant["basis"] == basis,
                "selection was changed or made before reply disagreement")
        require(all(expected(name, launch) == grant["value"] for name in active),
                "grant is stale at launch or does not match active model")
        expiry = (deadline if kind == "ack" and is_address and grant["value"] == 1
                  and active == ["busy"] else None)
        require(grant["expires_at"] == expiry, "grant expiry is not physical write STOP plus 2 ms")
        require(expiry is None or launch + 256 < expiry, "response violated launch expiry margin")
        holds.append(wire.held(after_fall, cycle, launch))
        authorizations.append(dict(event="response_authorized", cycle=launch, kind=kind))
        names = "transmit" if kind == "read" else ("ack" if grant["value"] == 0 else "nack")
        resumes = [row for row in trace["host_events"] if row["event"] == "command"
                   and row["command"] == 3 and row["value"] == 5 and row["start"] == launch]
        require(len(resumes) == 1, "authorization does not immediately precede public RESUME")
        require(any(row["event"] == "routine_launch" and row["name"] == names
                    and row["cycle"] == resumes[0]["cycle"] for row in trace["host_events"]),
                "grant launched the wrong frontend routine")
        if kind == "ack":
            require(packet.get("ack") == grant["value"] and packet["ack_cycle"] > launch,
                    "pin ACK differs from grant or preceded authorization")
        else:
            require(read_index < len(outbound), "authorized read lacks wire data")
            sent = outbound[read_index]
            read_index += 1
            require(sent["value"] == grant["value"] and sent["bit_cycles"][0] > launch
                    and sent["segment"] == packet["segment"],
                    "read byte differs from grant or preceded authorization")
        launched += 1
    require(read_index == len(outbound), "target read data lacks an authorized response")
    require(len(records) == len(mapping) + len(outbound), "not every byte has one response proposal")
    require(first == case["first_reply_divergence"], "reported first divergence differs")
    require(selected == case["selected_model"] and retired == case["retired"],
            "selected/retired models do not persist across transactions")
    require(windows == [row for row in trace["wire_events"] if row["event"] == "response_window"],
            "response windows differ from proposals")
    require(authorizations == [row for row in trace["wire_events"]
                               if row["event"] == "response_authorized"],
            "response authorization events differ from grants")
    return dict(write_stop_cycle=write_stop, programming_deadline=deadline,
                proposals=len(records), launches=launched, decision_holds=holds,
                first_divergence_cycle=None if first is None else first["cycle"])


def model_timing(case, trace, write_stop, timing):
    """Check this workload's memory/deadline and retirement consequences."""
    states = dict(trace["model_states"])
    expected_names = [case["selected"]] if case["mode"] == "fixed" else ["instant", "busy"]
    require(list(states) == expected_names, "final model personality inventory differs")
    end = case["begin_cycle"] + case["elapsed_clocks"]
    selection = next((row["authorized_cycle"] for row in trace["responses"]
                      if row["divergent"] and "grant" in row), None)
    for name, state in states.items():
        as_of = selection if name in case["retired"] else end
        ready = (name == "instant" or (timing["programming_deadline"] is not None
                 and as_of >= timing["programming_deadline"]))
        memory = [INITIAL] * 16
        memory[OFFSET] = WRITTEN if ready else INITIAL
        require(state["memory"] == memory, "model memory does not reflect STOP/timer/retirement")
        require(state["programming"] is (not ready) and state["write_buffer"] is None,
                "model programming state contradicts observed completed write")
        require(state["busy_until"] == (None if ready else timing["programming_deadline"]),
                "model deadline is not based on physical STOP")
        require(state["pending_write"] == (None if ready else [OFFSET, WRITTEN]),
                "pending programming payload differs from observed write")
        if name in case["retired"]:
            require(state["phase"] == "address" and state["pointer"] == OFFSET,
                    "retired personality advanced past the first divergent address")
    require(write_stop < end, "programming STOP follows final observation")


def controller_and_driver(case, trace, wire):
    # Partition physical traffic into native HAL calls using actual STOP edges.
    groups, pending = [], []
    for segment in wire.segments:
        pending.append(segment)
        if "stop_cycle" in segment:
            groups.append(pending)
            pending = []
    transfers = case["transfers"]
    rejected = case["id"] in REJECTIONS
    require(len(groups) == len(transfers), "completed transfer count differs from physical STOPs")
    require(bool(pending) is rejected, "unfinished wire transaction differs from rejection status")
    require(len(trace["controller_events"]) == len(groups) + int(rejected),
            "controller invocation count differs from wire transfers")
    io = []
    for number, (segments, transfer) in enumerate(zip(groups, transfers)):
        require(transfer["wire"] == segments, "transfer record differs from decoded pins")
        request = transfer["request"]
        require(request["addr"] == ADDRESS and request["op"] in ("write", "write_read"),
                "unsupported native HAL request")
        require(request["tx"] == ([OFFSET, WRITTEN] if request["op"] == "write" else [OFFSET]),
                "native request payload differs from declared driver invocation")
        if request["op"] == "write_read":
            require(request["read_len"] == 1, "unsupported native read length")
        acks, read_bytes = [], []
        for segment in segments:
            require(segment["bytes"], "empty completed segment")
            is_read = bool(segment["bytes"][0] & 1)
            acks.extend(segment["acks"][:1] if is_read else segment["acks"])
            if is_read:
                read_bytes.extend(segment["bytes"][1:])
            require(segment["trailing_boundary_bits"] == ([0] if "stop_cycle" in segment else [1]),
                    "unexpected trailing clocks at STOP/repeated START")
        result = -5 if 1 in acks else 0
        require(transfer["sampled_acks"] == acks and transfer["sampled_read_bytes"] == read_bytes
                and transfer["result"] == result, "HAL result differs from pin ACK/read data")
        if result:
            require(len(segments) == 1 and segments[0]["bytes"] == [ADDRESS << 1]
                    and acks == [1] and not read_bytes, "controller sent data after address NACK")
        elif request["op"] == "write":
            require(len(segments) == 1 and segments[0]["bytes"] == [ADDRESS << 1] + request["tx"]
                    and acks == [0, 0, 0] and not read_bytes, "wire write differs from C request")
        else:
            require(len(segments) == 2 and segments[0]["bytes"] == [ADDRESS << 1] + request["tx"]
                    and segments[1]["bytes"] == [(ADDRESS << 1) | 1] + read_bytes
                    and len(read_bytes) == 1 and segments[1]["acks"] == [0, 1]
                    and acks == [0, 0, 0], "wire random-read differs from native C request")
        require(transfer["completed_cycle"] >= segments[-1]["stop_cycle"],
                "HAL transfer returned before physical STOP")
        io.append((request, result, read_bytes[0] if read_bytes else 0, transfer["completed_cycle"]))
    # Sample at the saved controller's actual sample instants, before its next
    # same-cycle drive action; compare both rising-edge and end-of-high samples.
    for number, events in enumerate(trace["controller_events"]):
        sampled_acks, sampled_bits = [], []
        for event in events:
            if event["event"] in ("sample_ack", "sample_read") and "bit" in event:
                state = wire.state(event["cycle"], before_controller=True)
                require(state["resolved"] & 2 and (state["resolved"] & 1) == event["bit"],
                        "controller sample is not supported by saved resolved pins")
                (sampled_acks if event["event"] == "sample_ack" else sampled_bits).append(event["bit"])
        sampled_bytes = [sum(bit << (7 - i) for i, bit in enumerate(sampled_bits[start:start + 8]))
                         for start in range(0, len(sampled_bits), 8)]
        require(len(sampled_bits) % 8 == 0, "controller recorded incomplete read byte")
        if number < len(transfers):
            require(sampled_acks == transfers[number]["sampled_acks"]
                    and sampled_bytes == transfers[number]["sampled_read_bytes"],
                    "controller samples differ from HAL return record")
            require(events[-1]["event"] == "completed"
                    and events[-1]["cycle"] == transfers[number]["completed_cycle"],
                    "HAL returned without controller completion")
        else:
            require(sampled_acks == ([0] if case["id"] == "early_ack_rejected" else [])
                    and not sampled_bytes and events[-1]["event"] != "completed",
                    "rejection control unexpectedly completed its controller transaction")
    request, matched, sleeps, final, requests, delays = None, 0, 0, None, 0, 0
    schedulers = []
    require([row["cycle"] for row in trace["driver_ipc"]] ==
            sorted(row["cycle"] for row in trace["driver_ipc"]), "native IPC cycles moved backwards")
    for entry in trace["driver_ipc"]:
        direction, cycle = entry["direction"], entry["cycle"]
        if direction == "request":
            require(request is None, "native helper issued a request before receiving a reply")
            request = entry
            if request["payload"]["op"] == "final":
                require(final is None, "multiple native final results")
                final = request["payload"]
                request = None
            else:
                requests += 1
        elif direction == "scheduler":
            require(request is not None and request["payload"] == dict(op="sleep", request_ms=1),
                    "scheduler interval lacks an actual native sleep request")
            require(entry["requested_ms"] == 1 and entry["actual_clocks"] == case["sleep_ms"] * CLOCKS_PER_MS
                    == cycle - request["cycle"], "scheduler time did not advance actual pin clocks")
            schedulers.append(entry)
        elif direction == "fixture_delay":
            require(case["control"] == "ready_before_read_fixed" and request is not None
                    and request["payload"]["op"] == "write" and entry["actual_clocks"] == 80000
                    and cycle - io[0][3] == 80000, "unexpected ready-control delay")
            delays += 1
        elif direction == "reply":
            require(request is not None and request["cycle"] <= cycle, "native reply lacks pending request")
            words = entry["payload"].split()
            op = request["payload"]["op"]
            now_ms = (cycle - case["begin_cycle"]) // CLOCKS_PER_MS
            if op == "time":
                require(words == ["TIME", str(now_ms)], "native clock differs from simulated pin cycles")
            elif op == "sleep":
                require(words == ["SLEEP", str(now_ms)] and schedulers
                        and schedulers[-1]["cycle"] == cycle, "native sleep reply lacks advanced clock")
                sleeps += 1
            else:
                require(matched < len(io), "native IO reply lacks completed pin transaction")
                sent, result, byte, completed = io[matched]
                require(request["payload"] == sent and cycle >= completed
                        and words == ["IO", str(result), str(now_ms), str(byte)],
                        "native IO reply differs from actual sampled pin transaction")
                require(request["cycle"] < groups[matched][0]["start_cycle"],
                        "wire transaction started before the actual native HAL request")
                matched += 1
            request = None
        else:
            raise AuditError("unknown driver IPC direction")
    require(matched == len(io), "completed wire transfer not returned to native helper")
    require(final == case["driver_final"], "native final IPC differs from reported result")
    require(sleeps == len(schedulers), "scheduler advance lacked native sleep return")
    require(delays == int(case["control"] == "ready_before_read_fixed"),
            "ready-control delay count differs")
    if rejected:
        require(final is None and request is not None and request["payload"]["op"] == "write_read"
                and trace["helper_returncode"] != 0, "rejection fabricated a successful native return")
        require(len(io) == 1 and case["outcome"] == "expected_rejection"
                and case["expected_rejection"] and case["rejection_reason"], "rejection metadata differs")
        require(not case["controller_completed"], "rejection reports a completed native transaction")
    else:
        require(request is None and final is not None and trace["helper_returncode"] == 0,
                "native helper did not finish cleanly")
        read_io = [row for row in io if row[0]["op"] == "write_read"]
        require(final["variant"] == case["driver"] and final["write_ret"] == 1
                and final["read_called"] is True and final["write_attempts"] == 1
                and final["read_attempts"] == len(read_io) and final["sleep_calls"] == sleeps
                and final["requests"] == requests, "native result/counters differ from actual callbacks")
        require(read_io and final["read_ret"] == read_io[-1][1], "native return differs from last read callback")
        expected_buffer = read_io[-1][2] if read_io[-1][1] == 0 else INITIAL
        require(final["read_byte"] == expected_buffer,
                "native buffer differs from independently decoded data or preserved initial byte")
        error = case["control"] == "stuck_busy_fixed" or (
            case["control"] is None and case["driver"] == "old" and case["selected"] == "busy")
        require(final["read_ret"] == (-5 if error else 0)
                and case["outcome"] == ("driver_error" if error else "completed")
                and not case["expected_rejection"], "actual driver outcome differs from frozen case expectation")
        require(case["released"] and case["controller_completed"]
                and wire.transitions[-1]["target_enable"] == 0, "completed case did not release target pins")
        require(final["virtual_ms"] == case["elapsed_clocks"] // CLOCKS_PER_MS,
                "final native clock differs from elapsed pin clocks")
    return dict(completed_transfers=len(io), native_sleep_calls=sleeps,
                sampled_read_bytes=[row[2] for row in io if row[0]["op"] == "write_read" and row[1] == 0])


def audit_case(case, trace):
    wire = Decoded(trace["transitions"])
    compare_trace(case, trace, wire)
    mapping, outbound, write_stop = input_provenance(case, trace, wire)
    timing = responses(case, trace, wire, mapping, outbound, write_stop)
    model_timing(case, trace, write_stop, timing)
    native = controller_and_driver(case, trace, wire)
    reasons = {row["reason"] for row in wire.violations}
    if case["id"] == "early_ack_rejected":
        require(reasons == {"target SDA driven before response authorization",
                            "target clock released before response authorization"},
                "early response mutation was not independently detected")
    else:
        require(not reasons, "unexpected pin/authorization violation")
    return dict(id=case["id"], status="passed", transitions=len(wire.transitions),
                decoded_starts=len(wire.segments),
                decoded_stops=sum("stop_cycle" in row for row in wire.segments),
                decoded_bytes=len(wire.bytes), model_input_bytes=len(mapping),
                expected_rejection=case["id"] in REJECTIONS, timing=timing, native=native,
                byte_ack_stream=[[row["bytes"], row["acks"]] for row in wire.segments])


def bound_artifact(root, relative, expected):
    path = (root / relative).resolve()
    require(not Path(relative).is_absolute() and root in path.parents,
            "artifact path escapes report directory: " + relative)
    require(path.is_file() and digest(path) == expected, "artifact hash mismatch: " + relative)
    return path


def audit(report_path):
    report = json.loads(report_path.read_text())
    root = report_path.parent
    require(report["schema"] == "protocol-eeprom-breakpoint-v1" and report["status"] == "passed",
            "audit requires the completed passed experiment report")
    for name in ("sources_unchanged", "drivers_unchanged", "xml_passed", "exact_case_matrix_passed",
                 "baseline_comparisons_passed"):
        require(report[name] is True, "report gate did not pass: " + name)
    require(report["returncode"] == 0 and not report["timed_out"], "simulation did not finish successfully")
    require(0 < len(report["firmware"]["words"]) <= 64, "firmware exceeds public program memory")
    words = report["firmware"]["words"]
    require(words[:2] == [0x1000, 0xE400] and sum(word >> 12 == 0xE for word in words) == 1,
            "firmware does not arm LIMIT1024 exactly once at bootstrap")
    artifacts = report["artifacts"]
    # Validate every bound saved artifact, without consulting live source files.
    for name, expected in artifacts.items():
        bound_artifact(root, name, expected)
    require(artifacts["drivers/manifest.json"] == report["driver_manifest_sha256"],
            "driver manifest binding differs")
    manifest = json.loads((root / "drivers/manifest.json").read_text())
    require(manifest == report["drivers"], "driver manifest content differs from report")
    require(all(artifacts.get(name) == value for name, value in report["driver_artifacts_before"].items()),
            "driver artifact changed since source-frozen run start")
    metrics = json.loads(bound_artifact(root, "metrics.json", artifacts["metrics.json"]).read_text())
    require(metrics == report["observations"] and metrics["status"] == "passed",
            "hash-bound metrics differ from report observations")
    for name in ("cases", "comparisons", "firmware"):
        require(metrics[name] == report[name], "report differs from metrics in " + name)
    cases = report["cases"]
    specs = expected_specs()
    require(len(cases) == len(specs) and {row["id"] for row in cases} == set(specs),
            "case matrix is not exactly the frozen 18 cases")
    results, failures, lookup = [], [], {}
    fields = ("kind", "mode", "driver", "selected", "delay", "sleep_ms", "control")
    for case in cases:
        try:
            require(tuple(case[name] for name in fields) == specs[case["id"]] and case["passed"] is True,
                    "case specification or reported pass differs")
            name = case["trace"]
            require(name == "traces/" + case["id"] + ".json" and name in artifacts,
                    "case trace lacks its expected hash binding")
            path = bound_artifact(root, name, artifacts[name])
            result = audit_case(case, json.loads(path.read_text()))
            result["trace_sha256"] = artifacts[name]
            results.append(result)
            lookup[case["id"]] = result
        except (AuditError, KeyError, TypeError, ValueError, IndexError) as error:
            failures.append(dict(case=case["id"], reason=str(error)))
            results.append(dict(id=case["id"], status="failed", reason=str(error)))
    comparisons = []
    case_lookup = {case["id"]: case for case in cases}
    for name in sorted(specs):
        if not name.startswith("paired_"):
            continue
        case = case_lookup[name]
        baseline = "fixed_{}_{}".format(case["driver"], case["selected"])
        try:
            require(name in lookup and baseline in lookup, "comparison member failed independent audit")
            require(lookup[name]["byte_ack_stream"] == lookup[baseline]["byte_ack_stream"],
                    "paired/fixed independently decoded wire streams differ")
            for field in ("write_ret", "read_ret", "read_byte", "write_attempts", "read_attempts", "sleep_calls"):
                require(case["driver_final"][field] == case_lookup[baseline]["driver_final"][field],
                        "paired/fixed native result differs: " + field)
            comparisons.append(dict(paired=name, fixed=baseline, equal=True))
        except AuditError as error:
            failures.append(dict(comparison=name, reason=str(error)))
    require(sorted(report["comparisons"], key=lambda row: row["paired"]) ==
            [dict(paired=name, fixed="fixed_{}_{}".format(case_lookup[name]["driver"],
                                                        case_lookup[name]["selected"]), equal=True)
             for name in sorted(specs) if name.startswith("paired_")],
            "reported comparison matrix differs from expected eight pairs")
    return dict(status="failed" if failures else "passed", source_revision=report["source_revision"],
                artifact_hashes_verified=len(artifacts), cases=results, comparisons=comparisons,
                failures=failures)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report_path, output = args.report.resolve(), args.output.resolve()
    if output.exists():
        print("Refusing to overwrite audit evidence: " + str(output), file=sys.stderr)
        return 2
    result = dict(schema="protocol-eeprom-independent-trace-audit-v1", report=str(report_path),
                  audit_source_sha256=digest(Path(__file__)),
                  scope="Independent decoding of saved digital transitions and native callback provenance.",
                  limitations=["Saved traces and report hashes are evidence bindings, not independent acquisition or signatures.",
                               "Public RX values are recorded host snapshots; raw host-loader pins were not saved.",
                               "No simulation/native program rerun, physical hardware, full Zephyr, or originality claim."])
    try:
        result["report_sha256"] = digest(report_path)
        result.update(audit(report_path))
    except (AuditError, OSError, KeyError, TypeError, ValueError, IndexError) as error:
        result.update(status="failed", failures=[dict(reason=str(error))])
    # Exclusive creation also protects against a second writer after the check.
    with output.open("x") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print(json.dumps(dict(status=result["status"], cases=len(result.get("cases", [])),
                          failures=len(result.get("failures", [])), output=str(output))))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
