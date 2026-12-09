# SPDX-License-Identifier: Apache-2.0
"""Independent decoder controls against the retained public-pin observations."""
import csv
import io
import json
from pathlib import Path
import tarfile
import unittest

from experiments.hardware_speed.run import decode

ROOT = Path(__file__).resolve().parents[1]


class SpeedDecoderControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = []
        with tarfile.open(ROOT/'results/hardware_speed_20261028_evidence.tar.gz', 'r:gz') as packet:
            report = json.load(packet.extractfile('functional/report.json'))
            for case in report['scenarios']:
                name = 'functional/%s-e%d/pins.csv' % (case['name'],case['engine'])
                text = io.TextIOWrapper(packet.extractfile(name), encoding='utf-8')
                rows = [{k:int(v,10 if k=='time_ps' else 16) for k,v in row.items()}
                        for row in csv.DictReader(text)]
                cls.cases.append((case,rows))

    def run_decode(self, case, rows, **changed):
        values = dict(engine=case['engine'],clock_ps=case['clock_period_ps'],half=case['spi_half_clocks'],
                      uart_period=case['uart_bit_clocks'],units=case['watchdog_units'])
        values.update(changed)
        return decode(rows,**values)

    def test_retained_pin_observations(self):
        for case,rows in self.cases:
            with self.subTest(case=case['name'],engine=case['engine']):
                self.assertEqual(self.run_decode(case,rows),case['observed'])

    def test_rejects_clock_metadata_that_does_not_match_samples(self):
        for case,rows in self.cases:
            with self.subTest(case=case['name'],engine=case['engine']):
                with self.assertRaisesRegex(ValueError,'trace sampling'):
                    self.run_decode(case,rows,clock_ps=case['clock_period_ps']*2)

    def test_rejects_corrupted_uart_data(self):
        for case,rows in self.cases:
            with self.subTest(case=case['name'],engine=case['engine']):
                corrupt = [dict(row) for row in rows]
                first = next(i for i,row in enumerate(rows)
                             if row['time_ps']==case['observed']['uart_first_start_ps'])
                middle = first+case['uart_bit_clocks']+case['uart_bit_clocks']//2
                corrupt[middle]['inputs'] ^= 1<<((1-case['engine'])*4)
                with self.assertRaisesRegex(ValueError,'UART payload'):
                    self.run_decode(case,corrupt)

    def test_rejects_incorrect_watchdog_interpretation(self):
        for case,rows in self.cases:
            with self.subTest(case=case['name'],engine=case['engine']):
                with self.assertRaisesRegex(ValueError,'watchdog physical duration'):
                    self.run_decode(case,rows,units=case['watchdog_units']+1)


if __name__ == '__main__':
    unittest.main()
