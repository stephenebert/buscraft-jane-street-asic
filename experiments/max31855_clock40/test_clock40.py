# SPDX-License-Identifier: Apache-2.0
"""Migration boundaries and rejection of misleading clock evidence."""
import csv
import json
import shutil
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from experiments.max31855_clock40 import plan, bridge, audit, run
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'test'))
from historical_rtl_fixture import byteops40_source


class ClockMigrationTests(unittest.TestCase):
    def test_profiles_preserve_external_timing_and_watchdog(self):
        before, after=plan.make()['clocks']
        self.assertEqual((before['core_period_ns'],after['core_period_ns']),(50,25))
        for p in (before,after):
            self.assertEqual(p['spi_half_period_clocks']*p['core_period_ns'],3200)
            self.assertEqual(p['peer_uart_period_clocks']*p['core_period_ns'],6400)
            self.assertEqual(p['sensor_watchdog_units']*256*p['core_period_ns'],819200)
        self.assertEqual(before['core'],'src/flex_core.v')
        self.assertEqual(after['core'],plan.CORE)

    def test_snapshot_keeps_frozen_comparator_after_core_adoption(self):
        paths = set(run.linux.RTL_HASHES) | {plan.CORE}
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)/'historical-inputs'
            for name in paths | {'experiments/flexibility/rtl/flex_core.v'}:
                original = (byteops40_source(name) if name in
                            ('src/flex_core.v', 'src/flex_loader.v', 'src/flex_top.v')
                            else run.ROOT/name)
                target = source/name; target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(original, target)
            out = Path(tmp)/'snapshot'; out.mkdir()
            with patch.object(run, 'ROOT', source):
                current = run.snapshot_sources(out, paths)
            frozen = run.linux.RTL_HASHES['src/flex_core.v']
            self.assertEqual(run.sha(out/'source/src/flex_core.v'), frozen)
            self.assertEqual(run.sha(out/'source'/plan.CORE), plan.CORE_SHA)
            self.assertEqual(current['src/flex_core.v'], plan.CORE_SHA)
            self.assertEqual(json.loads((out/'source-manifest.json').read_text())['src/flex_core.v'], frozen)

    def test_snapshot_rejects_unknown_core(self):
        paths = set(run.linux.RTL_HASHES) | {plan.CORE}
        real = run.sha
        def changed(path):
            return '0'*64 if path == run.ROOT/'src/flex_core.v' else real(path)
        with tempfile.TemporaryDirectory() as tmp, patch.object(run, 'sha', side_effect=changed):
            with self.assertRaisesRegex(ValueError, 'unqualified production RTL'):
                run.snapshot_sources(Path(tmp), paths)
            self.assertFalse((Path(tmp)/'source').exists())

    def test_invalid_profile_rejected_before_output_creation(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'not-created'
            for bad in ('40',40,True,None,'flex-v3'):
                with self.assertRaises(ValueError):
                    bridge.make_bridge(out,plan.ROOT,'not-run','not-run',0,clock_profile=bad)
                self.assertFalse(out.exists())

    def test_original_application_predictions_unchanged(self):
        p=plan.make()
        self.assertEqual(len(p['cases']),7)
        self.assertEqual([c['name'] for c in p['cases']],
            ['stream_recovery','generic_control','retry_eagain','retry_eintr','fatal_zero','fatal_partial','fatal_eio'])
        self.assertFalse(p['cases'][1]['complete'])
        self.assertIn('RESERVED_BITS',p['sequence_rows'][4])

    def test_derived_fixture_measures_all_rising_edges(self):
        source=(plan.ROOT/'experiments/application_sensor_paths/bridge_tb.v').read_text()
        result=bridge.testbench(source,plan.clock('experimental-40mhz-v1'))
        self.assertIn('always #12.5 clk=~clk;',result)
        self.assertIn('always @(posedge clk) if(trace_on)',result)
        self.assertIn('($realtime-trace_zero)*1000.0',result)
        self.assertIn('$fclose(clock_fd)',result)
        with self.assertRaises(ValueError):bridge.testbench(source.replace('always #25','always #26'),plan.clock('supported-20mhz-v1'))


if __name__=='__main__':
    unittest.main()
