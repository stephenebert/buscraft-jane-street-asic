# SPDX-License-Identifier: Apache-2.0
"""Reconcile the raw OpenSTA groups, observed clock and exact public trace references."""

import argparse
from hashlib import sha256
import json
import math
import lzma
from pathlib import Path
import re

from .accounting import IMAGE, TERMS, GROUPS, require, reconcile

HERE = Path(__file__).resolve().parent
RESULTS = HERE.parents[2] / 'results/build7/power'
CASES = ('stopped', 'burst-base', 'uart-base', 'can-race')
VIEWS = ('fast_1p32V_m40C', 'typ_1p20V_25C', 'slow_1p08V_125C')
PINS = 94697


TIMING_HASH = '083aa4b9291600961e45b8f58f9d36d8c75959da0ba9d44ebadd588febeb241c'


def parse(text, control=False):
    # Reject unknown scope even if the fallback estimate looks reasonable.
    require('Error:' not in text and 'Warning:' not in text, 'STA diagnostic')
    header, block = text.split('\nPOWER\n')
    require(block.endswith('END_POWER\n'), 'incomplete STA report')
    annotation, clock = header.split('\nANNOTATIONS\n')[1].split('\nCLOCK\n')
    coverage = [row.split() for row in annotation.splitlines()]
    if control:
        expected = [['unannotated', str(PINS)], ['Unannotated', 'pins', 'omitted']]
    else:
        expected = [['vcd', str(PINS)], ['unannotated', '0'], ['Unannotated', 'pins:']]
    require(coverage == expected, 'activity coverage')
    require(clock.strip() == '1.00000e+08 0.500 clock', 'clock')
    groups = json.loads(block.split('END_POWER')[0])
    require(set(groups) == set(GROUPS) | {'Total'}, 'bad groups')
    for row in groups.values():
        require(
            set(row) == set(TERMS) | {'total'}
            and all(math.isfinite(v) and v >= 0 for v in row.values()),
            'bad terms',
        )
    return groups


def read_report(path, rec, mapping, control=False):
    require(sha256(path.read_bytes()).hexdigest() == rec['reports'][path.name], 'report digest')
    groups = parse(path.read_text(), control)
    packed = lzma.decompress(path.with_suffix('.xz').read_bytes())
    accounting = reconcile(mapping, packed, groups)
    require(
        rec['accounting'][path.name]
        == dict(**accounting, terms_sha256=sha256(packed).hexdigest()),
        'per-instance accounting',
    )
    return groups


def audit(root):
    rec = json.loads((root / 'record.json').read_text())
    require(rec['image'] == IMAGE, 'solver image')
    require(set(rec['windows']) == set(CASES), 'activity windows')
    mapping = lzma.decompress((root / 'groups.xz').read_bytes())
    require(set(rec['sources']) == {p.name for p in HERE.glob('*.py')}, 'source inventory')
    require(
        sha256(json.dumps(rec['timing'], sort_keys=True).encode()).hexdigest() == TIMING_HASH,
        'timing inputs',
    )
    for name, h in rec['sources'].items():
        require(sha256((HERE / name).read_bytes()).hexdigest() == h, name)
    freeze = json.loads((HERE.parent / 'blind/freeze.json').read_text())
    require(rec['netlist'] == freeze['netlist'], 'hosted design')
    for name in CASES:
        info = rec['windows'][name]
        require(info['rises'] == 640 and info['elapsed_ps'] == 12800000, 'duration')
        require(re.fullmatch('[a-f0-9]{64}', info['activity_sha256']), 'activity hash')
        if name != 'stopped':
            require(
                info.get('prefix_bytes') == (1745 if name == 'can-race' else None),
                'trace length',
            )
            pins = RESULTS.parent / (
                'can_transceiver/rtl.csv'
                if name == 'can-race'
                else 'spi_uart/' + name + '/pins.csv'
            )
            require(
                sha256(pins.read_bytes()[: info.get('prefix_bytes')]).hexdigest()
                == info['pin_sha256'],
                'pins',
            )
    for corner in VIEWS:
        values = []
        for name in CASES:
            path = root / f'{name}-{corner}.txt'
            groups = read_report(path, rec, mapping)
            values.append(groups['Total']['total'] * 1000)
        print(corner, 'mW', *(f'{v:.4f}' for v in values))
    controls = []
    for name in ('no-vcd', 'wrong-scope'):
        text = (root / (name + '.txt')).read_text()
        require(
            sha256(text.encode()).hexdigest() == rec['reports'][name + '.txt'], 'control digest'
        )
        try:
            parse(text)
        except ValueError as err:
            require(str(err) == 'activity coverage', 'control reason')
        else:
            raise ValueError('accepted default activity')
        controls.append(read_report(root / (name + '.txt'), rec, mapping, True))
    require(
        controls[0] == controls[1]
        and rec['accounting']['no-vcd.txt'] == rec['accounting']['wrong-scope.txt'],
        'unannotated controls disagree',
    )
    print('PASS 12 annotated reports, both unannotated controls rejected, all 14 sums replayed')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('root', type=Path, nargs='?', default=RESULTS)
    audit(p.parse_args().root)
