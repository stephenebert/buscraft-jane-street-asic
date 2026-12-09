# SPDX-License-Identifier: Apache-2.0
"""Save compact reports. Keep the distributed gate models and VCDs outside Git."""

from hashlib import sha256
import json
import lzma
from pathlib import Path
import argparse
import re
from .activity import TOP
from .accounting import inventory, pack, reconcile
from .check import CASES, VIEWS, HERE, require, audit, parse
from .estimate import IMAGE, tcl


def sha(p):
    return sha256(p.read_bytes()).hexdigest()


def clock(path):
    content = path.read_bytes()
    require(
        b'$timescale\n\t1ps\n' in content and b'$var wire 1 ! clk $end' in content, 'clock path'
    )
    tokens = re.findall(rb'^(?:#(\d+)|([01xz])!)$', content, re.M)
    t = None
    edges = []
    for when, level in tokens:
        if when:
            t = int(when)
        else:
            edges.append((t, level))
    require(
        t == 12800000 and edges == [(i * 10000, str(i % 2).encode()) for i in range(1280)],
        'clock edges',
    )
    return dict(
        rises=640, activity_sha256=sha256(content[content.index(b'$version') :]).hexdigest()
    )


def collect(folder, out):
    out.mkdir(exist_ok=False, parents=True)
    rec = dict(
        image=IMAGE,
        netlist=sha(folder / (TOP + '.nl.v')),
        windows={},
        reports={},
        sources={p.name: sha(p) for p in HERE.glob('*.py')},
        timing={
            p.name: sha(p) for p in folder.iterdir() if p.suffix in ('.lib', '.sdc', '.spef')
        },
    )
    names, mapping = inventory((folder / (TOP + '.nl.v')).read_text())
    (out / 'groups.xz').write_bytes(lzma.compress(mapping))
    rec['accounting'] = {}
    for name in (*CASES, 'wrong-scope', 'no-vcd'):
        measured = name in CASES
        if measured:
            rec['windows'][name] = dict(
                json.loads((folder / name / 'window.json').read_text()),
                **clock(folder / name / 'activity.vcd'),
            )
        for view in VIEWS if measured else VIEWS[1:2]:
            d = folder / name / view
            require((d / 'report.tcl').read_text() == tcl(name, view), 'script')
            text, raw = (d / 'report.log').read_text().split('INSTANCES\n', 1)
            require(raw.endswith('END_INSTANCES\n'), 'truncated instance data')
            packed = pack(names, json.loads(raw.removesuffix('END_INSTANCES\n')))
            if not measured:
                # Remove just the 94,697 missing-pin names in each negative control.
                a, b = text.split('Unannotated pins:\n')
                lost, rest = b.split('\nCLOCK\n')
                require(len(lost.splitlines()) == 94697, 'incomplete control')
                text = a + 'Unannotated pins omitted\nCLOCK\n' + rest
            path = out / (name + ('-' + view if measured else '') + '.txt')
            path.write_text(text)
            path.with_suffix('.xz').write_bytes(lzma.compress(packed))
            accounting = reconcile(mapping, packed, parse(text, control=not measured))
            rec['accounting'][path.name] = dict(
                **accounting, terms_sha256=sha256(packed).hexdigest()
            )
            rec['reports'][path.name] = sha(path)
    (out / 'record.json').write_text(json.dumps(rec, sort_keys=True, indent=2) + '\n')
    audit(out)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('work', type=Path)
    p.add_argument('out', type=Path)
    args = p.parse_args()
    collect(args.work, args.out)
