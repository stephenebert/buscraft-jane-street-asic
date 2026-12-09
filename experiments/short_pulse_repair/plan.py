# SPDX-License-Identifier: Apache-2.0
"""Predeclared application requirements; baseline failures remain failures."""
from experiments.short_pulse_linux.recipe import compile_plan


def make_plan():
    descriptions = [
        ('required-1500us', 10, 1500, 'pulse', 'rising', 1),
        ('required-1800us', 10, 1800, 'pulse', 'rising', 1),
        ('no-event', 10, None, 'none', 'rising', 0),
        ('persistent', 10, None, 'persistent', 'rising', 1),
        ('late-1800us', 1300, 1800, 'pulse', 'rising', 1),
        ('falling-1500us', 10, 1500, 'pulse', 'falling', 1),
        ('falling-persistent', 10, None, 'persistent', 'falling', 0),
        ('both-1500us', 10, 1500, 'pulse', 'both', 1),
        ('both-1800us', 10, 1800, 'pulse', 'both', 2),
    ]
    requests=[]
    for name,delay,width,mode,edge,count in descriptions:
        entry=dict(id=name,driver='complete_fix',delay_us=delay,mode=mode,expected_notifications=count)
        if width is not None: entry['width_us']=width
        requests.append(entry)
    plan=compile_plan(dict(schema='short-pulse-recipe-v1',cases=requests))
    for case, description in zip(plan['cases'],descriptions):
        edge=description[4]
        expected=case['expected']['complete_fix']
        expected.update(post_read_done=True,pending=0,mutex_blocked=False)
        case['expected']['capture_fix']=dict(expected)
        case['edge_request']=edge
        case['allowed_event_ids']={'rising':[1],'falling':[2],'both':[1,2]}[edge]
        case.pop('driver')
    plan.update(schema='short-pulse-repair-plan-v1',variants=['complete_fix','capture_fix'],
        declared_boot_count=len(plan['cases'])*2,
        scope='Additive single-edge captured-direction repair of pinned complete_fix; original requirements and RTL retained.',
        both_edge_contract='Preserve coalesced notification behavior. 1500us expects one final falling label; 1800us expects rising then falling. This is not two-edge recovery for a completed pulse.',
        limits=['INTCAP is not a FIFO; repeated transitions and unflagged completed pulses cannot be reconstructed.',
                'Per-pin INTF ownership retained; no bank-wide inference of another pin event.',
                'Separate bank reads and current GPIO clearing can consume events arising during service.',
                'GPIO reads outside IRQ handling can clear interrupts; no fix claimed for destructive reads.',
                'No board, silicon, calibrated CPU timing, SDF, or current-upstream defect claim.'])
    return plan
