# SPDX-License-Identifier: Apache-2.0
import copy
from pathlib import Path
import tempfile
import unittest

from experiments.clock40_protocol_paths import firmware, observe, run
from experiments.jtag_flex.program import program as old_jtag
from experiments.spi_recovery.program import spi_recovery_program


class FirmwareTests(unittest.TestCase):
    def test_default_programs_are_identical(self):
        self.assertEqual(firmware.spi(20_000_000),spi_recovery_program())
        self.assertEqual(firmware.jtag(20_000_000).words,old_jtag().words)
        self.assertEqual(firmware.jtag(20_000_000).labels,old_jtag().labels)

    def test_spi_watchdog_scales_once_and_preserves_seconds(self):
        a,b=firmware.spi(20_000_000),firmware.spi(40_000_000)
        differences=[(x,y) for x,y in zip(a,b) if x!=y]
        self.assertEqual(differences,[(0xe100,0xe200)])
        self.assertEqual(256*256*50,512*256*25)

    def test_jtag_waits_preserve_cycle_overheads(self):
        for hz,overhead in ((20_000_000,1),(40_000_000,2)):
            p=firmware.jtag(hz)
            self.assertEqual(len(p.words),34)
            for label,cycles in (('tms',13),('data',14)):
                begin=p.labels[label]
                end=next(i for i in range(begin,len(p.words)) if p.words[i]>>12==7)
                actual=sum((w&4095)+1 if w>>12==2 else 1 for w in p.words[begin:end+1])
                self.assertEqual(actual,cycles*overhead)

    def test_profiles_reject_wrong_types_or_unknown_clocks(self):
        for bad in (True,40_000_000.0,'40000000',30_000_000,None):
            for builder in (firmware.spi,firmware.jtag):
                with self.subTest(bad=bad,builder=builder):
                    with self.assertRaises(ValueError):builder(bad)

    def test_fixture_derivation_is_guarded_and_logs_actual_clock(self):
        spi=run.spi_fixture(40_000_000)
        self.assertIn('always #12.5 clk=~clk;',spi)
        self.assertIn('always @(posedge clk)',spi)
        tap,jtag=run.jtag_fixture(40_000_000)
        self.assertIn('ticks(6000);end',jtag)
        self.assertIn('INITIAL_STATE',tap)
        with self.assertRaises(ValueError):run.replace('same same','same','new')

    def test_declared_matrix_covers_both_engines_and_all_tap_states(self):
        plan=run.make_plan()
        self.assertFalse(plan['engineering_only'])
        self.assertEqual(plan['engines'],[0,1])
        self.assertEqual(plan['jtag']['initial_states']['40000000'],list(range(16)))
        self.assertEqual(plan['spi']['phases_ns']['40000000'],[1,13])
        self.assertEqual(plan['spi']['cases_per_busy_run'],384)


class ClockTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'clock.csv'

    def write(self, values):
        self.path.write_text('time_ps\n'+''.join(str(v)+'\n' for v in values))

    def test_clock_covers_complete_interval(self):
        self.write(range(12500,2_500_000,25000))
        self.assertEqual(observe.clock_coverage(self.path,25000,0,2_500_000)['rises'],100)

    def test_wrong_cadence_and_missing_prefix_or_tail_rejected(self):
        valid=list(range(12500,2_550_000,25000))
        bads=[valid[1:],valid[:-1],valid[:50]+valid[51:],list(range(25000,5_100_000,50000))]
        for values in bads:
            self.write(values)
            with self.assertRaises(ValueError):observe.clock_coverage(self.path,25000,0,2_550_000)

    def test_noninteger_time_rejected(self):
        self.write(['12500.0']*100)
        with self.assertRaises(ValueError):observe.clock_coverage(self.path,25000,0,2_500_000)

    def test_peer_comparison_rejects_tail_truncation_and_transition(self):
        a=Path(self.tmp.name)/'a.csv';b=Path(self.tmp.name)/'b.csv'
        lines=['time_ns,pins,oe\n']+[f'{i*25},{i%2:02x},01\n' for i in range(100)]
        a.write_text(''.join(lines));b.write_text(''.join(lines))
        self.assertTrue(observe.compare_peer(a,b,0)['exact_output_and_enable_timing'])
        b.write_text(''.join(lines[:-1]))
        with self.assertRaises(ValueError):observe.compare_peer(a,b,0)
        lines[25]='600,01,01\n';b.write_text(''.join(lines))
        with self.assertRaises(ValueError):observe.compare_peer(a,b,0)


if __name__=='__main__':unittest.main()
