# SPDX-License-Identifier: Apache-2.0
import copy
import unittest
from experiments.application_gpio_paths.plan import make_plan
from experiments.application_gpio_paths.guest_sources import guest
from experiments.application_gpio_paths.audit import check_metadata


class ApplicationGPIOPaths(unittest.TestCase):
    def test_declared_paths_preserve_physical_stimulus(self):
        plan = make_plan()
        self.assertEqual(plan['declared_boot_count'], 24)
        self.assertEqual(len(plan['cases']), 12)
        self.assertEqual(len({c['id'] for c in plan['cases']}), 12)
        self.assertEqual(sum(c['abi'] == 'v2' for c in plan['cases']), 10)
        for case in plan['cases']:
            self.assertEqual(case['expected']['capture_fix'], case['expected']['edge_snapshot'])
            self.assertEqual(case['expected']['edge_snapshot']['notifications'], len(case['expected_event_ids']))
            self.assertEqual(case['expected_live_value'], int(case['output_mode'] == 'persistent') ^ int(case['active_low']))
            self.assertTrue(set(case['expected_event_ids']) <= set(case['allowed_event_ids']))

    def test_v2_polarity_and_edge_flags_reach_real_ioctl_source(self):
        for case in make_plan()['cases']:
            if case['abi'] != 'v2':
                continue
            with self.subTest(case=case['id']):
                source = guest(case)
                self.assertIn('GPIO_V2_GET_LINE_IOCTL', source)
                self.assertIn('GPIO_V2_LINE_GET_VALUES_IOCTL', source)
                self.assertEqual('GPIO_V2_LINE_FLAG_ACTIVE_LOW' in source, case['active_low'])
                self.assertEqual('GPIO_V2_LINE_FLAG_EDGE_RISING' in source, case['edge_request'] in ('rising', 'both'))
                self.assertEqual('GPIO_V2_LINE_FLAG_EDGE_FALLING' in source, case['edge_request'] in ('falling', 'both'))
                self.assertIn('data.offset, data.seqno, data.line_seqno', source)
                self.assertNotIn('expected_event_ids', source)

    def test_v1_stays_on_original_event_abi(self):
        for case in make_plan()['cases']:
            if case['abi'] == 'v1':
                source = guest(case)
                self.assertIn('GPIO_GET_LINEEVENT_IOCTL', source)
                self.assertIn('GPIOHANDLE_REQUEST_ACTIVE_LOW', source)
                self.assertNotIn('AP_V2', source)

    def test_actual_v2_metadata_control(self):
        console = ('LI_EVENT id=2 timestamp=100\n'
                   'AP_V2 offset=0 seqno=1 line_seqno=1 timestamp=100\n'
                   'LI_EVENT id=1 timestamp=101\n'
                   'AP_V2 offset=0 seqno=2 line_seqno=2 timestamp=101\n')
        rows = check_metadata(console, {'abi': 'v2'}, [2, 1])
        self.assertEqual([r['seqno'] for r in rows], [1, 2])
        for bad in [console.replace('offset=0', 'offset=1', 1),
                    console.replace('seqno=2', 'seqno=3', 1),
                    console.replace('line_seqno=2', 'line_seqno=1'),
                    console.replace('timestamp=101', 'timestamp=99'),
                    console.replace('line_seqno=2 timestamp=101', 'line_seqno=2 timestamp=100'),
                    console.replace('AP_V2 offset=0 seqno=1 line_seqno=1 timestamp=100\n', ''),
                    console + 'AP_V2 offset=0 seqno=3 line_seqno=3 timestamp=102\n']:
            with self.subTest(bad=bad):
                with self.assertRaises((ValueError, AssertionError)):
                    check_metadata(bad, {'abi': 'v2'}, [2, 1])

    def test_no_event_and_v1_have_no_v2_metadata(self):
        self.assertEqual(check_metadata('', {'abi': 'v2'}, []), [])
        self.assertEqual(check_metadata('LI_EVENT id=1 timestamp=100\n', {'abi': 'v1'}, [1]), [])
        with self.assertRaises((ValueError, AssertionError)):
            check_metadata('AP_V2 offset=0 seqno=1 line_seqno=1 timestamp=1\n', {'abi': 'v1'}, [])


if __name__ == '__main__':
    unittest.main()
