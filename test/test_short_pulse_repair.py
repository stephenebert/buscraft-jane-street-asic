# SPDX-License-Identifier: Apache-2.0
"""Declaration and source-binding controls; actual compiled cases run separately."""
import unittest

from experiments.short_pulse_repair.patch import apply, NEW
from experiments.short_pulse_repair.plan import make_plan
from experiments.short_pulse_repair.audit import observer


class ShortPulseRepairTests(unittest.TestCase):
    def test_unpinned_source_rejected(self):
        with self.assertRaisesRegex(ValueError,'wrong pinned'): apply(NEW.encode())

    def test_application_requirement_not_relaxed(self):
        plan=make_plan()
        self.assertEqual(plan['declared_boot_count'],18)
        for name,width in [('required-1500us',1500),('required-1800us',1800)]:
            case=next(c for c in plan['cases'] if c['id']==name)
            self.assertEqual(case['pulse_width_clocks'],width*20)
            self.assertEqual(case['expected']['complete_fix']['notifications'],1)
            self.assertEqual(case['expected']['capture_fix'],case['expected']['complete_fix'])

    def test_observer_source_binding(self):
        function,digest=observer()
        self.assertTrue(callable(function)); self.assertEqual(len(digest),64)

    def test_both_edge_limit_is_explicit(self):
        plan=make_plan()
        self.assertIn('not two-edge recovery',plan['both_edge_contract'])
        self.assertEqual(next(c for c in plan['cases'] if c['id']=='both-1500us')['expected']['capture_fix']['notifications'],1)


if __name__=='__main__': unittest.main()
