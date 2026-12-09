# SPDX-License-Identifier: Apache-2.0
import unittest
from experiments.both_edge_repair.plan import make_plan
from experiments.both_edge_repair.guest_sources import guest
from experiments.both_edge_repair.patches import patch


class BothEdgeRepair(unittest.TestCase):
    def test_fixed_inputs_and_new_observed_edge_requirement(self):
        plan=make_plan();self.assertEqual(plan['declared_boot_count'],24)
        for width in (1500,1800):
            spec=next(c for c in plan['cases'] if c['id']==f'both-{width}us')
            self.assertEqual(spec['pulse_width_clocks'],width*20)
            self.assertEqual(spec['expected_event_ids'],[1,2])
            self.assertEqual(spec['expected']['capture_fix'],spec['expected']['edge_snapshot'])
            self.assertEqual(spec['expected']['edge_snapshot']['notifications'],2)

    def test_v1_v2_and_active_low_are_explicit(self):
        plan=make_plan()
        self.assertEqual(sum(c['abi']=='v2' for c in plan['cases']),2)
        low=next(c for c in plan['cases'] if c['active_low'])
        self.assertEqual(low['expected_event_ids'],[2,1])
        self.assertIn('GPIOHANDLE_REQUEST_ACTIVE_LOW',guest(low))
        v2=guest(next(c for c in plan['cases'] if c['abi']=='v2'))
        self.assertIn('GPIO_V2_GET_LINE_IOCTL',v2)
        self.assertIn('GPIO_V2_LINE_GET_VALUES_IOCTL',v2)

    def test_wrong_pinned_source_rejected(self):
        with self.assertRaisesRegex(ValueError,'wrong pinned'):
            patch('drivers/gpio/gpiolib-cdev.c',b'wrong kernel')


if __name__=='__main__':unittest.main()
