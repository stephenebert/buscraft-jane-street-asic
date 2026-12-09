# SPDX-License-Identifier: Apache-2.0
"""Matched absolute-time Linux stimuli at 20 and 40 MHz."""
import copy
from experiments.application_gpio_paths.plan import make_plan as gpio_plan

CASES = ('v2-rising-pulse', 'v2-low-both-1500us',
         'v2-both-no-event', 'v2-low-falling-persistent')


def make_plan():
    previous = {case['id']: case for case in gpio_plan()['cases']}
    result = []
    settings = [(mhz, 0, name) for mhz in (20, 40) for name in CASES]
    settings.append((40, 12.5, 'v2-low-both-1500us'))
    for mhz, phase, name in settings:
        spec = copy.deepcopy(previous[name])
        spec.update(id=f'{mhz}mhz-phase{str(phase).replace(".", "p")}-{name}',
                    previous_case_id=name, clock_hz=mhz*1000000, phase_ns=phase)
        spec['delay_clocks'] *= mhz//20
        if spec['pulse_width_clocks'] is not None:
            spec['pulse_width_clocks'] *= mhz//20
        spec['expected'] = {'edge_snapshot': spec['expected']['edge_snapshot']}
        spec['pulse_duration_contract'] = (
            f'Observed high interval equals pulse_width_clocks * {1000000//mhz}ps exactly. '
            'Delay includes up to 2us of trigger recognition latency.')
        result.append(spec)
    return dict(schema='buscraft-clock-adoption-linux-v1', cases=result,
                expected_cases=9, candidate_core='experiments/hardware_extension/rtl/flex_core.v',
                bus_half_period_ps=5000000, uart_bit_period_ps=6400000,
                query_interval_ps=5000000, query_count=1000,
                scope='Same candidate RTL and patched Linux driver at both clocks; equal physical-time stimuli and UART baud.',
                limits=['Functional QEMU/RTL coupling, not physical Linux scheduling.',
                        'CPU and IPC waits do not advance simulated chip time.',
                        'No SDF, pad, board or silicon measurements.'])
