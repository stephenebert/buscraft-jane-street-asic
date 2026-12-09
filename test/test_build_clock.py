# SPDX-License-Identifier: Apache-2.0
"""A selected period alone cannot certify an observed simulation clock."""
import unittest

from build_clock import check_edges, period_ps


class BuildClockTests(unittest.TestCase):
    def test_current_and_historical_clock_values_are_explicit(self):
        self.assertEqual(period_ps('20000'), 20000)
        self.assertEqual(period_ps('25000'), 25000)
        self.assertEqual(period_ps('50000'), 50000)
        for value in ('25', '', '25e3', '25000.0', 25000, True, None):
            with self.assertRaises(ValueError):
                period_ps(value)

    def test_actual_clock_edges_and_complete_interval_are_required(self):
        for period in (20000, 25000, 50000):
            edges = [1 + period // 2 + i * period for i in range(8)]
            self.assertEqual(check_edges(edges, 1, 1 + period * 8, period)['edges'], 8)
            for bad in (edges[:-1], edges[1:], [v + 1 for v in edges], [v * 2 for v in edges]):
                with self.assertRaises(AssertionError):
                    check_edges(bad, 1, 1 + period * 8, period)
            with self.assertRaises(AssertionError):
                check_edges(edges, 1, 1 + period * 9, period)


if __name__ == '__main__':
    unittest.main()
