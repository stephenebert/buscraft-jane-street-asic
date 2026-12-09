#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check startup convergence and ordered host results alongside the pin audit."""
import csv
from pathlib import Path

from experiments.jtag_flex.audit import TRANSITIONS, audit as pin_audit

STATES = ('reset', 'idle', 'select_dr', 'capture_dr', 'shift_dr', 'exit1_dr',
          'pause_dr', 'exit2_dr', 'update_dr', 'select_ir', 'capture_ir',
          'shift_ir', 'exit1_ir', 'pause_ir', 'exit2_ir', 'update_ir')
HOST_TAGS = [10, 11, 12, 13, 20, 30, 31]


def audit(folder, engine, initial_state, reset_clocks, plan):
    folder = Path(folder)
    result = pin_audit(folder, engine, int(plan['idcode'], 16), int(plan['bypass'], 16))
    with (folder / 'readback.csv').open() as stream:
        tags = [int(row['tag']) for row in csv.DictReader(stream) if int(row['tag'])]
    if tags != HOST_TAGS:
        result['errors'].append('Host result order or count differs')
    result['host_result_order'] = tags
    with (folder / 'pins.csv').open() as stream:
        rows = list(csv.DictReader(stream))
    pin = engine * 4
    state, prefix = STATES[initial_state], []
    for previous, row in zip(rows, rows[1:]):
        before = int(previous['inputs'], 16) >> pin & int(previous['oe'], 16) >> pin & 1
        after = int(row['inputs'], 16) >> pin & int(row['oe'], 16) >> pin & 1
        if not before and after:
            tms = int(row['inputs'], 16) >> (pin + 1) & 1
            state = TRANSITIONS[state][tms]
            prefix.append({'tms': tms, 'state_after': state})
            if len(prefix) == reset_clocks:
                break
    if reset_clocks == 5 and (len(prefix) != 5 or any(x['tms'] != 1 for x in prefix)
                              or prefix[-1]['state_after'] != 'reset'):
        result['errors'].append('Reset prefix did not reach reset from declared initial state')
    result['reset_prefix'] = prefix
    result['errors'] = sorted(set(result['errors']))
    result['status'] = 'failed' if result['errors'] else 'passed'
    return result
