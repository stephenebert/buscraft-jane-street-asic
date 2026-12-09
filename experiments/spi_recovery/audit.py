# SPDX-License-Identifier: Apache-2.0
"""Independent public-pin auditor for the SPI recovery experiment.

This module does not import the candidate assembler, RTL model or stimulus
generator. Scheduled event times are checked against recorded external pin
transitions before any echo/release claims are accepted. The trace monitor
records settled public ports one nanosecond after an event; that known delay
is allowed for event placement and release measurement, not hidden as setup.
"""

import bisect
from collections import Counter
import csv
import json
from pathlib import Path


CORE_NS = 50
RELEASE_NS = 16 * CORE_NS
MONITOR_NS = 1
UART_PERIOD_NS = 128 * CORE_NS
UART_PAYLOAD = b"IRQ READY\r\n"


class Trace:
    def __init__(self, path):
        with Path(path).open(newline="") as handle:
            self.rows = [dict(time_ns=int(r["time_ns"]),
                              **{k: int(r[k], 16) for k in
                                 ("pins", "oe", "ext", "inputs", "status")
                                 if k in r})
                         for r in csv.DictReader(handle)]
        if not self.rows:
            raise ValueError("empty pin trace")
        self.times = [r["time_ns"] for r in self.rows]
        if self.times != sorted(self.times):
            raise ValueError("pin trace time is not monotonic")

    def at(self, time_ns, before=False):
        position = ((bisect.bisect_left if before else bisect.bisect_right)
                    (self.times, time_ns)) - 1
        return self.rows[max(position, 0)]

    def between(self, start, end):
        return self.rows[bisect.bisect_left(self.times, start):
                         bisect.bisect_right(self.times, end)]

    def edges(self, field, pin, rising=True):
        result = []
        previous = (self.rows[0][field] >> pin) & 1
        for row in self.rows[1:]:
            current = (row[field] >> pin) & 1
            if current != previous and current == int(rising):
                result.append(row["time_ns"])
            previous = current
        return result


def _bit(row, field, pin):
    return (row[field] >> pin) & 1


def _read(folder):
    folder = Path(folder)
    meta = json.loads((folder / "meta.json").read_text())
    schedule = json.loads((folder / "schedule.json").read_text())
    return meta, schedule, Trace(folder / "trace.csv")


def _number(value):
    return int(value, 0) if isinstance(value, str) else int(value)


def _match_edge(edges, scheduled):
    index = bisect.bisect_left(edges, scheduled)
    return (edges[index] if index < len(edges) and
            edges[index] <= scheduled + MONITOR_NS else None)


def audit_run(folder, expected_success=True):
    """Audit one run; retain all failure counts and up to 100 detailed issues.

    ``passed`` always describes the actual contract, even for an expected
    negative control. ``expectation_met`` separately reports whether that
    observation agrees with expected_success. No failure is inverted away.
    """
    failures = Counter()
    issues = []
    checks = 0

    def check(condition, code, **context):
        nonlocal checks
        checks += 1
        if not condition:
            failures[code] += 1
            if len(issues) < 100:
                issues.append(dict(code=code, **context))

    try:
        meta, schedule, trace = _read(folder)
    except (OSError, ValueError, KeyError) as error:
        return dict(passed=False, expectation_met=not expected_success,
                    failure_counts={"input_error": 1},
                    issues=[dict(code="input_error", detail=str(error))])

    epoch = _number(meta["stimulus_epoch_ns"])
    mosi, miso, sclk, cs = meta["spi_mapping"]
    uart = meta["uart_pin"]
    allowed = (1 << miso) | (1 << uart)
    end = epoch + _number(schedule["duration_ns"])
    check(trace.times[0] == 0, "trace_origin", observed=trace.times[0])
    # The fixture emits an explicit final row, even if no pin changed. This
    # binds capture duration to bytes actually present in the CSV.
    check("trace_end_ns" in meta and
          _number(meta.get("trace_end_ns", -1)) == end+2 and
          trace.times[-1] == end+2,
          "trace_capture_duration", expected=end+2,
          metadata=meta.get("trace_end_ns"), csv_last=trace.times[-1])
    for row in trace.rows:
        check(not row["oe"] & ~allowed, "unexpected_output_owner",
              time_ns=row["time_ns"], oe=row["oe"], allowed=allowed)
        check(row["inputs"] == ((row["pins"] & row["oe"]) |
                                 (row["ext"] & ~row["oe"] & 255)),
              "resolved_pin_mismatch", time_ns=row["time_ns"])

    expected_changes = []
    previous_ext = trace.at(epoch, before=True)["ext"]
    scheduled_events = schedule.get("external_events")
    check(scheduled_events is not None, "missing_external_event_schedule")
    for event in scheduled_events or []:
        ext = _number(event["ext"])
        if ext != previous_ext:
            expected_changes.append((epoch+_number(event["time_ns"]), ext))
            previous_ext = ext
    observed_changes = []
    previous_ext = trace.at(epoch, before=True)["ext"]
    for row in trace.between(epoch, end+MONITOR_NS):
        if row["ext"] != previous_ext:
            observed_changes.append((row["time_ns"], row["ext"]))
            previous_ext = row["ext"]
    check(len(observed_changes) == len(expected_changes),
          "external_event_count", expected=len(expected_changes),
          observed=len(observed_changes))
    for index, (expected_event, actual_event) in enumerate(
            zip(expected_changes, observed_changes)):
        wanted_time, wanted_value = expected_event
        actual_time, actual_value = actual_event
        check(wanted_value == actual_value and
              wanted_time <= actual_time <= wanted_time+MONITOR_NS,
              "external_event_mismatch", event=index,
              expected_time_ns=wanted_time, expected_ext=wanted_value,
              observed_time_ns=actual_time, observed_ext=actual_value)

    rises = trace.edges("ext", sclk)
    cs_rises = trace.edges("ext", cs)
    cs_falls = trace.edges("ext", cs, False)
    releases = []
    echoes = []
    for case in schedule["cases"]:
        name = case["name"]
        kind = case["kind"]
        start = epoch + _number(case["start_ns"])
        case_end = epoch + _number(case["end_ns"])
        samples = [epoch + _number(t) for t in case.get("sample_ns", [])]
        rise_value = case.get("cs_rise_ns")
        cs_rise = None if rise_value is None else epoch + _number(rise_value)
        check(start <= case_end <= end, "case_outside_stimulus", case=name)

        if kind in ("valid", "abort", "watchdog"):
            check(_match_edge(cs_falls, start) is not None,
                  "cs_assertion_not_observed", case=name, scheduled_ns=start)
        if kind == "startup_selected":
            stop = cs_rise if cs_rise is not None else case_end
            observations = [trace.at(start)] + trace.between(start, stop)
            check(all(not _bit(row, "oe", miso) for row in observations),
                  "startup_selected_drove_miso", case=name)
        if kind == "idle":
            observations = [trace.at(start)] + trace.between(start, case_end)
            check(all(not _bit(row, "oe", miso) for row in observations),
                  "idle_drove_miso", case=name)

        status_row = trace.at(case_end-1)
        check("status" in status_row, "missing_public_execution_status", case=name)
        if "status" in status_row:
            public = status_row["status"]
            expected_public = 0x80 if kind == "watchdog" else 0x20
            check((public & 0xe0) == expected_public,
                  "case_execution_status", case=name,
                  expected_masked=expected_public, observed_masked=public & 0xe0)
        if kind == "watchdog":
            faults = [row for row in trace.between(start, case_end)
                      if row.get("status", 0) & 0x80]
            first_fault = faults[0] if faults else None
            elapsed = None if first_fault is None else first_fault["time_ns"]-start
            # The experiment's default LIMIT operand is 256. Permit the
            # bounded selection/arming path but reject an early unrelated
            # failure as evidence of the intended watchdog behavior.
            budget_ns = 256*256*CORE_NS
            check(elapsed is not None and
                  budget_ns <= elapsed <= budget_ns+16*CORE_NS+MONITOR_NS,
                  "watchdog_fault_timing", case=name, elapsed_ns=elapsed,
                  expected_min_ns=budget_ns,
                  expected_max_ns=budget_ns+16*CORE_NS+MONITOR_NS)
            if first_fault is not None:
                check(all(not _bit(row, "oe", miso) for row in
                          trace.between(first_fault["time_ns"], case_end)),
                      "watchdog_fault_output_not_released", case=name)

        for index, edge in enumerate(samples):
            actual = _match_edge(rises, edge)
            check(actual is not None, "sclk_sample_not_observed", case=name,
                  bit=index, scheduled_ns=edge)
            at_edge = trace.at(edge + MONITOR_NS)
            check(not _bit(at_edge, "ext", cs), "sample_while_deselected",
                  case=name, bit=index, time_ns=edge)
            if index < 8 and "command" in case:
                expected = (_number(case["command"]) >> (7-index)) & 1
                check(_bit(trace.at(edge, before=True), "ext", mosi) == expected,
                      "command_stimulus_mismatch", case=name, bit=index,
                      expected=expected)

        if kind in ("valid", "abort"):
            stop = cs_rise if cs_rise is not None else case_end
            observed_edges = rises[bisect.bisect_left(rises, start):
                                   bisect.bisect_right(rises, stop)]
            check(len(observed_edges) == len(samples),
                  "unlisted_sclk_rising_edges", case=name,
                  expected=len(samples), observed=len(observed_edges))

        if case.get("check_echo"):
            check(len(samples) == 16, "incomplete_echo_schedule", case=name,
                  sample_count=len(samples))
            byte = 0
            driven = True
            for index, edge in enumerate(samples[8:16]):
                before = trace.at(edge, before=True)
                value = _bit(before, "pins", miso)
                byte = (byte << 1) | value
                driven &= bool(_bit(before, "oe", miso))
                expected = (_number(case["command"]) >> (7-index)) & 1
                check(_bit(before, "oe", miso) == 1,
                      "reply_not_driven", case=name, bit=index, time_ns=edge)
                check(value == expected, "reply_bit_mismatch", case=name,
                      bit=index, expected=expected, observed=value)
                # Account conservatively for the +1 ns trace delay at each
                # endpoint; require an additional nanosecond of setup.
                interval = [trace.at(edge-CORE_NS)] + trace.between(
                    edge-CORE_NS, edge+CORE_NS+MONITOR_NS)
                check(all(_bit(row, "oe", miso) and
                          _bit(row, "pins", miso) == expected
                          for row in interval),
                      "reply_setup_hold", case=name, bit=index, time_ns=edge,
                      required_each_ns=CORE_NS)
            echoes.append(dict(case=name, expected=case.get("command"),
                               observed=byte, driven=driven))
            check(len(samples) == 16 and byte == _number(case["command"]) and
                  driven, "echo_not_complete_and_correct", case=name,
                  expected=case.get("command"), observed=byte, driven=driven)

        if cs_rise is not None:
            check(_match_edge(cs_rises, cs_rise) is not None,
                  "cs_deselection_not_observed", case=name,
                  scheduled_ns=cs_rise)
            next_index = bisect.bisect_right(cs_falls, cs_rise+MONITOR_NS)
            next_select = (cs_falls[next_index] if next_index < len(cs_falls)
                           else end)
            stop = min(next_select-1, end)
            interval = [trace.at(cs_rise)] + trace.between(cs_rise, stop)
            # Choose the first deassertion after the LAST driven observation,
            # rather than crediting an early off glitch followed by re-enable.
            last_on = max((row["time_ns"] for row in interval
                           if _bit(row, "oe", miso)), default=None)
            if last_on is None:
                release_time = cs_rise
            else:
                release_time = next((row["time_ns"] for row in interval
                                     if row["time_ns"] > last_on and
                                     not _bit(row, "oe", miso)), None)
            latency = None if release_time is None else release_time-cs_rise
            check(latency is not None and latency <= RELEASE_NS+MONITOR_NS,
                  "deselection_release_bound", case=name,
                  observed_ns=latency, bound_ns=RELEASE_NS,
                  observation_delay_ns=MONITOR_NS)
            deadline = cs_rise + RELEASE_NS + MONITOR_NS
            after = [trace.at(deadline)] + trace.between(deadline, stop)
            check(all(not _bit(row, "oe", miso) for row in after),
                  "deselected_miso_reenabled", case=name)
            releases.append(dict(case=name, latency_observed_ns=latency,
                                 bound_ns=RELEASE_NS))

    has_watchdog = any(c["kind"] == "watchdog" for c in schedule["cases"])
    status = _number(meta["final_spi_status"])
    check(status == (4 if has_watchdog else 0), "final_spi_status",
          expected=4 if has_watchdog else 0, observed=status)
    if has_watchdog:
        check(not _bit(trace.at(end), "oe", miso),
              "watchdog_did_not_release", time_ns=end)
    passed = not failures
    return dict(passed=passed, expectation_met=passed == expected_success,
                checks=checks, failure_counts=dict(failures), issues=issues,
                case_count=len(schedule["cases"]), echoes=echoes,
                releases=releases,
                worst_release_observed_ns=max(
                    (r["latency_observed_ns"] for r in releases
                     if r["latency_observed_ns"] is not None), default=None),
                final_spi_status=status,
                scope="Digital public-pin trace; no physical electrical claim.")


def uart_transitions(trace, pin, end_ns):
    """Compressed public output-latch/OE transitions, including initial state."""
    compressed = []
    previous = None
    for row in trace.rows:
        if row["time_ns"] > end_ns:
            break
        pair = (_bit(row, "pins", pin), _bit(row, "oe", pin))
        if pair != previous:
            compressed.append([row["time_ns"], *pair])
            previous = pair
    return compressed


def decode_uart(trace, pin, end_ns, period_ns=UART_PERIOD_NS):
    """Decode complete 8-N-1 frames from physical pins, with no firmware state."""
    errors = []
    frames = []
    previous = 1
    ready_after = -1
    for row in trace.rows:
        time_ns = row["time_ns"]
        line = _bit(row, "pins", pin) if _bit(row, "oe", pin) else 1
        falling = previous == 1 and line == 0
        previous = line
        if not falling or time_ns < ready_after:
            continue
        # Observation delay is consistent across a frame. Omit any trailing
        # frame whose complete stop bit lies beyond the recorded experiment.
        if time_ns + 10*period_ns > end_ns:
            break
        centers = [time_ns + period_ns*(index+0.5) for index in range(10)]
        observations = [trace.at(center) for center in centers]
        bits = [_bit(sample, "pins", pin) for sample in observations]
        driven = all(_bit(sample, "oe", pin) for sample in observations)
        byte = sum(bits[index+1] << index for index in range(8))
        if bits[0] != 0 or bits[9] != 1 or not driven:
            errors.append(dict(start_ns=time_ns, code="uart_framing",
                               start=bits[0], stop=bits[9], driven=driven))
        frames.append(dict(start_ns=time_ns, byte=byte))
        ready_after = time_ns + 9.5*period_ns
    for index, frame in enumerate(frames):
        expected = UART_PAYLOAD[index % len(UART_PAYLOAD)]
        if frame["byte"] != expected:
            errors.append(dict(code="uart_payload", frame=index,
                               expected=expected, observed=frame["byte"]))
    if not frames:
        errors.append(dict(code="uart_no_complete_frames"))
    first_drive = next((row["time_ns"] for row in trace.rows
                        if _bit(row, "oe", pin)), None)
    if first_drive is None:
        errors.append(dict(code="uart_never_driven"))
    elif any(not _bit(row, "oe", pin) for row in
             trace.between(first_drive, end_ns)):
        errors.append(dict(code="uart_drive_interrupted"))
    if frames:
        # One unfinished trailing frame is allowed; a UART that silently
        # stops after a correct prefix is not considered continuously active.
        max_gap = 11*period_ns
        if first_drive is not None and frames[0]["start_ns"]-first_drive > max_gap:
            errors.append(dict(code="uart_late_start"))
        for previous_frame, frame in zip(frames, frames[1:]):
            if frame["start_ns"]-previous_frame["start_ns"] > max_gap:
                errors.append(dict(code="uart_frame_gap", start_ns=frame["start_ns"]))
        remaining = end_ns-(frames[-1]["start_ns"]+10*period_ns)
        if remaining > max_gap:
            errors.append(dict(code="uart_stopped_before_end", remaining_ns=remaining))
    return dict(passed=not errors, frame_count=len(frames),
                bytes_hex=bytes(frame["byte"] for frame in frames).hex(),
                frames=frames, issues=errors)


def compare_uart(folders):
    """Require identical durations and exact latch/OE timing for all runs.

    The first folder is the reference. Truncation cannot be hidden by comparing
    only a common prefix. Each run is also independently decoded as 8-N-1.
    """
    records = []
    issues = []
    reference = None
    reference_end = None
    for folder in folders:
        try:
            meta, schedule, trace = _read(folder)
            end = _number(meta["stimulus_epoch_ns"]) + _number(schedule["duration_ns"])
            if (_number(meta.get("trace_end_ns", -1)) != end+2 or
                    trace.times[-1] != end+2):
                issues.append(dict(folder=str(folder), code="uart_trace_capture_duration",
                                   expected=end+2, metadata=meta.get("trace_end_ns"),
                                   csv_last=trace.times[-1]))
            transitions = uart_transitions(trace, meta["uart_pin"], end)
            decoded = decode_uart(trace, meta["uart_pin"], end)
        except (OSError, ValueError, KeyError) as error:
            issues.append(dict(folder=str(folder), code="input_error", detail=str(error)))
            continue
        if reference is None:
            reference = transitions
            reference_end = end
        if end != reference_end:
            issues.append(dict(folder=str(folder), code="uart_duration_mismatch",
                               expected=reference_end, observed=end))
        if transitions != reference:
            first = next((index for index, pair in enumerate(zip(transitions, reference))
                          if pair[0] != pair[1]), min(len(transitions), len(reference)))
            issues.append(dict(folder=str(folder), code="uart_trace_mismatch",
                               first_different_transition=first,
                               expected_count=len(reference), observed_count=len(transitions)))
        if not decoded["passed"]:
            issues.append(dict(folder=str(folder), code="uart_decode_failed",
                               details=decoded["issues"][:20]))
        records.append(dict(folder=str(folder), end_ns=end,
                            transition_count=len(transitions), decoded=decoded))
    if len(records) < 2:
        issues.append(dict(code="uart_comparison_requires_two_runs"))
    return dict(passed=not issues, issues=issues, runs=records,
                exact_output_and_enable_timing=not issues,
                expected_payload=UART_PAYLOAD.decode("ascii"),
                period_core_clocks=128)
