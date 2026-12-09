# SPDX-License-Identifier: Apache-2.0
"""Replay three supplemental roles requiring more than four output pads."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess

from ..bench import base, image
from ..external.runner import decode, read_csv
from . import firmware

HERE = Path(__file__).resolve().parent
DURATION = {'aud': 8000, 'lpc': 14000, 'seven_segment': 8000}
CHANNELS = {'aud': 'audata0 audata1 audata2 audata3 audck naudsync',
            'lpc': 'lad0 lad1 lad2 lad3 lclk lframe',
            'seven_segment': 'a b c d e f g'}


def simulate(out, archive, model):
    folder = out / 'models' / model
    folder.mkdir(parents=True)
    base.extract_models(archive, folder, model == 'gates')
    sources = [folder / f for f in base.RAM]
    if model == 'gates':
        sources.extend(folder / f for f in (*base.CELLS, base.NET))
    else:
        sources.extend(base.ROOT / 'src' / f for f in base.RTL)
    binary = folder / 'wide.vvp'
    subprocess.run(['iverilog', '-g2012', '-DFUNCTIONAL', '-s', 'wide_tb',
                    '-I', base.LOADER.parent, '-I', base.ROOT / 'src',
                    '-o', binary, *sources, HERE / 'wide_tb.sv'], check=True, cwd=folder)
    for role, duration in DURATION.items():
        trial = out / role / model
        trial.mkdir(parents=True)
        programs = getattr(firmware, role)()
        for i, words in enumerate(programs):
            (trial / f'e{i}.hex').write_text(image(words))
        a, b = map(len, programs)
        with (folder / f'{role}.log').open('w') as log:
            subprocess.run(['vvp', binary, f'+SIZE0={a}', f'+SIZE1={b}', f'+NS={duration}'],
                           cwd=trial, timeout=600, check=True, stdout=log, stderr=subprocess.STDOUT)
        report = (folder / f'{role}.log').read_text()
        base.require(f'verified e0={a} e1={b} starts=2' in report, report[-500:])
        print(model, role, a, b, 'words read back', flush=True)


def outside(role, rows):
    return decode(rows, role, {name: i for i, name in enumerate(CHANNELS[role].split())},
                  step_ns=10)


def check_annotations(role, records, values):
    if role == 'aud':
        expected = [f'0x{x:08X}' for x in values]
    elif role == 'seven_segment':
        expected = [' ', *map(str, values)]
    else:
        expected = []
        tar = ['TAR, cycle 0: 1111', 'TAR, cycle 1: 1111']
        for value in values:
            expected.extend(['Start of cycle for a target', 'Cycle type: I/O read',
                             'Address: 0x03f8', *tar, 'SYNC, cycle 0: 0000',
                             f'DATA: 0x{value:02x}', *tar])
    base.require([r['text'] for r in records] == expected, f'{role} annotation mismatch')


def check_pins(role, rows):
    base.require(rows[0][0] == 0 and rows[-1][0] == DURATION[role], 'capture bounds')
    for t, host, drive, pads, oe in rows:
        base.require(host == 255 and drive == 0 and pads | oe == 255, 'passive pulls')
    if role == 'seven_segment':
        base.require(all(row[4] == 127 for row in rows), 'segment enables')
        base.require([row[3] & 127 for row in rows] == [0, 0x5b, 0x6d, 0, 0], 'digit glitch')
        base.require(rows[3][0] - rows[2][0] == rows[2][0] - rows[1][0] == 2000, 'dwell')
        return [2, 5]

    edges = [row for prev, row in zip(rows, rows[1:]) if (prev[3] ^ row[3]) & 16]
    base.require(all(b[0] - a[0] == 200 for a, b in zip(edges, edges[1:])), 'clock')
    rising = [(pins & 15, pins >> 5 & 1, oe) for _, _, _, pins, oe in edges if pins & 16]
    if role == 'aud':
        base.require(len(rising) == 13 and all(r[4] == 63 for r in rows), 'AUD enables')
        base.require([(i, d) for i, (d, sync, _) in enumerate(rising) if sync] ==
                     [(0, 11), (9, 9), (12, 3)], 'AUD commands')
        full = sum(rising[i + 1][0] << (4 * i) for i in range(8))
        update = (full & ~255) | rising[10][0] | (rising[11][0] << 4)
        base.require([full, update] == [0x123456a5, 0x1234563c], 'AUD destinations')
        return [full, update]

    base.require(len(rising) == 28, 'LPC cycle count')
    values = []
    for start in (0, 14):
        lad, frame, oe = zip(*rising[start:start + 14])
        base.require(frame == (0,) + (1,) * 13, 'LFRAME#')
        base.require(lad[:9] == (0, 0, 0, 3, 15, 8, 15, 15, 0) and lad[11:] == (15, 15, 15),
                     'LPC address, turnaround, ready or idle')
        base.require(all(e == (48 if i in (7, 12) else 63) for i, e in enumerate(oe)),
                     'LPC direction')
        values.append(lad[9] | (lad[10] << 4))
    base.require(values == [0xa5, 0x3c], 'LPC data')
    return values


def receipt(path, value, read_only):
    if read_only:
        base.require(json.loads(path.read_text()) == value, f'stored {path.name} differs')
    else:
        base.save(path, value)


def verify(out, read_only, rerun=True):
    result = dict(clock_hz=50_000_000, sdf=False, netlist_sha256=base.FREEZE['netlist'],
                  physical_sha256=base.FREEZE['physical_zip'], roles={})
    for role in DURATION:
        folder = out / role
        programs = getattr(firmware, role)()
        for model in ('rtl', 'gates'):
            for i, words in enumerate(programs):
                saved = folder / model / f'e{i}.hex'
                base.require(saved.read_text() == image(words), 'program changed')
        path = folder / 'rtl/pins.csv'
        base.require(path.read_bytes() == (folder / 'gates/pins.csv').read_bytes(), 'model mismatch')
        rows = read_csv(path)
        values = check_pins(role, rows)
        records = outside(role, rows) if rerun else json.loads((folder / 'decoded.json').read_text())
        check_annotations(role, records, values)
        try:
            check_annotations(role, records, values[::-1])
        except ValueError:
            pass
        else:
            raise ValueError('swapped values accepted')
        receipt(folder / 'decoded.json', records, read_only)
        result['roles'][role] = dict(words=list(map(len, programs)), values=values,
                                    rows=len(rows), pins_sha256=base.digest(path.read_bytes()),
                                    swapped_rejected=True, annotations=len(records),
                                    image_sha256=[base.digest(image(p).encode()) for p in programs])
        print(role, len(records), 'annotations, model match, swapped order rejected')
    receipt(out / 'result.json', result, read_only)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out', type=Path)
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args()
    base.require(__debug__, 'run without -O')
    base.check_inputs()
    out = args.out.resolve()
    if not args.verify_only:
        archive = Path(os.environ['B7_PHYSICAL'])
        base.require(base.digest(archive.read_bytes()) == base.FREEZE['physical_zip'], 'physical kit')
        out.mkdir(parents=True, exist_ok=False)
        with ThreadPoolExecutor(2) as pool:
            jobs = [pool.submit(simulate, out, archive, model) for model in ('rtl', 'gates')]
            for job in jobs:
                job.result()
    verify(out, args.verify_only)


if __name__ == '__main__':
    main()
