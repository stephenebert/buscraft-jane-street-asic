# SPDX-License-Identifier: Apache-2.0
"""Re-audit input guards using explicit unit stubs, not simulated DUT results."""
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from experiments.clock40_adoption import check_linux as check
from experiments.clock40_adoption.plan import make_plan


class ReauditGuardTests(unittest.TestCase):
    def setUp(self):
        self.spec = next(s for s in make_plan()['cases']
            if s['clock_hz'] == 40000000 and s['phase_ns'] == 0 and s['previous_case_id'] == 'v2-low-both-1500us')
        self.programs = {'trigger':[1], 'uart':[2]}
        capture = dict(pin_rows=[dict(t_ps=0), dict(t_ps=2525000)], end_ps=2525000,
            clock_observation=dict(rises=101, first_ps=12500, last_ps=2512500,
                minimum_period_ps=25000, maximum_period_ps=25000))
        self.isolated = copy.deepcopy(capture)
        self.obs = dict(capture, program_words=[1], short_pulse={'uart_program_words':[2]})
        self.console = ('BE_REQUEST abi=v2 edge=both active_low=1\n'
            'LI_EVENT id=2 timestamp=100\nAP_V2 offset=0 seqno=1 line_seqno=1 timestamp=100\n'
            'LI_EVENT id=1 timestamp=200\nAP_V2 offset=0 seqno=2 line_seqno=2 timestamp=200\n'
            'BE_LIVE value=1\n')
        self.decoded = {'discrepancies':[], 'handler_reads':[{'pointer':18,'data':[0,0]}]}

    def observe(self, spec=None, console=None):
        def decoded(*args): return copy.deepcopy(self.decoded)
        with patch.object(check, 'observer', return_value=(decoded, 'unit-observer')):
            return check.observed_case(spec or self.spec, self.obs, self.isolated,
                                       self.console if console is None else console, self.programs)

    def test_subscription_direction_and_metadata_are_independently_checked(self):
        self.assertEqual(self.observe()['actual_event_ids'], [2,1])
        for old,new in [('edge=both','edge=rising'), ('active_low=1','active_low=0'),
                        ('LI_EVENT id=2','LI_EVENT id=1'), ('line_seqno=2','line_seqno=1')]:
            with self.subTest(change=(old,new)):
                with self.assertRaises(ValueError):
                    self.observe(console=self.console.replace(old,new))
        with self.assertRaises(ValueError):
            self.observe(console=self.console+'BE_REQUEST abi=v2 edge=both active_low=1\n')

    def test_forged_live_label_and_expectation_still_require_matching_wire_read(self):
        spec = copy.deepcopy(self.spec); spec['expected_live_value'] = 0
        with self.assertRaisesRegex(ValueError, 'actual GPIO wire response'):
            self.observe(spec=spec, console=self.console.replace('BE_LIVE value=1','BE_LIVE value=0'))
        self.decoded['handler_reads'][-1]['pointer'] = 16
        with self.assertRaisesRegex(ValueError, 'actual GPIO wire response'):
            self.observe()

    def test_program_binding_precedes_observation(self):
        self.obs['program_words'] = [3]
        with patch.object(check, 'observer') as observer:
            with self.assertRaisesRegex(ValueError, 'trigger program'):
                self.observe()
            observer.assert_not_called()

    def test_shortened_busy_and_isolated_clock_coverage_rejected_before_wire_decode(self):
        for which in ('obs', 'isolated'):
            with self.subTest(capture=which):
                recording = getattr(self, which)
                original = copy.deepcopy(recording['clock_observation'])
                # Still a valid internal cadence, but missing the final cycle.
                recording['clock_observation']['rises'] -= 1
                recording['clock_observation']['last_ps'] -= 25000
                with self.assertRaisesRegex(ValueError, 'omits capture tail'):
                    self.observe()
                recording['clock_observation'] = original

    def test_artifact_paths_cannot_escape_packet(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory); packet = base/'packet'; packet.mkdir()
            inside = packet/'good'; inside.write_text('inside')
            outside = base/'outside'; outside.write_text('outside')
            (packet/'alias').symlink_to(outside)
            self.assertEqual(check.member(packet,'good'), inside)
            for name in ('../outside','/outside','alias','missing','a/../good'):
                with self.subTest(name=name):
                    with self.assertRaises(ValueError): check.member(packet,name)


class GuestCompletionTests(unittest.TestCase):
    def test_declared_guest_direct_poweroff_has_no_shell_exit_marker(self):
        check.guest_poweroff_complete('other output\nLI_COMPLETE\nreboot: Power down\n')
        for damaged in ('reboot: Power down\n', 'LI_COMPLETE\n',
                'reboot: Power down\nLI_COMPLETE\n',
                'LI_COMPLETE\nLI_COMPLETE\nreboot: Power down\n',
                'LI_COMPLETE\nFULL_LINUX_GUEST_EXIT=0\nreboot: Power down\n',
                'LI_COMPLETE\nFULL_LINUX_GUEST_EXIT=2\nreboot: Power down\n',
                'LI_ERROR bad\nLI_COMPLETE\nreboot: Power down\n'):
            with self.subTest(console=damaged):
                with self.assertRaises(ValueError): check.guest_poweroff_complete(damaged)


class WholeClockCaptureTests(unittest.TestCase):
    def capture(self, period):
        return dict(pin_rows=[dict(t_ps=2), dict(t_ps=101*period)], end_ps=101*period,
            clock_observation=dict(rises=101, first_ps=period//2,
                last_ps=100*period+period//2, minimum_period_ps=period, maximum_period_ps=period))

    def test_full_clock_capture_covers_both_profile_endpoints(self):
        for period in (25000, 50000):
            check.clock_capture_coverage(self.capture(period), period)

    def test_partial_capture_cannot_hide_missing_prefix_or_tail(self):
        for period in (25000, 50000):
            for endpoint, direction in (('first_ps', 1), ('last_ps', -1)):
                with self.subTest(period=period, endpoint=endpoint):
                    recording = self.capture(period)
                    recording['clock_observation'][endpoint] += direction * period
                    recording['clock_observation']['rises'] -= 1
                    with self.assertRaisesRegex(ValueError, 'omits capture'):
                        check.clock_capture_coverage(recording, period)

    def test_clock_and_trace_endpoints_require_exact_integers(self):
        for field in ('first_ps', 'last_ps'):
            for bad in (True, None, 12500.0):
                with self.subTest(field=field, value=bad):
                    recording = self.capture(25000)
                    recording['clock_observation'][field] = bad
                    with self.assertRaisesRegex(ValueError, 'integer picoseconds'):
                        check.clock_capture_coverage(recording, 25000)
        for field in ('end_ps', 'first_row', 'last_row'):
            recording = self.capture(25000)
            if field == 'end_ps': recording[field] = float(recording[field])
            else:
                row = recording['pin_rows'][0 if field == 'first_row' else -1]
                row['t_ps'] = float(row['t_ps'])
            with self.assertRaisesRegex(ValueError, 'integer picoseconds'):
                check.clock_capture_coverage(recording, 25000)

    def test_malformed_clock_count_and_capture_endpoint_rejected(self):
        for field, value in (('rises', 101.0), ('rises', True), ('minimum_period_ps', 25000.0),
                             ('maximum_period_ps', 50000), ('rises', 102)):
            recording = self.capture(25000);recording['clock_observation'][field] = value
            with self.assertRaises(ValueError): check.clock_capture_coverage(recording, 25000)
        recording = self.capture(25000);recording['end_ps'] += 1
        with self.assertRaisesRegex(ValueError, 'endpoints disagree'):
            check.clock_capture_coverage(recording, 25000)


if __name__ == '__main__': unittest.main()
