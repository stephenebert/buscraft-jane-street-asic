# SPDX-License-Identifier: Apache-2.0
"""Hand-constructed traces challenge the observer without candidate firmware."""
import csv
import json
from pathlib import Path
import tempfile
import unittest

from experiments.max31855.audit import (
    Trace, WATCHDOG_NS, UART_PERIOD_NS, audit_run, compare_uart, decode_uart,
    decode_word,
)


class CapturedRun:
    """Small independent event recorder, deliberately not the RTL fixture."""
    def __init__(self, folder, word=0x01941400, bits=32, kind="valid"):
        self.folder = Path(folder)
        self.word = word
        self.epoch = 1000
        self.start = 2000
        self.points = {0: dict(pins=0, oe=0, ext=4, status=0x20, ui=0)}
        self.samples = [self.start + 3200 + 6400 * i for i in range(bits)]
        self.event(self.start, ext=0)
        if bits:
            self.event(self.start + 100, oe=1, pins=(word >> 31) & 1)
        for i, sample in enumerate(self.samples):
            self.event(sample, ext=2)
            if kind != "watchdog" or i < bits - 1:
                self.event(sample + 3200, ext=0)
            if i + 1 < bits:
                self.event(sample + 3300, pins=(word >> (30 - i)) & 1)
        self.rise = (self.samples[-1] + 6400 if bits else self.start + 3200)
        if kind == "watchdog":
            self.rise = None
            fault = self.start + WATCHDOG_NS + 300
            self.event(fault, oe=0, status=0x80)
            self.finish = fault + 1000
        else:
            self.event(self.rise, ext=4)
            self.event(self.rise + 200, oe=0)
            self.finish = self.rise + 4000
        self.end = self.finish + 1000
        self.meta = dict(stimulus_epoch_ns=self.epoch, trace_end_ns=self.end + 2,
                         final_sensor_status=4 if kind == "watchdog" else 0,
                         mapping=[0, 1, 2, 3], uart_pin=7, engine=0,
                         raw_word=word, watchdog=64, phase_ns=1,
                         host_writes_during_stimulus=0)
        if word == 0x01941400:
            self.meta["expected_fields"] = dict(thermocouple_quarters=101,
                cold_junction_sixteenths=320, fault=0, fault_detail=0, reserved=0)
        self.case = dict(name="hand_frame", kind=kind,
                         start_ns=self.start - self.epoch,
                         end_ns=self.finish - self.epoch,
                         sample_ns=[t - self.epoch for t in self.samples])
        if self.rise is not None:
            self.case["cs_rise_ns"] = self.rise - self.epoch
        # Freeze the intended stimulus before corrupting captured observations.
        self.schedule = dict(duration_ns=self.end - self.epoch, cases=[self.case],
            external_events=[dict(time_ns=t - self.epoch, ext=values["ext"])
                for t, values in sorted(self.points.items()) if t >= self.epoch and "ext" in values])

    def event(self, time, **values):
        self.points.setdefault(time, {}).update(values)

    def write(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / "meta.json").write_text(json.dumps(self.meta))
        (self.folder / "schedule.json").write_text(json.dumps(self.schedule))
        state = {}
        rows = []
        for time, changed in sorted(self.points.items()):
            state.update(changed)
            row = dict(state, time_ns=time + 1 if time else 0)
            row["inputs"] = (row["pins"] & row["oe"]) | (row["ext"] & ~row["oe"] & 255)
            rows.append(row)
        rows.append(dict(rows[-1], time_ns=self.end + 2))
        self.write_rows(rows)
        return self.folder

    def write_rows(self, rows):
        with (self.folder / "trace.csv").open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=["time_ns", "pins", "oe", "ext", "inputs", "status", "ui"])
            writer.writeheader()
            for row in rows:
                writer.writerow({key: value if key == "time_ns" else f"{value:x}" for key, value in row.items()})


def uart_run(folder, payload=b"BCBC", stop_early=False):
    run = CapturedRun(folder)
    run.points = {0: dict(pins=128, oe=128, ext=4, status=0x20, ui=0)}
    start = 1000
    for index, value in enumerate(payload):
        frame = start + index * 10 * UART_PERIOD_NS
        bits = [0] + [(value >> i) & 1 for i in range(8)] + [1]
        for i, level in enumerate(bits):
            run.event(frame + i * UART_PERIOD_NS, pins=level << 7)
    run.end = start + (len(payload) * 10 + (25 if stop_early else 1)) * UART_PERIOD_NS
    run.meta["trace_end_ns"] = run.end + 2
    run.schedule["duration_ns"] = run.end - run.epoch
    return run


class Max31855AuditTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)

    def audit(self, run):
        return audit_run(run.write())

    def assert_fails(self, run, code):
        result = self.audit(run)
        self.assertFalse(result["passed"])
        self.assertIn(code, result["failure_counts"], result["errors"])
        return result

    def test_complete_literal_temperature_frame(self):
        result = self.audit(CapturedRun(self.folder))
        self.assertTrue(result["passed"], result["errors"])
        self.assertEqual(result["metrics"]["sampled_bits"], 32)
        self.assertEqual(result["metrics"]["full_frames"], 1)

    def test_signed_fields_and_fault_bits(self):
        self.assertEqual(decode_word(0xff5c1400), dict(thermocouple_quarters=-41,
            cold_junction_sixteenths=320, fault=0, fault_detail=0, reserved=0))
        self.assertEqual(decode_word(0x0001f7f4), dict(thermocouple_quarters=0,
            cold_junction_sixteenths=-129, fault=1, fault_detail=4, reserved=0))
        self.assertEqual(decode_word(0x00020008)["reserved"], 3)

    def test_aborted_prefix_and_zero_clocks(self):
        for bits in (0, 1, 8, 16, 24, 31, 32):
            with self.subTest(bits=bits):
                result = self.audit(CapturedRun(self.folder, bits=bits, kind="abort"))
                self.assertTrue(result["passed"], result["errors"])

    def test_reply_corruption_and_literal_oracle(self):
        run = CapturedRun(self.folder, word=0x00010001)
        run.meta["expected_fields"] = dict(thermocouple_quarters=0,
            cold_junction_sixteenths=0, fault=1, fault_detail=1, reserved=0)
        # Hold every observed bit except D16 unchanged; metadata remains original.
        run.event(run.samples[14] + 3300, pins=0)
        result = self.assert_fails(run, "reply_bits")
        self.assertIn("decoded_fields", result["failure_counts"])

    def test_swapped_bits_cannot_pass_the_raw_oracle(self):
        run = CapturedRun(self.folder)
        run.event(run.start + 100, pins=1)
        self.assert_fails(run, "reply_bits")

    def test_setup_and_hold_are_independent_of_sample_value(self):
        for delta in (-40, 40):
            run = CapturedRun(self.folder)
            first = run.samples[0]
            run.event(first + delta, oe=0)
            run.event(first + delta + 10, oe=1)
            self.assert_fails(run, "reply_setup_hold")

    def test_high_phase_glitch_away_from_sample_is_rejected(self):
        run = CapturedRun(self.folder)
        run.event(run.samples[0] + 500, pins=1)
        run.event(run.samples[0] + 600, pins=0)
        self.assert_fails(run, "reply_high_phase")

    def test_last_bit_is_held_until_deselection(self):
        run = CapturedRun(self.folder)
        run.event(run.samples[-1] + 4000, oe=0)
        self.assert_fails(run, "last_bit_hold")

    def test_abort_does_not_excuse_insufficient_final_hold(self):
        run = CapturedRun(self.folder, bits=1, kind="abort")
        run.points.pop(run.rise)
        run.points.pop(run.rise + 200)
        run.rise = run.samples[0] + 25
        run.event(run.rise, ext=4, oe=0)
        run.case["cs_rise_ns"] = run.rise - run.epoch
        run.schedule["external_events"] = [dict(time_ns=t - run.epoch, ext=values["ext"])
            for t, values in sorted(run.points.items()) if t >= run.epoch and "ext" in values]
        self.assert_fails(run, "reply_setup_hold")

    def test_delayed_release_and_later_reenable_are_rejected(self):
        run = CapturedRun(self.folder)
        run.points.pop(run.rise + 200)
        run.event(run.rise + 850, oe=0)
        self.assert_fails(run, "release_deadline")
        run = CapturedRun(self.folder)
        run.event(run.rise + 1000, oe=1)
        run.event(run.rise + 1100, oe=0)
        self.assert_fails(run, "release_deadline")

    def test_watchdog_prefix_and_high_clock_release(self):
        run = CapturedRun(self.folder, bits=31, kind="watchdog")
        result = self.audit(run)
        self.assertTrue(result["passed"], result["errors"])
        self.assertEqual(result["metrics"]["watchdogs"][0]["fault_elapsed_ns"], WATCHDOG_NS + 301)

    def test_early_late_and_missing_watchdogs_fail(self):
        for delay in (-100, 850, None):
            run = CapturedRun(self.folder, bits=8, kind="watchdog")
            run.points.pop(run.start + WATCHDOG_NS + 300)
            if delay is not None:
                run.event(run.start + WATCHDOG_NS + delay, oe=0, status=0x80)
            self.assert_fails(run, "watchdog_fault_timing")

    def test_stimulus_is_bound_to_observed_external_pins(self):
        run = CapturedRun(self.folder)
        run.points[run.samples[0]]["ext"] = 0
        self.assert_fails(run, "external_event_count")

    def test_unlisted_clock_rise_is_rejected(self):
        run = CapturedRun(self.folder)
        run.case["sample_ns"].pop()
        self.assert_fails(run, "unlisted_sclk_rising_edges")

    def test_abort_label_is_checked_against_observed_edge_count_and_offset(self):
        run = CapturedRun(self.folder, bits=8, kind="abort")
        old_rise = run.rise
        run.rise -= 50
        run.points[run.rise] = run.points.pop(old_rise)
        run.case.update(cs_rise_ns=run.rise-run.epoch, abort_index=8,
                        abort_side="before", abort_offset_clocks=1)
        for event in run.schedule["external_events"]:
            if event["time_ns"] == old_rise - run.epoch:
                event["time_ns"] -= 50
        self.assertTrue(self.audit(run)["passed"])
        run.case["abort_index"] = 9
        self.assert_fails(run, "abort_index_placement")
        run.case.update(abort_index=7, abort_side="after")
        self.assert_fails(run, "abort_offset_placement")

    def test_fast_clock_schedule_cannot_agree_with_itself(self):
        run = CapturedRun(self.folder)
        earlier = run.samples[0] - 50
        run.points[earlier] = run.points.pop(run.samples[0])
        run.case["sample_ns"][0] -= 50
        for event in run.schedule["external_events"]:
            if event["time_ns"] == run.samples[0] - run.epoch:
                event["time_ns"] -= 50
        self.assert_fails(run, "sclk_low_or_cs_setup")

    def test_final_clock_hold_schedule_cannot_be_shortened(self):
        run = CapturedRun(self.folder)
        old_rise = run.rise
        run.rise -= 50
        run.points[run.rise] = run.points.pop(old_rise)
        run.case["cs_rise_ns"] -= 50
        for event in run.schedule["external_events"]:
            if event["time_ns"] == old_rise - run.epoch:
                event["time_ns"] -= 50
        self.assert_fails(run, "final_clock_to_cs_hold")

    def test_ownership_and_host_service_are_rejected(self):
        run = CapturedRun(self.folder)
        run.event(run.samples[0] + 100, oe=9)
        self.assert_fails(run, "unexpected_output_owner")
        run = CapturedRun(self.folder)
        run.event(run.samples[0] + 100, ui=1)
        self.assert_fails(run, "host_ui_changed_during_stimulus")
        run = CapturedRun(self.folder)
        run.meta["host_writes_during_stimulus"] = 1
        self.assert_fails(run, "host_service_during_stimulus")

    def test_startup_and_idle_cannot_drive(self):
        for kind in ("startup_selected", "idle"):
            run = CapturedRun(self.folder, bits=0)
            run.case["kind"] = kind
            self.assertTrue(self.audit(run)["passed"])
            run.event(run.start + 100, oe=1)
            self.assert_fails(run, "startup_or_idle_drive")

    def test_missing_capture_tail_cannot_pass(self):
        run = CapturedRun(self.folder)
        run.meta["trace_end_ns"] -= 1
        self.assert_fails(run, "trace_capture_duration")

    def test_negative_expectation_does_not_invert_failures(self):
        run = CapturedRun(self.folder)
        run.meta["raw_word"] ^= 1
        result = audit_run(run.write(), expected_success=False)
        self.assertFalse(result["passed"])
        self.assertTrue(result["expectation_met"])
        self.assertIn("reply_bits", result["failure_counts"])

    def test_uart_independent_decode_and_exact_pair(self):
        first = uart_run(self.folder / "first").write()
        second = uart_run(self.folder / "second").write()
        result = compare_uart([first, second])
        self.assertTrue(result["passed"], result["errors"])
        self.assertEqual(result["metrics"]["runs"][0]["decoded"]["bytes_hex"], "42434243")

    def test_same_wrong_uart_in_both_runs_fails(self):
        first = uart_run(self.folder / "first", payload=b"BBBB").write()
        second = uart_run(self.folder / "second", payload=b"BBBB").write()
        result = compare_uart([first, second])
        self.assertFalse(result["passed"])
        self.assertIn("uart_decode_failed", result["failure_counts"])

    def test_uart_timing_perturbation_cannot_hide_in_equal_bytes(self):
        first = uart_run(self.folder / "first").write()
        altered = uart_run(self.folder / "second")
        values = altered.points.pop(1000)
        altered.points[1001] = values
        result = compare_uart([first, altered.write()])
        self.assertFalse(result["passed"])
        self.assertIn("uart_trace_mismatch", result["failure_counts"])

    def test_uart_glitch_and_early_stop(self):
        run = uart_run(self.folder)
        run.event(2000, pins=128)
        run.event(2100, pins=0)
        run.write()
        result = decode_uart(Trace(self.folder / "trace.csv"), 7, run.end)
        self.assertFalse(result["passed"])
        self.assertIn("uart_bit_glitch", result["failure_counts"])
        run = uart_run(self.folder, stop_early=True)
        run.write()
        result = decode_uart(Trace(self.folder / "trace.csv"), 7, run.end)
        self.assertIn("uart_stopped_before_end", result["failure_counts"])


if __name__ == "__main__":
    unittest.main()
