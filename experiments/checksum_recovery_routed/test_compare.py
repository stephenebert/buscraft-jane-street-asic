# SPDX-License-Identifier: Apache-2.0
"""Acceptance controls for paired routed observations; no simulator required."""
import copy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from experiments.checksum_recovery import audit, run, schedule
from experiments.checksum_recovery_routed import compare


def row(time, **changes):
    value = dict(time_ps=time, pins=0x02, oe=0x22, ext=0xff, status=0x20, host=0)
    value.update(changes)
    value['inputs'] = (value['pins'] & value['oe']) | (value['ext'] & ~value['oe'] & 255)
    return value


def trace(rows):
    return SimpleNamespace(rows=rows, times=[item['time_ps'] for item in rows])


class PublicSignals(unittest.TestCase):
    def setUp(self):
        self.rows = [row(0), row(100, pins=0x22), row(200, pins=0x20), row(300)]

    def test_only_redundant_events_and_disabled_latch_bits_are_ignored(self):
        right = copy.deepcopy(self.rows)
        right.insert(1, row(50, pins=0x03))
        right.insert(2, row(50, pins=0x07))
        right.insert(3, row(60, pins=0x17))
        result = compare.compare_signals(trace(self.rows), trace(right), 300)
        self.assertTrue(result['exact_driven_public_state_and_timestamps'])
        self.assertEqual(result['events'], 4)
        self.assertEqual(result['gates_raw_rows'], 7)

    def test_wrong_response_uart_enable_status_and_host_are_not_masked(self):
        changes = [('pins', 0x02), ('pins', 0x20), ('oe', 0x02),
                   ('status', 0x80), ('host', 1), ('ext', 0xfe)]
        for field, value in changes:
            with self.subTest(field=field, value=value):
                right = copy.deepcopy(self.rows)
                right[1] = row(100, pins=0x22, **{field: value}) if field != 'pins' else row(100, pins=value)
                with self.assertRaisesRegex(ValueError, 'public signal difference'):
                    compare.compare_signals(trace(self.rows), trace(right), 300)

    def test_short_drive_pulse_and_one_ps_edge_shift_reject(self):
        pulse = copy.deepcopy(self.rows)
        pulse[1:1] = [row(50, pins=0x22), row(51)]
        shifted = copy.deepcopy(self.rows); shifted[1]['time_ps'] += 1
        for rows in (pulse, shifted):
            with self.assertRaisesRegex(ValueError, 'public signal difference'):
                compare.compare_signals(trace(self.rows), trace(rows), 300)

    def test_capture_bounds_unknowns_and_conflicting_settled_rows_reject(self):
        unknown = copy.deepcopy(self.rows); unknown[1]['host'] = 256
        conflict = copy.deepcopy(self.rows); conflict.insert(2, row(100))
        resolved = copy.deepcopy(self.rows); resolved[1]['inputs'] ^= 1
        for rows in (self.rows[:-1], self.rows[1:], unknown, conflict, resolved):
            with self.assertRaises(ValueError):
                compare.normalized_trace(trace(rows), 300)


class RequiredEvidence(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.left, self.right = self.root/'rtl', self.root/'gates'
        self.left.mkdir(); self.right.mkdir()

    def test_independent_full_and_quick_inventory_matches_frozen_plan(self):
        for quick, count in ((False, 14), (True, 7)):
            expected = compare.expected_configurations(quick)
            if quick:
                self.assertEqual(expected, run.configurations(True))
            else:
                self.assertEqual(sum(item['suite'] == 'full' for item in expected), 3)
                self.assertEqual(sum(item['suite'] == 'quick' for item in expected), 3)
                self.assertEqual(sum(item['length'] == 9 for item in expected), 3)
                self.assertEqual(sum(item['length'] == 255 for item in expected), 1)
                self.assertEqual(sum(item['expected_success'] for item in expected), 10)
                self.assertEqual({item['clock_hz'] for item in expected}, {40_000_000})
            self.assertEqual(compare.inventory(expected, expected, quick)['configurations'], count)
            for changed in ([], expected[:-1], expected+[expected[-1]], list(reversed(expected))):
                with self.assertRaises(ValueError):
                    compare.inventory(expected, changed, quick)
            changed = copy.deepcopy(expected); changed[-1]['expected_success'] = True
            with self.assertRaises(ValueError):
                compare.inventory(changed, changed, quick)

    def test_missing_abort_fault_or_disabled_reply_case_rejects(self):
        config = compare.expected_configurations()[0]
        original = schedule.schedule(0, 4, 'sum8', 819200, 'full').write(self.left, 'full')
        self.assertEqual(compare.check_schedule(original, config), 243)
        for kind in ('abort', 'watchdog', 'restart'):
            changed = copy.deepcopy(original)
            index = next(i for i, item in enumerate(changed['cases']) if item['kind'] == kind)
            del changed['cases'][index]
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, 'case inventory'):
                compare.check_schedule(changed, config)
        changed = copy.deepcopy(original); changed['cases'][1]['check_reply'] = False
        with self.assertRaisesRegex(ValueError, 'case inventory'):
            compare.check_schedule(changed, config)

    def test_missing_capture_changed_image_and_stimulus_reject(self):
        for name in (*compare.PROGRAM_INPUTS, *compare.CAPTURE_INPUTS):
            (self.left/name).write_bytes(b'identical\n')
            (self.right/name).write_bytes(b'identical\n')
        all_names = (*compare.PROGRAM_INPUTS, *compare.CAPTURE_INPUTS)
        self.assertEqual(len(compare.matching_files(self.left, self.right, all_names)), len(all_names))
        for name in ('target.hex', 'uart.hex', 'stimulus.dat', 'schedule.json'):
            (self.right/name).write_bytes(b'changed\n')
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'paired input differs'):
                compare.matching_files(self.left, self.right, all_names)
            (self.right/name).write_bytes(b'identical\n')
        (self.right/'observed.json').unlink()
        with self.assertRaisesRegex(ValueError, 'missing paired input'):
            compare.matching_files(self.left, self.right, all_names)

    def test_actual_clock_cadence_and_complete_tail_required(self):
        rows = [str(12500+i*25000) for i in range(120)]
        text = 'time_ps\n'+'\n'.join(rows)+'\n'
        for folder in (self.left, self.right): (folder/'clock.csv').write_text(text)
        self.assertEqual(compare.check_clock_pair(self.left, self.right, 40_000_000, 3_000_000)['edges'], 120)
        for folder in (self.left, self.right):
            (folder/'clock.csv').write_text('time_ps\n'+'\n'.join(rows[:-1])+'\n')
        with self.assertRaisesRegex(ValueError, 'complete interval'):
            compare.check_clock_pair(self.left, self.right, 40_000_000, 3_000_000)
        for folder in (self.left, self.right): (folder/'clock.csv').write_text(text)
        with self.assertRaisesRegex(ValueError, 'cadence'):
            compare.check_clock_pair(self.left, self.right, 20_000_000, 3_000_000)

    def test_equal_incorrect_behavior_is_not_a_positive_pass(self):
        valid = compare.expected_configurations()[0]
        wrong = dict(passed=False, failure_counts={'reply_bit': 1, 'reply_byte': 1})
        with self.assertRaisesRegex(ValueError, 'correct firmware failed'):
            compare.expectation(wrong, valid)
        negative = compare.expected_configurations()[-1]
        self.assertEqual(compare.expectation(wrong, negative), 'intended behavioral rejection')
        for broken in (dict(passed=True, failure_counts={}),
                       dict(passed=False, failure_counts={'case_inventory': 1}),
                       dict(passed=False, failure_counts={'reply_bit': 1, 'input_error': 1})):
            with self.assertRaisesRegex(ValueError, 'intended behavior'):
                compare.expectation(broken, negative)

    def test_compiler_binding_rejects_rtl_fallback_extra_sources_flags_and_wrong_clock(self):
        sources = [self.root/name for name in ('netlist.v', 'stdcell.v', 'udp.v', 'fixture.v')]
        for path in sources: path.write_text('module placeholder; endmodule\n')
        folder = self.root/'compiled'; folder.mkdir()
        (folder/'compile.log').write_text('compiled\n')
        (folder/'test.vvp').write_text('compiled simulator\n')
        command = ['/absolute/iverilog', '-g2012', '-DFUNCTIONAL', '-s', 'checksum_recovery_tb',
                   '-Pchecksum_recovery_tb.CLOCK_PERIOD_PS=25000', '-o', str(folder/'test.vvp'), *map(str, sources)]
        def receipt(args):
            (folder/'compile.json').write_text(json.dumps(dict(command=args, returncode=0,
                                                            log_sha256=audit.sha(folder/'compile.log'))))
        receipt(command)
        self.assertEqual(compare.compile_record(folder, 'gates', 40_000_000, sources)['vvp_sha256'],
                         audit.sha(folder/'test.vvp'))
        fallback = list(command); fallback[-4] = str(self.root/'rtl_core.v')
        wrong_clock = list(command); wrong_clock[5] = '-Pchecksum_recovery_tb.CLOCK_PERIOD_PS=50000'
        for args in (fallback, wrong_clock, command+[str(sources[0])],
                     command[:2]+command[3:], command[:2]+['-DANOTHER_MODE']+command[2:]):
            with self.subTest(command=args):
                receipt(args)
                with self.assertRaisesRegex(ValueError, 'exact source inventory'):
                    compare.compile_record(folder, 'gates', 40_000_000, sources)

    def test_compiler_and_simulator_must_be_recorded_executables(self):
        compiler, simulator = self.root/'iverilog', self.root/'vvp'
        compiler.write_text('compiler'); simulator.write_text('simulator')
        recorded = {str(path): audit.sha(path) for path in (compiler, simulator)}
        for tool in (compiler, simulator):
            self.assertEqual(compare.tool_identity([str(tool), 'argument'], recorded)['sha256'], recorded[str(tool)])
        for command in ([str(self.root/'unbound-compiler')], [str(self.root/'unbound-simulator')], ['vvp'], []):
            with self.subTest(command=command), self.assertRaisesRegex(ValueError, 'absent'):
                compare.tool_identity(command, recorded)
        simulator.write_text('different simulator')
        with self.assertRaisesRegex(ValueError, 'hash differs'):
            compare.tool_identity([str(simulator)], recorded)


class HardwareBinding(unittest.TestCase):
    def sources(self, adopted=True):
        sources = dict(run.FROZEN)
        sources.update({run.RETAINED_CORE: run.FROZEN['src/flex_core.v'], run.CANDIDATE_CORE: run.CORE})
        if adopted:
            sources['src/flex_core.v'] = run.CORE
        return sources

    def test_independent_acceptance_matches_separate_hardware_declaration(self):
        for adopted in (False, True):
            sources = self.sources(adopted)
            binding = run.hardware_binding(sources)
            observed = compare.hardware_binding(sources, dict(hardware_binding=binding))
            self.assertFalse(observed.pop('historical_declaration'))
            self.assertEqual(observed, binding)

    def test_old_receipts_only_accept_actual_frozen_production(self):
        sources = self.sources(False); del sources[run.RETAINED_CORE]
        self.assertTrue(compare.hardware_binding(sources, {})['historical_declaration'])
        sources['src/flex_core.v'] = run.CORE
        with self.assertRaisesRegex(ValueError, 'declaration missing'):
            compare.hardware_binding(sources, {})
        with self.assertRaisesRegex(ValueError, 'declaration missing'):
            compare.hardware_binding(self.sources(False), {})

    def test_coherent_unqualified_sources_and_false_frozen_labels_reject(self):
        valid = self.sources(); binding = run.hardware_binding(valid)
        for name in valid:
            changed = dict(valid); changed[name] = '0' * 64
            declared = copy.deepcopy(binding)
            if name in declared['production_rtl_hashes']:
                declared['production_rtl_hashes'][name] = '0' * 64
            with self.subTest(name=name), self.assertRaises(ValueError):
                compare.hardware_binding(changed, dict(hardware_binding=declared))
        for field in ('frozen_rtl_hashes', 'production_rtl_hashes'):
            declared = copy.deepcopy(binding)
            declared[field] = dict(binding['production_rtl_hashes'] if field == 'frozen_rtl_hashes'
                                   else binding['frozen_rtl_hashes'])
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'identities differ'):
                compare.hardware_binding(valid, dict(hardware_binding=declared))


if __name__ == '__main__':
    unittest.main()
