# SPDX-License-Identifier: Apache-2.0
"""Migration errors that must fail before a 40 MHz application is accepted."""
import copy
import json
from pathlib import Path
import sys
import subprocess
import tempfile
import unittest

from experiments.clock40_recovery.run import clock_check, derive, observe, ROOT, CASE_IDS
from experiments.stalled_host.flex_program import firmware
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'test'))
from historical_recovery_fixture import derive_historical_recovery


class RecoveryClockTests(unittest.TestCase):
    def test_default_firmware_is_identical(self):
        old = subprocess.check_output(['git', 'show',
            '4a45ed69b119689fdfce7cdb6bb798bab2f1c9bb:experiments/stalled_host/flex_program.py'],
            cwd=ROOT, text=True)
        scope = {}
        exec(compile(old, '<retained firmware>', 'exec'), scope)
        self.assertEqual(firmware(), scope['firmware']())

    def test_deadline_and_uart_durations_are_preserved(self):
        for hz in (20_000_000, 40_000_000):
            value = firmware(hz)
            uart, target = value['engines']
            limits = [w & 4095 for w in target['words'] if w >> 12 == 14]
            self.assertEqual(len(limits), 1)
            self.assertEqual(limits[0]*256*1_000_000_000_000//hz, 16_000_000_000)
            for pc, overhead in ((4, 2), (6, 3), (9, 5)):
                self.assertEqual(((uart['words'][pc]&4095)+overhead)*1_000_000_000_000//hz, 6_400_000)
            self.assertEqual([len(x['words']) for x in value['engines']], [11, 50])

    def test_bad_clocks_rejected(self):
        for hz in (True, 40_000_000.0, '40000000', 0, 80_000_000):
            with self.subTest(hz=hz), self.assertRaises(ValueError):
                firmware(hz)

    def observed(self):
        return dict(clock_observation=dict(clock_edges=2001, clock_first_ps=12500,
                    clock_last_ps=50_012_500, clock_min_ps=25000, clock_max_ps=25000),
                    startup_rows=[dict(t_ps=1)], zero_absolute_ps=20_000,
                    end_ps=50_000_000, program=firmware(40_000_000))

    def test_complete_actual_cadence_accepted(self):
        clock_check(self.observed(), 40_000_000)

    def test_wrong_clock_short_capture_and_wrong_deadline_rejected(self):
        for mutation in ('period', 'count', 'short', 'limit', 'declared'):
            obs = self.observed()
            c = obs['clock_observation']
            if mutation == 'period': c['clock_min_ps'] = c['clock_max_ps'] = 50000
            elif mutation == 'count': c['clock_edges'] -= 1
            elif mutation == 'short':
                c['clock_edges'] = 101
                c['clock_last_ps'] = c['clock_first_ps']+100*25000
            elif mutation == 'limit':
                target = obs['program']['engines'][1]['words']
                target[target.index(0xE000|2500)] = 0xE000|1250
            else: obs['program']['clock_hz'] = 20_000_000
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                clock_check(obs, 40_000_000)

    def test_derived_sources_are_separate_and_plan_keeps_all_cases(self):
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary)/'source'
            result = derive_historical_recovery(destination, 40_000_000)
            plan = json.loads((destination/'experiments/application_recovery_paths/plan.json').read_text())
            self.assertEqual(len(plan['cases']), 5)
            self.assertEqual(plan['deadline_ps'], 16_000_000_000)
            self.assertEqual(result['period_ps'], 25000)
            self.assertIn('always #12500 clk=~clk;', (destination/'experiments/application_recovery_paths/tb.v').read_text())
            with self.assertRaises(ValueError): derive_historical_recovery(destination, 40_000_000)

    def test_missing_duplicate_or_reordered_case_inventory_is_rejected(self):
        for ids in ([], list(CASE_IDS[:-1]), list(CASE_IDS[:-1])+[CASE_IDS[0]], list(reversed(CASE_IDS))):
            with self.subTest(ids=ids), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                report = dict(status='passed', positive_boots=4, negative_control_boots=1,
                              boot_archives_checked=5, cases=[dict(id=value) for value in ids])
                (root/'audit.json').write_text(json.dumps(report))
                with self.assertRaisesRegex(ValueError, 'case inventory'):
                    observe(root, 40_000_000)


if __name__ == '__main__':
    unittest.main()
