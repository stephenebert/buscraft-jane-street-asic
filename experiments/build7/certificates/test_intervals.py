# SPDX-License-Identifier: Apache-2.0
"""Independent cycle checks and destructive controls on in-memory copies."""
from collections import Counter
import json
import runpy
import unittest
from unittest.mock import patch

from .analyze import interval
from .evidence import ROOT, VIEWS, check_hash
from .verify import REPORT, calculate, compare, uart_eye, verify
from .windows import images, pxx_complete

Engine = runpy.run_path(str(ROOT / "test/build7_reference/model.py"))["Engine"]


def elapsed(words, start, end, phase, *, count=0, pins=0, command=0):
    machine = Engine(dict(enumerate(words)), pc=start, count=count)
    memory = [command] + [0] * 511
    counts = Counter()
    for tick in range(400000):
        if machine.pc == end and not machine.delay:
            return tick
        if not machine.running:
            raise AssertionError("interpreter stopped")
        machine.step(pins, tick % 4 == phase, memory, counts)
    raise AssertionError("interpreter did not reach the endpoint")


class TestIntervals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fw = images()

    def test_spi_all_modes_and_slots(self):
        for mode in range(4):
            w = self.fw[f"spi{mode}"]
            end = w.index(0xF007)
            for phase in range(4):
                n = elapsed(w, 5, end, phase, count=8)
                self.assertEqual(interval(w, 5, end, phase=phase, count=8)[0], (n, n))

    def test_usb_all_indices_and_slots(self):
        w = self.fw["device"]
        for index, end in enumerate(i for i, op in enumerate(w) if op == 0xB007):
            decisions = {4 + 2 * j: j != index for j in range(index + 1)}
            for phase in range(4):
                n = elapsed(w, 2, end, phase, command=index, pins=8)
                span, _ = interval(w, 2, end, phase=phase, matched=True, predicates=decisions)
                self.assertEqual(span, (n, n))

    def test_pxx_branches(self):
        w = self.fw["pxx"]
        low, high = pxx_complete(w)
        for phase in range(4):
            for feedback in (0, 8):
                n = elapsed(w, 95, 337, phase, count=1, pins=feedback)
                self.assertEqual(interval(w, 95, 337, count=1, matched=True, phase=phase)[0],
                                 (n, n))
                last = elapsed(w, 95, 441, phase, count=1, pins=feedback)
                self.assertLessEqual(low, last)
                self.assertLessEqual(last, high)

    def test_uart_outside_ideal_window(self):
        rows = json.loads(REPORT.read_bytes())["windows"]
        self.assertLess(uart_eye(rows, (48000,))["before_bit_closes"], 0)
        self.assertLess(uart_eye(rows, (52000,))["after_bit_opens"], 0)

    def test_wait_and_stretch(self):
        with self.assertRaisesRegex(ValueError, "unbounded external wait"):
            interval(self.fw["i2c"], 10, 21)
        with self.assertRaisesRegex(ValueError, "wait qualification"):
            interval(self.fw["sd"], 192, 195, count=1)
        with self.assertRaisesRegex(ValueError, "edge arm"):
            interval(self.fw["hx"], 6, 6, matched=True)

    def test_cycles_halt_and_unknown_count(self):
        for word, reason in [(0x3000, "cycle"), (0, "stop"), (0x7000, "count"),
                             (0xD000, "pause"), (0xE001, "watchdog")]:
            with self.assertRaisesRegex(ValueError, reason):
                interval([word, 0x1001, 0], 0, 1)

    def test_unconstrained_branch_must_terminate_on_both_sides(self):
        with self.assertRaisesRegex(ValueError, "cycle"):
            interval([0xA000, 0x3001, 0x1001, 0], 0, 2)

    def test_swapped_program(self):
        w = images()
        w["spi0"], w["spi2"] = w["spi2"], w["spi0"]
        with patch("experiments.build7.certificates.verify.images", return_value=w):
            with self.assertRaisesRegex(ValueError, "firmware"):
                calculate()

    def test_bad_hash_and_corrupted_capture(self):
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            check_hash(b"changed", "0" * 64)
        with self.assertRaisesRegex(ValueError, "exceeds"):
            compare({"upper_ns": {VIEWS[0]: 60}}, VIEWS[0], [60001])

    def test_false_bound_and_missing_evidence(self):
        candidate = json.loads(REPORT.read_bytes())
        with self.assertRaisesRegex(ValueError, "differs"):
            candidate["windows"]["crc69"]["upper_ns"][VIEWS[-1]] = 145
            verify(candidate)
        candidate = json.loads(REPORT.read_bytes())
        with self.assertRaisesRegex(ValueError, "differs"):
            del candidate["observations"][VIEWS[1]]
            verify(candidate)


if __name__ == "__main__":
    unittest.main()
