"""Replay independently generated timing-interpreter traces on public flex pins."""
import json
import os
from pathlib import Path
import cocotb
from cocotb.triggers import Timer
from flex_timing_pins import FlexPins


@cocotb.test()
async def extended_timing_semantics(dut):
    cases = json.loads(Path(os.environ['FLEX_TIMING_ISA_CASES']).read_text())
    path = Path(os.environ['FLEX_TIMING_ISA_METRICS'])
    report = dict(status='incomplete', cases=[], mismatches=[])
    try:
        for case in cases:
            pins = FlexPins(dut, case['engine'], case.get('hardware_profile', 'flex-v2'),
                            case.get('pin_mapping'), case.get('writable_mask', 15))
            pins.set_external(case['raw_inputs'], 15)
            await pins.reset()
            await pins.load(case['program'])
            await pins.start(model=False)
            observations = []
            for cycle in range(len(case['expected'])):
                await pins.cycle()
                state = pins.status()
                observation = dict(output=pins.protocol_output, direction=pins.direction,
                                   running=bool(state['running']), paused=bool(state['paused']),
                                   fault=bool(state['fault']))
                if case.get('hardware_profile') == 'flex-v3':
                    observation.update(physical_output=int(dut.uio_out.value),
                                       physical_direction=int(dut.uio_oe.value))
                observations.append(observation)
                if observation != case['expected'][cycle]:
                    report['mismatches'].append(dict(id=case['id'], cycle=cycle,
                        expected=case['expected'][cycle], actual=observation))
            rx = await pins.read_rx()
            if rx != case['received']:
                report['mismatches'].append(dict(id=case['id'], expected_rx=case['received'], actual_rx=rx))
            report['cases'].append(dict(id=case['id'], observations=observations, received=rx))
            await Timer(1, unit='ps')
        report['status'] = 'passed' if not report['mismatches'] else 'failed'
    finally:
        path.write_text(json.dumps(report, indent=2) + '\n')
    assert not report['mismatches'], repr(report['mismatches'][:5])
