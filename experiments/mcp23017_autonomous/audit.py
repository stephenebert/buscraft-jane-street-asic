#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Independently decode a completed autonomous-input public-pin experiment.

This auditor imports neither the stimulus assembler, the behavioral MCP peer,
the native C bridge, nor the simulation bench. It does not run a simulation.
The external MCP peer remains a digital fixture, not fabricated MCP silicon.
"""

import argparse
import bisect
import copy
import hashlib
import json
from pathlib import Path


VARIANTS = ("old", "race_fix", "complete_fix")
CONDITIONS = ("no_event", "before_handler", "during_intfb")
BIT_FIELDS = ("sda", "scl", "gpa0", "irq_n", "rst_n", "ena",
              "peer_sda_low", "peer_irq_low")
PLAN_SHA256 = "6fc180ed4a0076aa5c1f5717e85dd79000d58bac274131a4c462d7408122b87a"
UPSTREAM = {
    "old": ("50bdc4d44110acb5f45670227b16b9fbbaf08527",
            "2169d84cd90e4c9278962098188886a198b220aad6e74e9ae0cd970e2124c6e3",
            "3a135e37488af7fab70c1a4d2b03633b92b8750a836af9354715b03ca51514ff"),
    "race_fix": ("897120d41e7afd9da435cb00041a142aeeb53c07",
                 "d393d4293f8b560662884cf8058f6c7354568167c5476947799a2082bd881bfa",
                 "26485192aa7b900e681aa49c9ab784d1710439b18866d0722fa3ce1e9ed996e8"),
    "complete_fix": ("884af72c90016cfccd5717439c86b48702cbf184",
                     "a97d31530c474c17ee28d983740322c5c357e5a58be8bd2ed3bf30574004b884",
                     "936e45449dfa79e2ace3185cf577c7bda6126b5ddb2542156305d2d871050af9"),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def edges(rows, field, before, after):
    return [b["t_ps"] for a, b in zip(rows, rows[1:])
            if a[field] == before and b[field] == after]


def decode(rows):
    """Decode START-delimited I2C segments directly from resolved lines.

    A framing SCL rise used to generate repeated START or STOP can follow the
    final complete ACK. It is not counted as a ninth data bit. Its absence of
    a subsequent fall and SDA value are checked explicitly.
    """
    frames = []
    active = None
    for a, b in zip(rows, rows[1:]):
        t = b["t_ps"]
        start = a["scl"] == b["scl"] == 1 and a["sda"] == 1 and b["sda"] == 0
        stop = a["scl"] == b["scl"] == 1 and a["sda"] == 0 and b["sda"] == 1
        if start or stop:
            if active is not None:
                pulses = active["pulses"]
                if len(pulses) % 9 == 1:
                    trailer = pulses.pop()
                    require("fall_ps" not in trailer, "incomplete data byte before framing edge")
                    require(trailer["sda"] == int(start), "wrong framing clock SDA")
                require(pulses and len(pulses) % 9 == 0, "non-byte-aligned I2C frame")
                require(all("fall_ps" in p for p in pulses), "data clock has no ending fall")
                values, acks, byte_ends = [], [], []
                for pos in range(0, len(pulses), 9):
                    group = pulses[pos:pos + 9]
                    value = 0
                    for sample in group[:8]:
                        value = (value << 1) | sample["sda"]
                    values.append(value)
                    acks.append(group[8]["sda"])
                    byte_ends.append(group[7]["fall_ps"])
                active.update(end_ps=t, terminated_by="restart" if start else "stop",
                              bytes=values, acks=acks, byte_end_ps=byte_ends)
                frames.append(active)
            else:
                require(start, "STOP outside an I2C transfer")
            active = dict(begin_ps=t, pulses=[]) if start else None
        elif active is not None:
            if a["scl"] == 0 and b["scl"] == 1:
                active["pulses"].append(dict(rise_ps=t, sda=b["sda"]))
            elif a["scl"] == 1 and b["scl"] == 0:
                pulses = active["pulses"]
                # The fall ending START precedes the first data pulse.
                if pulses:
                    require("fall_ps" not in pulses[-1], "duplicate falling clock edge")
                    pulses[-1]["fall_ps"] = t
    require(active is None, "unfinished I2C frame")
    require(len(frames) % 2 == 0, "unpaired register-read frames")
    reads = []
    for index in range(0, len(frames), 2):
        pointer, data = frames[index:index + 2]
        require(pointer["terminated_by"] == "restart" and data["terminated_by"] == "stop",
                "register read must use repeated START then STOP")
        require(len(pointer["bytes"]) == 2 and pointer["bytes"][0] == 0x40,
                "wrong I2C write address or pointer length")
        require(pointer["acks"] == [0, 0], "pointer/address was not acknowledged")
        require(len(data["bytes"]) == 3 and data["bytes"][0] == 0x41,
                "wrong I2C read address or read length")
        require(data["acks"] == [0, 0, 1], "read ACK/ACK/NACK sequence changed")
        register = pointer["bytes"][1]
        require(register in (0x06, 0x08, 0x0E, 0x10, 0x12), "unsupported register read")
        reads.append(dict(register=register, value=data["bytes"][1] | data["bytes"][2] << 8,
                          bytes=data["bytes"][1:], begin_ps=pointer["begin_ps"],
                          end_ps=data["end_ps"], data_frame=data,
                          port_a_end_ps=data["byte_end_ps"][1],
                          port_b_end_ps=data["byte_end_ps"][2]))
    return frames, reads


def expected_case(variant, condition):
    full = [0x0E, 0x10, 0x08, 0x06, 0x12]
    if condition == "before_handler":
        return dict(registers=full, delivered=1, pending=0, lock=0, calls=1)
    if variant == "old":
        return dict(registers=full, delivered=0, pending=0, lock=0, calls=1)
    if variant == "race_fix":
        return dict(registers=[0x0E], delivered=0,
                    pending=int(condition == "during_intfb"), lock=1, calls=1)
    if condition == "no_event":
        return dict(registers=[0x0E], delivered=0, pending=0, lock=0, calls=1)
    return dict(registers=[0x0E] + full, delivered=1, pending=0, lock=0, calls=2)


def audit_case(case):
    spec, rows = case["spec"], case["pin_rows"]
    variant, condition = spec["variant"], spec["condition"]
    require(variant in VARIANTS and condition in CONDITIONS, "unknown case identity")
    require(spec["half_period_clocks"] in (26, 100) and spec["phase_ns"] in (0, 25),
            "undeclared bus timing")
    require(case["failure"] is None and case["native_returncode"] == 0,
            "native/simulation execution failed")
    require(not case["native_stderr"], "native diagnostic output")
    require(len(rows) > 20, "too few public pin observations")
    require(rows[0]["t_ps"] == case["begin_ps"] == case["armed_ps"], "arming boundary mismatch")
    require(rows[-1]["t_ps"] == case["end_ps"], "last pin observation missing")
    require(all(a["t_ps"] < b["t_ps"] for a, b in zip(rows, rows[1:])),
            "public observation timestamps are not strictly increasing")
    require(case["end_ps"] - case["begin_ps"] < 4095 * 256 * 50000,
            "experiment exceeded programmed watchdog")
    require(case["end_status"]["running"] == 1 and
            not any(case["end_status"][key] for key in ("done", "fault", "error", "paused")),
            "ASIC did not remain running without faults")
    host = rows[0]["ui_in"], rows[0]["uio_in"] & 15
    for row in rows:
        require(all(type(row[key]) is int and row[key] in (0, 1) for key in BIT_FIELDS),
                "nonbinary public pin value")
        require(row["rst_n"] == row["ena"] == 1, "reset or enable changed after arming")
        require((row["ui_in"], row["uio_in"] & 15) == host,
                "host command/data changed after arming")
        require(row["uio_oe"] & 15 == 8, "host pin ownership changed")
        require(row["uio_oe"] >> 4 == 4, "ASIC drove a pin other than GPA0")
        require(row["uio_out"] >> 4 in (0, 4), "unexpected protocol output data")
        require(row["controller_drive"] in range(4), "invalid controller release mask")
        require(row["scl"] == ((row["controller_drive"] >> 1) & 1), "SCL resolution mismatch")
        require(row["sda"] == (row["controller_drive"] & 1) * (1 - row["peer_sda_low"]),
                "SDA resolution mismatch")
        require(row["irq_n"] == 1 - row["peer_irq_low"], "IRQ resolution mismatch")
        require(row["gpa0"] == ((row["uio_out"] >> 6) & 1), "GPA0 is not the ASIC output")
        upper = row["sda"] | row["scl"] << 1 | row["gpa0"] << 2 | row["irq_n"] << 3
        require(row["uio_in"] >> 4 == upper, "ASIC pin input binding mismatch")
    require(rows[0]["gpa0"] == 0 and rows[0]["irq_n"] == 1,
            "initial configured input/IRQ state changed")
    frames, reads = decode(rows)
    expected = expected_case(variant, condition)
    require([r["register"] for r in reads] == expected["registers"],
            "actual register sequence differs from authentic handler path")
    half = spec["half_period_clocks"] * 50000
    minimum_high, minimum_low = ((4000000, 4700000) if spec["half_period_clocks"] == 100
                                 else (600000, 1300000))
    for frame in frames:
        for index, pulse in enumerate(frame["pulses"]):
            high = pulse["fall_ps"] - pulse["rise_ps"]
            require(high >= minimum_high, "SCL HIGH below declared bus-mode minimum")
            require(abs(high - half) <= 1,
                    "SCL HIGH cadence changed")
            if index:
                previous = frame["pulses"][index - 1]
                expected_low = half * (2 if index % 9 == 0 else 1)
                low = pulse["rise_ps"] - previous["fall_ps"]
                require(low >= minimum_low, "SCL LOW below declared bus-mode minimum")
                require(abs(low - expected_low) <= 1,
                        "SCL LOW cadence changed")

    event = edges(rows, "gpa0", 0, 1)
    require(not edges(rows, "gpa0", 1, 0), "input event did not remain asserted")
    require(len(event) == int(condition != "no_event"), "wrong number of input events")
    require(rows[-1]["gpa0"] == int(condition != "no_event"), "wrong final input level")
    event_latency = None
    if condition == "before_handler":
        require(event[0] < reads[0]["begin_ps"], "pre-existing event occurred after handler read began")
    elif condition == "during_intfb":
        first = reads[0]
        require(first["value"] == 0, "late-event INTF read did not return zero")
        require(first["port_a_end_ps"] < event[0] < first["port_b_end_ps"],
                "late input event is outside INTFB")
        pulses = first["data_frame"]["pulses"]
        # Address + ACK, Port A + ACK, then three complete Port B data bits.
        trigger_fall, next_rise = pulses[20]["fall_ps"], pulses[21]["rise_ps"]
        require(trigger_fall < event[0] < next_rise, "event missed declared third-INTFB-bit trigger")
        event_latency = event[0] - trigger_fall

    assertions, releases = edges(rows, "irq_n", 1, 0), edges(rows, "irq_n", 0, 1)
    require(len(assertions) == int(condition != "no_event"), "wrong number of IRQ assertions")
    should_clear = condition != "no_event" and not (variant == "race_fix" and condition == "during_intfb")
    require(len(releases) == int(should_clear), "wrong number of IRQ clear edges")
    assert_delay = clear_delay = None
    if event:
        assert_delay = assertions[0] - event[0]
        require(0 <= assert_delay <= 600000, "input-to-IRQ timing outside 600 ns bound")
    if should_clear:
        captures = [r for r in reads if r["register"] == 0x10]
        require(len(captures) == 1, "ambiguous capture clear opportunity")
        clear_delay = releases[0] - captures[0]["port_a_end_ps"]
        require(0 <= clear_delay <= 600000, "IRQ clear not at INTCAPA completion within 600 ns")
        require(releases[0] < captures[0]["port_b_end_ps"], "IRQ incorrectly waited for Port B clear")
    require(1 - rows[-1]["irq_n"] == expected["pending"], "wrong final pin IRQ state")

    for index, read in enumerate(reads):
        address = read["register"]
        if address == 0x0E:
            value = int(condition == "before_handler" or
                        (condition == "during_intfb" and index > 0))
        elif address == 0x10:
            value = 0xA5 if condition == "no_event" else 1
        elif address == 0x12:
            value = int(condition != "no_event")
        else:
            value = 0
        require(read["value"] == value, "serialized device register value differs from declared fixture")

    times = [r["t_ps"] for r in rows]

    def at(t):
        require(case["begin_ps"] <= t <= case["end_ps"], "native record outside observed pins")
        return rows[bisect.bisect_right(times, t) - 1]

    ipc = case["native_ipc"]
    require(all(a["t_ps"] <= b["t_ps"] for a, b in zip(ipc, ipc[1:])),
            "native chronology moved backwards")
    pending, read_index, last_read = None, 0, None
    returns, notifications, summaries, requests, queries = [], [], [], [], []
    for record in ipc:
        t, payload = record["t_ps"], record["payload"]
        at(t)
        if record["direction"] == "reply":
            require(pending is not None and type(payload) is int, "unmatched native transport reply")
            if pending["kind"] == "read":
                read = reads[read_index]
                require(pending["t_ps"] <= read["begin_ps"] < read["end_ps"] <= t,
                        "read request/reply did not enclose wire transfer")
                require(payload == read["value"], "wire reply did not reach native C")
                last_read = pending["payload"]
                read_index += 1
            else:
                require(payload == 1 - at(t)["irq_n"], "native IRQ query differs from public IRQ")
            pending = None
            continue
        require(record["direction"] == "request" and isinstance(payload, dict), "unknown native record")
        kind = payload["kind"]
        if kind in ("read", "irq_query"):
            require(pending is None, "native request while another is pending")
            if kind == "read":
                require(last_read is None, "missing native read_result record")
                require(read_index < len(reads) and payload["register"] == reads[read_index]["register"],
                        "native read register differs from wire pointer")
                require(payload["number"] == read_index + 1, "native read numbering changed")
                requests.append(payload)
            else:
                require(len(returns) == len(queries) + 1 and
                        payload["invocation"] == len(returns), "IRQ query not after matching handler return")
                queries.append(payload)
            pending = dict(kind=kind, payload=payload, t_ps=t)
        elif kind == "read_result":
            require(last_read is not None, "native read result without completed transport")
            require(payload["register"] == last_read["register"] and
                    payload["invocation"] == last_read["invocation"] and
                    payload["value"] == reads[read_index - 1]["value"],
                    "native C read result differs from decoded wire")
            last_read = None
        elif kind == "return":
            require(pending is None and last_read is None, "handler returned during a read")
            returns.append(dict(t_ps=t, **payload))
        elif kind == "notification":
            require(payload["pin"] == 0, "notification on undeclared child IRQ")
            notifications.append(payload)
        elif kind == "summary":
            summaries.append(payload)
        else:
            raise ValueError("unsupported native record kind: " + str(kind))
    require(pending is None and last_read is None and read_index == len(reads), "incomplete native read correspondence")
    require(len(summaries) == 1 and summaries[0] == case["native_final"], "native final summary binding failed")
    final = summaries[0]
    require({key: final[key] for key in ("calls", "delivered", "lock")} ==
            {key: expected[key] for key in ("calls", "delivered", "lock")}, "wrong native handler outcome")
    require(final["reads"] == len(reads) and final["irq"] == expected["pending"], "native final pins/read count disagree")
    require(len(returns) == expected["calls"] and len(notifications) == expected["delivered"],
            "notification/return records do not support native summary")
    require(len(queries) == expected["calls"], "missing native IRQ service query")
    for index, returned in enumerate(returns):
        require(returned["invocation"] == index + 1, "incorrect native invocation sequence")
        last = index == len(returns) - 1
        require(returned["delivered"] == (expected["delivered"] if last else 0), "return notification count disagrees")
        require(returned["lock"] == (expected["lock"] if last else 0), "return mutex state disagrees")
        cache = int(condition != "no_event" and (last and expected["lock"] == 0))
        require(returned["cached_gpio"] == cache, "unexpected cached GPIO state")
        if condition == "during_intfb" and variant == "complete_fix" and not last:
            require(at(returned["t_ps"])["irq_n"] == 0, "complete fix failed to preserve pending first IRQ")
    expected_invocations = ([1] + [2] * 5 if variant == "complete_fix" and condition == "during_intfb"
                            else [1] * len(reads))
    require([p["invocation"] for p in requests] == expected_invocations, "native read invocation binding failed")
    if notifications:
        require(notifications[0]["invocation"] == expected["calls"], "notification came from wrong invocation")

    transfers = case["transfers"]
    require(len(transfers) == len(reads), "bench transfer count differs from wire")
    for transfer, read, request in zip(transfers, reads, requests):
        require(transfer["request"] == request and transfer["sampled_bytes"] == read["bytes"],
                "bench/native observations differ from independently decoded wire")
        require(transfer["acks"] == [0, 0, 0], "bench target ACK observations disagree")
        require(transfer["begin_ps"] <= read["begin_ps"] < read["end_ps"] <= transfer["end_ps"],
                "wire transfer outside declared interval")

    return dict(id=spec["id"], variant=variant, condition=condition,
                half_period_clocks=spec["half_period_clocks"], phase_ns=spec["phase_ns"],
                pin_rows=len(rows), decoded_reads=len(reads), delivered=final["delivered"],
                final_irq=final["irq"], final_lock=final["lock"],
                trigger_to_event_ps=event_latency, event_to_irq_ps=assert_delay,
                clear_delay_ps=clear_delay, first_intf_value=reads[0]["value"])


def corruption_controls(original):
    """Mutate private copies, preserving original observations on disk."""
    _, reads = decode(original["pin_rows"])
    controls = {}
    for name in ("host_mutation", "wrong_delivery", "event_outside_intfb",
                 "clock_high_extension", "missing_irq_clear", "native_value"):
        case = copy.deepcopy(original)
        rows = case["pin_rows"]
        if name == "host_mutation":
            rows[len(rows) // 2]["ui_in"] ^= 1
        elif name == "wrong_delivery":
            case["native_final"]["delivered"] = 1
            next(r["payload"] for r in case["native_ipc"]
                 if r["direction"] == "request" and r["payload"]["kind"] == "summary")["delivered"] = 1
        elif name == "event_outside_intfb":
            premature = reads[0]["data_frame"]["pulses"][12]["fall_ps"]
            for row in rows:
                if row["t_ps"] >= premature:
                    row["gpa0"] = 1
                    row["uio_out"] |= 64
                    row["uio_in"] |= 64
        elif name == "clock_high_extension":
            boundary = reads[0]["data_frame"]["pulses"][10]["fall_ps"]
            for row in rows:
                if row["t_ps"] >= boundary:
                    row["t_ps"] += 50000
            case["end_ps"] += 50000
        elif name == "missing_irq_clear":
            asserted = edges(rows, "irq_n", 1, 0)[0]
            for row in rows:
                if row["t_ps"] >= asserted:
                    row["irq_n"], row["peer_irq_low"] = 0, 1
                    row["uio_in"] &= ~128
        elif name == "native_value":
            next(r["payload"] for r in case["native_ipc"]
                 if r["direction"] == "request" and r["payload"]["kind"] == "read_result")["value"] ^= 1
        try:
            audit_case(case)
        except (ValueError, KeyError, IndexError, TypeError) as error:
            controls[name] = dict(rejected=True, reason=str(error))
        else:
            raise ValueError("corrupted receipt accepted: " + name)
    return controls


def audit(directory):
    directory = Path(directory).resolve()
    execution = json.loads((directory / "execution.json").read_text())
    finish = json.loads((directory / "finish.json").read_text())
    require(execution["returncode"] == 0 and execution["suite_passed"] is True,
            "simulation suite did not complete")
    require(finish == dict(returncode=0, sources_unchanged=True), "runtime/source preservation failed")
    manifest = json.loads((directory / "source-manifest.json").read_text())
    required = {"src/project.v", "src/programmable_output.v", "test/test_programmable_output.py",
                "tools/uart_program.py", "tools/protocol_program.py"}
    required.update("experiments/mcp23017_autonomous/" + name for name in
                    ("plan.json", "program.py", "bench.py", "peer.py", "tb.v",
                     "native.py", "shim.c", "run.py", "audit.py"))
    require(set(manifest) == required, "incomplete runtime source snapshot")
    for relative, digest in manifest.items():
        require(sha(directory / "source" / relative) == digest, "runtime source snapshot changed: " + relative)
    require(manifest["src/project.v"] ==
            "d761b29cf37bff2ba279a21dd6c356adc9a19d249278ea2dc0afb794e704904c" and
            manifest["src/programmable_output.v"] ==
            "c8301dd599873c0a52191b9777cffdf721e52d1c5760f30e5cb931a39f891f7a",
            "production ASIC changed")
    require(manifest["experiments/mcp23017_autonomous/plan.json"] == PLAN_SHA256,
            "runtime plan differs from predeclared plan")
    require(sha(directory / "plan.json") == PLAN_SHA256, "predeclared plan changed")
    plan = json.loads((directory / "plan.json").read_text())
    cases = json.loads((directory / "observations.json").read_text())
    matrix = [(variant, condition, half, phase)
              for variant in VARIANTS for condition in CONDITIONS
              for half in (100, 26) for phase in (0, 25)]
    actual = [(c["spec"]["variant"], c["spec"]["condition"],
               c["spec"]["half_period_clocks"], c["spec"]["phase_ns"]) for c in cases]
    require(actual == matrix and len(cases) == 36, "incomplete or changed experiment matrix")
    require([c["spec"] for c in cases] == plan["cases"], "case identity differs from frozen plan")
    require(len({c["spec"]["id"] for c in cases}) == 36, "duplicate case identity")
    results = [audit_case(c) for c in cases]
    for condition in CONDITIONS:
        programs = [c["program_words"] for c in cases if c["spec"]["condition"] == condition]
        require(all(p == programs[0] for p in programs), "unmatched programs across driver/timing variants")
        require(1 <= len(programs[0]) <= 64 and
                all(type(word) is int and 0 <= word < 65536 for word in programs[0]),
                "program outside unchanged ASIC capacity")
    native = json.loads((directory / "native/manifest.json").read_text())
    for variant, (revision, source_hash, excerpt_hash) in UPSTREAM.items():
        path = directory / "native" / variant
        manifest = native["variants"][variant]
        require(manifest["revision"] == revision and manifest["returncode"] == 0,
                "wrong native revision or failed compilation")
        require(sha(path / "source.c") == source_hash == manifest["source_sha256"],
                "upstream source identity mismatch")
        require(sha(path / "handler.inc") == excerpt_hash == manifest["excerpt_sha256"],
                "handler excerpt changed")
        require((path / "handler.inc").read_bytes() in (path / "source.c").read_bytes(),
                "handler is not an unchanged contiguous source excerpt")
        require(sha(path / "shim.c") == manifest["shim_sha256"], "native transport shim changed")
        require((path / "shim.c").read_bytes() ==
                (directory / "source/experiments/mcp23017_autonomous/shim.c").read_bytes(),
                "native shim differs from runtime source snapshot")
        require(sha(path / "LICENSE.GPL-2.0") == manifest["license_sha256"] ==
                "f6b78c087c3ebdf0f3c13415070dd480a3f35d8fc76f3d02180a407c1c812f79",
                "upstream license binding changed")
    baseline = next(c for c in cases if c["spec"]["variant"] == "old" and
                    c["spec"]["condition"] == "during_intfb" and
                    c["spec"]["half_period_clocks"] == 100 and c["spec"]["phase_ns"] == 0)
    controls = corruption_controls(baseline)
    return dict(schema="mcp23017-autonomous-independent-audit-v1", passed=True,
                pin_and_native_gate_passed=True, cases=len(cases),
                public_pin_rows=sum(r["pin_rows"] for r in results),
                decoded_register_reads=sum(r["decoded_reads"] for r in results),
                results=results, corruption_controls=controls,
                plan_sha256=PLAN_SHA256, audit_source_sha256=sha(__file__),
                artifacts={str(path.relative_to(directory)): sha(path)
                           for path in directory.rglob("*") if path.is_file() and
                           path.name != "audit.json" and "sim_build" not in path.parts},
                limitations=[
                    "ASIC generates the physical-input stimulus; the MCP23017 is a separate bounded digital peer.",
                    "Native unchanged IRQ handler excerpts execute with explicit transport, mutex, and shared-IRQ service shims.",
                    "Zero analog peer delay and sampled digital phases do not establish MCP silicon behavior or analog timing.",
                    "No new defect, superiority to another event-aware tool, or developer-productivity gain is established."])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    destination = args.output or args.directory / "audit.json"
    require(not destination.exists(), "refusing to overwrite an existing audit")
    try:
        report = audit(args.directory)
    except (ValueError, KeyError, IndexError, TypeError) as error:
        report = dict(schema="mcp23017-autonomous-independent-audit-v1", passed=False,
                      error=str(error), audit_source_sha256=sha(__file__))
    destination.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({key: report[key] for key in
                     ("passed", "cases", "decoded_register_reads", "public_pin_rows", "error") if key in report}))
    raise SystemExit(0 if report["passed"] else 1)
