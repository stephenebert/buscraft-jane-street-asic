# SPDX-License-Identifier: Apache-2.0
import copy
import unittest

from experiments.clock40_adoption.plan import make_plan
from experiments.clock40_adoption.observer import bus_phase, clock_observation, observer
from experiments.short_pulse_linux.program import firmware, uart_firmware


class ClockMigrationTests(unittest.TestCase):
    def test_same_absolute_stimuli_and_distinct_half_phase(self):
        plan = make_plan()
        self.assertEqual(len(plan['cases']), 9)
        for name in {s['previous_case_id'] for s in plan['cases']}:
            pair = [s for s in plan['cases'] if s['previous_case_id'] == name and s['phase_ns'] == 0]
            self.assertEqual(len(pair), 2)
            a, b = pair
            self.assertEqual(a['delay_clocks']*50000, b['delay_clocks']*25000)
            self.assertEqual(a['expected'], b['expected'])
            if a['pulse_width_clocks'] is not None:
                self.assertEqual(a['pulse_width_clocks']*50000, b['pulse_width_clocks']*25000)
        self.assertEqual(plan['cases'][-1]['phase_ns'], 12.5)

    def test_long_pulse_fits_at_both_clocks_and_range_stays_two_ms(self):
        for hz in (20000000, 40000000):
            words = firmware(hz//500, hz//500, clock_hz=hz).words
            self.assertLessEqual(len(words), 128)
            for delay, width in ((hz//500+1, 1), (1, hz//500+1)):
                with self.assertRaises(ValueError):
                    firmware(delay, width, clock_hz=hz)
        with self.assertRaises(ValueError):
            firmware(200, 60000)  # Default profile must still reject 3 ms.
        self.assertEqual(uart_firmware(), uart_firmware(128))
        self.assertNotEqual(uart_firmware(128), uart_firmware(256))

    def test_observer_derivation_is_explicit_and_profile_specific(self):
        _, a = observer(20000000, 0)
        _, b = observer(40000000, 0)
        _, c = observer(40000000, 12.5)
        self.assertEqual(len({a, b, c}), 3)
        for hz, phase in ((40000000, 25), (20000000, 12.5), (True, 0), (30000000, 0)):
            with self.assertRaises(ValueError): observer(hz, phase)

    def test_independent_clock_observation_rejects_wrong_and_missing_edges(self):
        value = dict(rises=101, first_ps=12500, last_ps=2512500,
                     minimum_period_ps=25000, maximum_period_ps=25000)
        clock_observation(value, 25000)
        with self.assertRaises(ValueError): clock_observation(value, 50000)
        for key, bad in [('rises', 100), ('last_ps', 2562500),
                         ('minimum_period_ps', 12500), ('maximum_period_ps', 50000)]:
            changed = copy.deepcopy(value); changed[key] = bad
            with self.assertRaises(ValueError): clock_observation(changed, 25000)

    def test_actual_bus_phase_not_just_metadata(self):
        for phase, offset in ((0, 0), (12.5, 12500)):
            obs = dict(clock_observation=dict(first_ps=12501), pin_rows=[
                dict(t_ps=3+offset+i*5000000, scl=i%2, rst_n=1) for i in range(20)])
            bus_phase(obs, 25000, phase)
            with self.assertRaises(ValueError): bus_phase(obs, 25000, 12.5-phase)
            obs['pin_rows'][5]['t_ps'] += 12500
            with self.assertRaises(ValueError): bus_phase(obs, 25000, phase)


if __name__ == '__main__': unittest.main()
