# SPDX-License-Identifier: Apache-2.0
"""Negative controls for the physical audit's constraint and coverage checks."""
import unittest

from experiments.hardware_physical.audit import (
    CORNERS, INPUTS, OUTPUTS, SETUP_MARKER, TOP, annotation_coverage,
    check_sdc, check_setup_margin, checker, fresh_metrics, optimization_profile,
)


def fixture_sdc():
    lines = [f'current_design {TOP}',
             'create_clock -name clk -period 25.0000 [get_ports {clk}]',
             'set_clock_transition 0.1500 [get_clocks {clk}]',
             'set_clock_uncertainty 0.2500 clk',
             'set_propagated_clock [get_clocks {clk}]',
             'set_timing_derate -early 0.9500', 'set_timing_derate -late 1.0500',
             'set_max_fanout 10.0000 [current_design]']
    for direction, ports in [('input', INPUTS), ('output', OUTPUTS)]:
        for port in ports:
            lines.append(f'set_{direction}_delay 10.0000 -clock [get_clocks {{clk}}] '
                         f'-add_delay [get_ports {{{port}}}]')
    lines += [f'set_load -pin_load 0.0060 [get_ports {{{port}}}]' for port in OUTPUTS]
    lines += ['set_driving_cell -lib_cell sg13cmos5l_buf_4 -pin {X} '
              '-input_transition_rise 0.0000 -input_transition_fall 0.0000 '
              f'[get_ports {{{port}}}]' for port in ['clk'] + INPUTS]
    return '\n'.join(lines) + '\n'


def fixture_checks(leaves=('clkload0/X',), partial=0, tail=''):
    return (f'Found {len(leaves)} unannotated drivers.\n' + '\n'.join(leaves) + '\n'
            f'Found {partial} partially unannotated drivers.\n' +
            SETUP_MARKER + '\n' + tail + '\n===\n')


class PhysicalAuditTests(unittest.TestCase):
    def test_legacy_and_explicit_default_keep_original_optimizer_settings(self):
        self.assertEqual(optimization_profile({}, None), ('default', {}))
        self.assertEqual(optimization_profile({'optimization_profile': 'default'},
                                              {'profile': 'default'}), ('default', {}))

    def test_setup_profile_allows_only_two_optimizer_settings(self):
        for profile, margin in [('setup-margin-1ns', 1.0), ('setup-margin-2ns', 2.0)]:
            name, changes = optimization_profile({'optimization_profile': profile}, {'profile': profile})
            self.assertEqual(name, profile)
            self.assertEqual(changes, {'PL_RESIZER_SETUP_SLACK_MARGIN': margin,
                                      'GRT_RESIZER_SETUP_SLACK_MARGIN': margin})

    def test_runner_auditor_and_precheck_use_identical_profiles(self):
        from experiments.hardware_physical import audit, precheck, run
        self.assertEqual(audit.OPTIMIZATION_SETTINGS, precheck.OPTIMIZATIONS)
        self.assertEqual(audit.OPTIMIZATION_SETTINGS, run.OPTIMIZATIONS)

    def test_missing_unknown_and_conflicting_optimization_declarations_rejected(self):
        for preparation, declaration in [({}, {'profile': 'setup-margin-1ns'}),
                ({'optimization_profile': 'setup-margin-1ns'}, None),
                ({'optimization_profile': 'setup-margin-1ns'}, {'profile': 'default'}),
                ({'optimization_profile': 'default'}, {'profile': 'default', 'clock_ns': 50}),
                ({'optimization_profile': 'relaxed'}, {'profile': 'relaxed'}),
                ({'optimization_profile': True}, {'profile': True})]:
            with self.subTest(preparation=preparation, declaration=declaration):
                with self.assertRaises(ValueError):
                    optimization_profile(preparation, declaration)

    def test_default_keeps_original_nonnegative_setup_requirement(self):
        measured = {'timing__setup__ws__corner:' + corner: 0.03918288027165826 for corner in CORNERS}
        self.assertEqual(check_setup_margin('default', measured)['required_minimum_ns'], 0.0)
        with self.assertRaisesRegex(ValueError, 'below 0.500 ns target'):
            check_setup_margin('setup-margin-1ns', measured)

    def test_setup_profile_checks_every_corner_and_includes_exact_boundary(self):
        measured = {'timing__setup__ws__corner:' + corner: 0.5 for corner in CORNERS}
        for profile in ('setup-margin-1ns', 'setup-margin-2ns'):
            self.assertEqual(check_setup_margin(profile, measured)['minimum_setup_ns'], 0.5)
            for corner in CORNERS:
                key = 'timing__setup__ws__corner:' + corner
                for value in (0.499999, 0.18186164200435673, -0.001, float('nan'), float('inf'), True, None):
                    altered = dict(measured, **{key: value})
                    with self.subTest(profile=profile, corner=corner, value=value):
                        with self.assertRaises(ValueError):
                            check_setup_margin(profile, altered)
                del altered[key]
                with self.assertRaises(ValueError):
                    check_setup_margin(profile, altered)

    def test_exact_sdc_accepts_40mhz_and_same_external_budget(self):
        result = check_sdc(fixture_sdc())
        self.assertEqual((result['clock_ns'], result['input_delay_ns'], result['load_pf']),
                         (25, 10, 0.006))
        self.assertEqual((len(result['timed_inputs']), len(result['timed_outputs'])), (18, 24))

    def test_relaxed_constraints_are_rejected(self):
        for old, new in [('25.0000', '50.0000'), ('10.0000 -clock', '5.0000 -clock'),
                         ('0.2500', '0.0000'), ('0.0060', '0.0030'),
                         ('0.9500', '1.0000'), ('1.0500', '1.0000'), ('0.1500', '0.0500')]:
            with self.subTest(old=old):
                with self.assertRaises(ValueError):
                    check_sdc(fixture_sdc().replace(old, new))

    def test_new_exception_missing_port_and_duplicate_rejected(self):
        original = fixture_sdc()
        for text in [original + 'set_false_path -from [get_ports rst_n]\n',
                     '\n'.join(line for line in original.splitlines() if 'get_ports {ena}' not in line),
                     original + 'set_clock_uncertainty 0.2500 clk\n']:
            with self.assertRaises(ValueError):
                check_sdc(text)

    def test_disconnected_clock_load_is_explicitly_checked(self):
        for netlist in ['sg13cmos5l_buf_8 clkload0 (.A(clock));',
                        'sg13cmos5l_buf_8 clkload0 (.A(clock), .X());']:
            self.assertEqual(annotation_coverage(fixture_checks(), netlist)
                             ['unannotated_outputs_confirmed_disconnected'], 1)

    def test_connected_clock_load_is_not_hidden_by_filter(self):
        with self.assertRaisesRegex(ValueError, 'output is connected'):
            annotation_coverage(fixture_checks(), 'sg13cmos5l_buf_8 clkload0 (.A(clock), .X(real_net));')

    def test_unknown_driver_partial_and_count_errors_rejected(self):
        netlist = 'sg13cmos5l_buf_8 clkload0 (.A(clock));'
        for checks in [fixture_checks(('real_logic/X',)), fixture_checks(partial=1),
                       fixture_checks().replace('Found 1 unannotated', 'Found 2 unannotated'),
                       fixture_checks(('clkload0/X', 'clkload0/X'))]:
            with self.assertRaises(ValueError):
                annotation_coverage(checks, netlist)

    def test_wrong_output_and_duplicate_instance_rejected(self):
        for netlist in ['sg13cmos5l_inv_1 clkload0 (.A(clock));',
                        'sg13cmos5l_buf_8 clkload0 (.A(clock));\n' * 2,
                        'sg13cmos5l_buf_8 clkload0 (.X());',
                        'sg13cmos5l_buf_8 clkload0 (.A(clock), .Y(real_net));',
                        'sg13cmos5l_buf_8 clkload0 (.A(clock), .X((real_net)));']:
            with self.assertRaises(ValueError):
                annotation_coverage(fixture_checks(), netlist)

    def test_unconstrained_warning_rejected(self):
        with self.assertRaisesRegex(ValueError, 'coverage warnings'):
            annotation_coverage(fixture_checks(tail='Warning: unconstrained endpoint'),
                                'sg13cmos5l_buf_8 clkload0 (.A(clock));')

    def test_duplicate_raw_metric_rejected(self):
        text = '%OL_METRIC_F timing__setup__ws__corner:nom_slow_1p08V_125C 1.5\n'
        self.assertEqual(len(fresh_metrics(text)), 1)
        with self.assertRaisesRegex(ValueError, 'duplicate raw timing metric'):
            fresh_metrics(text + text)

    def test_non_typical_failure_rejected_when_typical_passes(self):
        metrics = {name: 0 for name in checker.AGGREGATE_ZERO_COUNTS}
        for corner in CORNERS:
            metrics.update({name + '__corner:' + corner: 0 for name in checker.CORNER_ZERO_COUNTS})
            metrics.update({name + '__corner:' + corner: 0.1 for name in checker.CORNER_NONNEGATIVE_SLACKS})
        resolved = {'STA_CORNERS': CORNERS, 'TIMING_VIOLATION_CORNERS': ['*typ*']}
        self.assertEqual(checker.check_reports(metrics, resolved), [])
        key = 'timing__setup__ws__corner:nom_slow_1p08V_125C'
        for value in (-0.001, float('nan'), True):
            with self.subTest(value=value):
                metrics[key] = value
                self.assertTrue(checker.check_reports(metrics, resolved))
        del metrics[key]
        self.assertTrue(checker.check_reports(metrics, resolved))


if __name__ == '__main__':
    unittest.main()
