# SPDX-License-Identifier: Apache-2.0
"""Reassemble the three images and check the twelve saved pin captures offline."""
import argparse
from datetime import datetime
from importlib import import_module
from itertools import groupby
import json
from pathlib import Path
from .run import (FREEZE, HERE, ROOT, capture, check_inputs, decode, digest, inputs,
                  registered, require, stimulus_text)


def check_registration(timestamp, schedule):
    """Compare absolute times, including when the records use different UTC offsets."""
    def instant(value):
        moment = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if moment.tzinfo is None:
            raise ValueError('timestamp needs a UTC offset')
        return moment.timestamp()

    # Quicknet began at this Unix timestamp and emits a round every three seconds.
    issued = 1692803367 + 3 * (schedule['round'] - 1)
    if issued != schedule['scheduled_epoch'] or instant(schedule['scheduled_utc']) != issued:
        raise ValueError('inconsistent round schedule')
    if instant(timestamp) >= issued:
        raise ValueError('late registration')


def verify(folder):
    require(__debug__, 'run without -O')
    check_inputs()
    selected = registered()
    seed = bytes.fromhex(selected['randomness'])
    record = json.loads((HERE / 'beacon.json').read_text())
    reg = record['registration_activity']
    require(reg['after'] == '5427ab2e5a15b7e0b22b00f1c8ed6d374c7e2815', 'registration')
    check_registration(reg['timestamp'], json.loads((HERE / 'round.json').read_text()))
    total = 0
    for role in selected['selected']:
        firmware = import_module(f'{__package__}.{role}.firmware')
        words = firmware.assemble(seed)
        require(1 <= len(words) <= 512, 'word count')
        image = ''.join(f'{word:04x}\n' for word in words).encode()
        answers = []
        for alternate in (False, True):
            case = role + ('-alt' if alternate else '')
            base = folder / case
            rec = json.loads((base / 'result.json').read_text())
            require(rec['role'] == role and rec['alternate'] is alternate, 'case identity')
            require(rec['clock_hz'] == 50_000_000 and rec['sdf'] is False, 'model')
            require(rec['netlist_sha256'] == FREEZE['netlist'], 'logical gates')
            require(rec['image_sha256'] == digest(image) and rec['words'] == len(words), 'image')
            events, values = inputs(role, seed, alternate)
            require(rec['peer_sha256'] == digest(stimulus_text(events).encode()), 'peer')
            traces = []
            for model in ('rtl', 'gates'):
                path = base / model / 'pins.csv'
                traces.append(path.read_bytes())
                rows = capture(path, events)
                observed = decode(role, rows, values, alternate)
                observed['pins_sha256'] = digest(traces[-1])
                require(observed == rec[model], case + ' ' + model)
            require(traces[0] == traces[1], 'RTL/gate mismatch')
            # Require a change in the chip's driven values, even after masking peer inputs.
            states = ((t, pads & oe, oe) for t, _, _, pads, oe in rows)
            answers.append([next(group) for _, group in groupby(states, key=lambda x: x[1:])])
            total += len(rows)
            print(f'PASS {case:<11} {len(words):3} words   {len(rows):4} matching records   mutation rejected')
        require(answers[0] != answers[1], 'outputs did not change')
    print(f'PASS {len(selected["selected"])} roles, {total} paired records across both sets')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT / 'results/build7/blind')
    verify(parser.parse_args().root)
