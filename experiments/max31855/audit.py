# SPDX-License-Identifier: Apache-2.0
"""Observe the MAX31855 experiment at its public pins.

No assembler, firmware generator, stimulus generator or instruction model is
imported. Scheduled stimulus is first matched to the captured external pins.
The settled monitor records changes one nanosecond after their physical event;
interval tests account for that offset rather than treating it as setup time.
"""

import bisect
from collections import Counter
import csv
import json
from pathlib import Path

CORE_NS = 50
MONITOR_NS = 1
RELEASE_NS = 16 * CORE_NS
WATCHDOG_NS = 64 * 256 * CORE_NS
UART_PERIOD_NS = 128 * CORE_NS
UART_PAYLOAD = b"BC"


class Trace:
    def __init__(self, path):
        with Path(path).open(newline="") as handle:
            self.rows = [dict(time_ns=int(row["time_ns"]),
                              **{field: int(row[field], 16) for field in
                                 ("pins", "oe", "ext", "inputs", "status", "ui")
                                 if field in row}) for row in csv.DictReader(handle)]
        if not self.rows:
            raise ValueError("empty trace")
        self.times = [row["time_ns"] for row in self.rows]
        if self.times != sorted(self.times) or len(set(self.times)) != len(self.times):
            raise ValueError("trace times must be strictly increasing")

    def at(self, time_ns, before=False):
        find = bisect.bisect_left if before else bisect.bisect_right
        return self.rows[max(find(self.times, time_ns) - 1, 0)]

    def between(self, start_ns, end_ns):
        return self.rows[bisect.bisect_left(self.times, start_ns):
                         bisect.bisect_right(self.times, end_ns)]

    def edges(self, field, pin, rising=True):
        previous = bit(self.rows[0], field, pin)
        edges = []
        for row in self.rows[1:]:
            current = bit(row, field, pin)
            if current != previous and current == int(rising):
                edges.append(row["time_ns"])
            previous = current
        return edges

    def physical_interval(self, start_ns, end_ns):
        """States during physical [start,end), using the known monitor delay."""
        start = start_ns + MONITOR_NS
        end = end_ns + MONITOR_NS
        return [self.at(start)] + self.rows[bisect.bisect_right(self.times, start):
                                          bisect.bisect_left(self.times, end)]


def bit(row, field, pin):
    return (row[field] >> pin) & 1


def number(value):
    return int(value, 0) if isinstance(value, str) else int(value)


def read_run(folder):
    folder = Path(folder)
    return (json.loads((folder / "meta.json").read_text()),
            json.loads((folder / "schedule.json").read_text()),
            Trace(folder / "trace.csv"))


def decode_word(word):
    """Datasheet bit fields, with signed temperatures in their native units."""
    thermocouple = (word >> 18) & 0x3fff
    junction = (word >> 4) & 0xfff
    return dict(thermocouple_quarters=thermocouple - 0x4000 if thermocouple & 0x2000 else thermocouple,
                cold_junction_sixteenths=junction - 0x1000 if junction & 0x800 else junction,
                fault=(word >> 16) & 1, fault_detail=word & 7,
                reserved=(((word >> 17) & 1) << 1) | ((word >> 3) & 1))


class Checks:
    def __init__(self):
        self.count = 0
        self.failures = Counter()
        self.errors = []

    def check(self, condition, code, **details):
        self.count += 1
        if not condition:
            self.failures[code] += 1
            if len(self.errors) < 200:
                self.errors.append(dict(code=code, **details))

    def result(self, metrics, expected_success=True):
        passed = not self.failures
        return dict(passed=passed, expectation_met=passed == expected_success,
                    checks=self.count, failure_counts=dict(self.failures),
                    errors=self.errors, issues=self.errors, metrics=metrics)


def match_edge(edges, physical_time):
    index = bisect.bisect_left(edges, physical_time)
    return (edges[index] if index < len(edges) and
            edges[index] <= physical_time + MONITOR_NS else None)


def audit_run(folder, expected_success=True):
    """Return observed contract failures, including for deliberate wrong controls."""
    checks = Checks()
    check = checks.check
    metrics = dict(cases=0, sampled_bits=0, full_frames=0, replies=[],
                   releases=[], watchdogs=[])
    try:
        meta, schedule, trace = read_run(folder)
        epoch = number(meta["stimulus_epoch_ns"])
        end = epoch + number(schedule["duration_ns"])
        so, sclk, cs, unused = map(number, meta["mapping"])
        uart = number(meta["uart_pin"])
        word = number(meta["raw_word"])
        expected_fields = meta.get("expected_fields")
        check(len({so, sclk, cs, unused}) == 4 and
              all(0 <= pin < 8 for pin in (so, sclk, cs, unused, uart)) and
              uart not in (so, sclk, cs), "pin_mapping")
        check(0 <= word <= 0xffffffff, "raw_word_range")
        check(number(meta["watchdog"]) == 64, "watchdog_contract")
        check(trace.times[0] == 0, "trace_origin")
        check(number(meta.get("trace_end_ns", -1)) == end + 2 and
              trace.times[-1] == end + 2, "trace_capture_duration",
              expected=end + 2, csv_last=trace.times[-1], metadata=meta.get("trace_end_ns"))
        check(meta.get("host_writes_during_stimulus") == 0,
              "host_service_during_stimulus")
        observed_ui = {row.get("ui") for row in
                       trace.physical_interval(epoch, end)}
        check(None not in observed_ui and len(observed_ui) == 1,
              "host_ui_changed_during_stimulus")
        allowed = (1 << so) | (1 << uart)
        for row in trace.rows:
            check(not row["oe"] & ~allowed, "unexpected_output_owner",
                  time_ns=row["time_ns"], oe=row["oe"])
            check(row["inputs"] == ((row["pins"] & row["oe"]) |
                                     (row["ext"] & ~row["oe"] & 255)),
                  "resolved_pin_mismatch", time_ns=row["time_ns"])

        # Match the complete stimulus, including deselected clock changes.
        expected_changes = []
        previous = trace.at(epoch, before=True)["ext"]
        events = schedule.get("external_events")
        check(isinstance(events, list), "missing_external_event_schedule")
        last_time = -1
        for event in events or []:
            relative, external = number(event["time_ns"]), number(event["ext"])
            check(0 <= relative <= end - epoch and relative >= last_time,
                  "external_schedule_order")
            last_time = relative
            if external != previous:
                expected_changes.append((epoch + relative, external))
                previous = external
        observed_changes = []
        previous = trace.at(epoch, before=True)["ext"]
        for row in trace.between(epoch, end + MONITOR_NS):
            if row["ext"] != previous:
                observed_changes.append((row["time_ns"], row["ext"]))
                previous = row["ext"]
        check(len(expected_changes) == len(observed_changes),
              "external_event_count", expected=len(expected_changes),
              observed=len(observed_changes))
        for index, (wanted, actual) in enumerate(zip(expected_changes, observed_changes)):
            check(wanted[1] == actual[1] and wanted[0] <= actual[0] <= wanted[0] + MONITOR_NS,
                  "external_event_mismatch", index=index, expected=wanted, observed=actual)

        rises = trace.edges("ext", sclk)
        falls = trace.edges("ext", sclk, False)
        cs_rises = trace.edges("ext", cs)
        cs_falls = trace.edges("ext", cs, False)
        cases = schedule["cases"]
        check(bool(cases), "empty_case_schedule")
        for index, case in enumerate(cases):
            name = case.get("name", str(index))
            kind = case["kind"]
            start = epoch + number(case["start_ns"])
            finish = epoch + number(case["end_ns"])
            samples = [epoch + number(value) for value in case.get("sample_ns", [])]
            deselect = (None if case.get("cs_rise_ns") is None else
                        epoch + number(case["cs_rise_ns"]))
            metrics["cases"] += 1
            check(kind in ("startup_selected", "idle", "valid", "abort", "watchdog"),
                  "unknown_case_kind", case=name)
            check(epoch <= start < finish <= end and
                  samples == sorted(set(samples)) and
                  all(start < value < finish for value in samples),
                  "case_schedule_range", case=name)
            if kind in ("valid", "abort", "watchdog"):
                check(match_edge(cs_falls, start) is not None,
                      "cs_assertion_not_observed", case=name)
                previous_deselection = bisect.bisect_left(cs_rises, start) - 1
                if previous_deselection >= 0:
                    gap = start - (cs_rises[previous_deselection] - MONITOR_NS)
                    check(gap >= 64 * CORE_NS, "cs_high_gap", case=name, observed_ns=gap)
            if kind in ("startup_selected", "idle"):
                stop = deselect if deselect is not None else finish
                check(all(not bit(row, "oe", so) for row in
                          trace.physical_interval(start, stop)),
                      "startup_or_idle_drive", case=name)
            public = trace.at(finish, before=True)["status"]
            check((public & 0xe0) == (0x80 if kind == "watchdog" else 0x20),
                  "case_execution_status", case=name, observed=public & 0xe0)
            first_fault = None
            if kind != "watchdog":
                check(all((row["status"] & 0xe0) == 0x20 for row in
                          trace.physical_interval(start, finish)),
                      "unexpected_execution_state", case=name)
            if kind == "watchdog":
                fault_rows = [row for row in trace.between(start, finish)
                              if row["status"] & 0x80]
                first_fault = fault_rows[0] if fault_rows else None
                elapsed = None if first_fault is None else first_fault["time_ns"] - start
                check(elapsed is not None and WATCHDOG_NS <= elapsed <= WATCHDOG_NS + RELEASE_NS + MONITOR_NS,
                      "watchdog_fault_timing", case=name, observed_ns=elapsed,
                      min_ns=WATCHDOG_NS, max_ns=WATCHDOG_NS + RELEASE_NS + MONITOR_NS)
                if first_fault is not None:
                    check(all(not bit(row, "oe", so) for row in
                              trace.between(first_fault["time_ns"], finish)),
                          "watchdog_release", case=name)
                metrics["watchdogs"].append(dict(case=name, fault_elapsed_ns=elapsed))

            selected_end = deselect if deselect is not None else finish
            selected_rises = rises[bisect.bisect_left(rises, start):
                                   bisect.bisect_right(rises, selected_end)]
            if kind in ("valid", "abort", "watchdog"):
                check(len(selected_rises) == len(samples), "unlisted_sclk_rising_edges",
                      case=name, expected=len(samples), observed=len(selected_rises))
                check(len(samples) <= 32 and (kind != "valid" or len(samples) == 32),
                      "frame_sample_count", case=name, count=len(samples))
            if kind in ("valid", "abort", "watchdog"):
                actual_rises = [edge - MONITOR_NS for edge in selected_rises]
                actual_falls = [edge - MONITOR_NS for edge in falls
                                if start + MONITOR_NS < edge <= selected_end + MONITOR_NS]
                previous_fall = start
                for rise in actual_rises:
                    preceding = [edge for edge in actual_falls if previous_fall <= edge < rise]
                    low_start = preceding[-1] if preceding else previous_fall
                    check(rise - low_start >= 64 * CORE_NS, "sclk_low_or_cs_setup",
                          case=name, observed_ns=rise - low_start)
                    following = next((edge for edge in actual_falls if edge > rise), None)
                    if following is not None:
                        check(following - rise >= 64 * CORE_NS, "sclk_high_width",
                              case=name, observed_ns=following - rise)
                        previous_fall = following
                if kind == "abort" and case.get("abort_index") is not None:
                    abort_index = number(case["abort_index"])
                    side = case.get("abort_side")
                    check(0 <= abort_index < 32 and side in ("before", "after"),
                          "abort_identity", case=name)
                    expected_count = abort_index + int(side == "after")
                    check(len(actual_rises) == expected_count,
                          "abort_index_placement", case=name,
                          expected=expected_count, observed=len(actual_rises))
                    if side == "before":
                        boundary = actual_falls[-1] if actual_falls else start
                        expected_offset = 63 * CORE_NS
                    else:
                        boundary = actual_rises[-1] if actual_rises else start
                        offset = number(case.get("abort_offset_clocks", -1))
                        check(1 <= offset <= 12, "abort_offset_contract", case=name)
                        expected_offset = offset * CORE_NS
                    check(deselect is not None and deselect - boundary == expected_offset,
                          "abort_offset_placement", case=name, expected_ns=expected_offset,
                          observed_ns=None if deselect is None else deselect - boundary)
                if kind == "valid":
                    check(bool(actual_falls) and deselect is not None and
                          deselect - actual_falls[-1] >= 64 * CORE_NS,
                          "final_clock_to_cs_hold", case=name)
            observed = 0
            driven = True
            for offset, sample in enumerate(samples):
                check(match_edge(rises, sample) is not None,
                      "sclk_sample_not_observed", case=name, bit=offset)
                at_sample = trace.at(sample, before=True)
                expected_bit = (word >> (31 - offset)) & 1 if offset < 32 else 0
                value = bit(at_sample, "pins", so)
                enabled = bit(at_sample, "oe", so)
                observed = (observed << 1) | value
                driven &= bool(enabled)
                check(not bit(trace.at(sample + MONITOR_NS), "ext", cs),
                      "sample_while_deselected", case=name, bit=offset)
                check(enabled and value == expected_bit, "reply_bits", case=name,
                      bit=offset, expected=expected_bit, observed=value, driven=bool(enabled))
                check(all(bit(row, "oe", so) and bit(row, "pins", so) == expected_bit
                          for row in trace.physical_interval(sample - CORE_NS, sample + CORE_NS)),
                      "reply_setup_hold", case=name, bit=offset, required_each_ns=CORE_NS)
                next_fall_index = bisect.bisect_right(falls, sample + MONITOR_NS)
                next_fall = (falls[next_fall_index] - MONITOR_NS
                             if next_fall_index < len(falls) else finish)
                high_end = min(next_fall, selected_end)
                if kind == "watchdog" and first_fault is not None:
                    high_end = min(high_end, first_fault["time_ns"] - MONITOR_NS)
                check(all(bit(row, "oe", so) and bit(row, "pins", so) == expected_bit
                          for row in trace.physical_interval(sample, high_end)),
                      "reply_high_phase", case=name, bit=offset)
                metrics["sampled_bits"] += 1
            if samples:
                metrics["replies"].append(dict(case=name, bits=len(samples),
                    expected=word >> (32 - min(len(samples), 32)), observed=observed, driven=driven))
            if kind == "valid" and len(samples) == 32:
                metrics["full_frames"] += 1
                check(driven and observed == word, "reply_bits", case=name,
                      expected=word, observed=observed, driven=driven)
                # A complete read keeps the final bit until CS deasserts.
                check(deselect is not None and all(
                    bit(row, "oe", so) and bit(row, "pins", so) == (word & 1)
                    for row in trace.physical_interval(samples[-1], selected_end)),
                    "last_bit_hold", case=name)
                if expected_fields is not None:
                    fields = decode_word(observed)
                    check(fields == expected_fields, "decoded_fields", case=name,
                          expected=expected_fields, observed=fields)
                    check(fields["reserved"] == 0 and
                          fields["fault"] == int(bool(fields["fault_detail"])),
                          "sensor_field_consistency", case=name, observed=fields)
                    metrics["replies"][-1]["fields"] = fields

            if deselect is not None:
                check(start <= deselect < finish and match_edge(cs_rises, deselect) is not None,
                      "cs_deselection_not_observed", case=name)
                next_index = bisect.bisect_right(cs_falls, deselect + MONITOR_NS)
                next_select = (cs_falls[next_index] - MONITOR_NS
                               if next_index < len(cs_falls) else end)
                stop = min(next_select, end)
                interval = trace.physical_interval(deselect, stop)
                last_on = max((row["time_ns"] for row in interval if bit(row, "oe", so)), default=None)
                release = (deselect if last_on is None else next(
                    (row["time_ns"] for row in interval
                     if row["time_ns"] > last_on and not bit(row, "oe", so)), None))
                latency = None if release is None else release - deselect
                check(latency is not None and latency <= RELEASE_NS + MONITOR_NS,
                      "release_deadline", case=name, observed_ns=latency)
                check(all(not bit(row, "oe", so) for row in
                          trace.physical_interval(deselect + RELEASE_NS + MONITOR_NS, stop)),
                      "deselected_output_reenabled", case=name)
                metrics["releases"].append(dict(case=name, observed_ns=latency))
        expected_final = 4 if any(case["kind"] == "watchdog" for case in cases) else 0
        check(number(meta["final_sensor_status"]) == expected_final,
              "final_sensor_status", expected=expected_final,
              observed=meta["final_sensor_status"])
        metrics["worst_release_observed_ns"] = max(
            (value["observed_ns"] for value in metrics["releases"]
             if value["observed_ns"] is not None), default=None)
        metrics["scope"] = "Settled public-pin RTL trace; no electrical, SDF or silicon claim."
    except (OSError, ValueError, TypeError, KeyError, IndexError) as error:
        check(False, "input_error", detail=str(error))
    return checks.result(metrics, expected_success)


def uart_transitions(trace, pin, end):
    result = []
    previous = None
    for row in trace.rows:
        if row["time_ns"] > end:
            break
        current = (bit(row, "pins", pin), bit(row, "oe", pin))
        if current != previous:
            result.append([row["time_ns"], *current])
            previous = current
    return result


def decode_uart(trace, pin, end):
    """Decode BC repeats, reject framing faults, glitches and silent stopping."""
    checks = Checks()
    frames = []
    previous = 1
    ready = -1
    period = UART_PERIOD_NS
    first_drive = None
    for row in trace.rows:
        when = row["time_ns"]
        if when > end:
            break
        enabled = bit(row, "oe", pin)
        if enabled and first_drive is None:
            first_drive = when
        if first_drive is not None:
            checks.check(enabled, "uart_drive_interrupted", time_ns=when)
        level = bit(row, "pins", pin) if enabled else 1
        falling = previous == 1 and level == 0
        previous = level
        if not falling or when < ready or when + 10 * period > end:
            continue
        centers = [trace.at(when + (i + 0.5) * period) for i in range(10)]
        values = [bit(sample, "pins", pin) for sample in centers]
        byte = sum(values[i + 1] << i for i in range(8))
        checks.check(values[0] == 0 and values[9] == 1 and
                     all(bit(sample, "oe", pin) for sample in centers),
                     "uart_framing", start_ns=when)
        checks.check(byte == UART_PAYLOAD[len(frames) % len(UART_PAYLOAD)],
                     "uart_payload", frame=len(frames), observed=byte)
        for i, value in enumerate(values):
            # Ignore exact bit boundaries, but require the whole interior;
            # center-only sampling could accept additional pulse glitches.
            interior = [trace.at(when + i * period + 1)] + trace.between(
                when + i * period + 1, when + (i + 1) * period - 1)
            checks.check(all(bit(sample, "oe", pin) and bit(sample, "pins", pin) == value
                             for sample in interior), "uart_bit_glitch", frame=len(frames), bit=i)
        frames.append(dict(start_ns=when, byte=byte))
        ready = when + 9.5 * period
    checks.check(bool(frames), "uart_no_complete_frames")
    checks.check(first_drive is not None, "uart_never_driven")
    if frames:
        checks.check(frames[0]["start_ns"] - first_drive <= 11 * period, "uart_late_start")
        for left, right in zip(frames, frames[1:]):
            checks.check(right["start_ns"] - left["start_ns"] <= 11 * period, "uart_frame_gap")
        checks.check(end - (frames[-1]["start_ns"] + 10 * period) <= 11 * period,
                     "uart_stopped_before_end")
    result = checks.result(dict(frame_count=len(frames), frames=frames,
                                bytes_hex=bytes(frame["byte"] for frame in frames).hex()))
    result.update(result["metrics"])
    return result


def compare_uart(folders):
    checks = Checks()
    records = []
    reference = None
    reference_end = None
    for folder in folders:
        try:
            meta, schedule, trace = read_run(folder)
            end = number(meta["stimulus_epoch_ns"]) + number(schedule["duration_ns"])
            checks.check(number(meta["trace_end_ns"]) == end + 2 and trace.times[-1] == end + 2,
                         "uart_trace_capture_duration", folder=str(folder))
            transitions = uart_transitions(trace, number(meta["uart_pin"]), end)
            decoded = decode_uart(trace, number(meta["uart_pin"]), end)
            if reference is None:
                reference, reference_end = transitions, end
            checks.check(end == reference_end, "uart_duration_mismatch", folder=str(folder))
            checks.check(transitions == reference, "uart_trace_mismatch", folder=str(folder))
            checks.check(decoded["passed"], "uart_decode_failed", folder=str(folder),
                         details=decoded["errors"][:20])
            records.append(dict(folder=str(folder), transition_count=len(transitions), decoded=decoded))
        except (OSError, ValueError, KeyError, TypeError) as error:
            checks.check(False, "input_error", folder=str(folder), detail=str(error))
    checks.check(len(records) >= 2, "uart_comparison_requires_two_runs")
    return checks.result(dict(runs=records, payload="BC", period_core_clocks=128,
                              exact_output_and_enable_timing=not checks.failures))
