# SPDX-License-Identifier: Apache-2.0
"""Replay the retained pin traces and loader transcripts, without a simulator."""
import argparse
from bisect import bisect_right
import json
from pathlib import Path

from ..blind import run as rig
from . import decoder as d
from .run import CASES, HERE, TX, programs

RESULTS = rig.ROOT / 'results/build7/spi_uart'


def grade(name, rows, log):
    role, variant = name.split('-')
    uart, late, bad = role == 'uart', variant == 'late', variant == 'bad'
    decoded = d.uart(rows) if uart else d.spi(rows, late)
    d.require(decoded['tx'] == TX[role], 'TX payload')
    d.require(decoded['peer'] == CASES[name], 'peer payload')
    if uart:
        d.require(decoded['bad_stops'] == ([4] if bad else []), 'stop bit')
    elif late:
        d.require(decoded['high_phase_140ns'] == ('dce28136' if role == 'burst' else 'e2'), 'unstable input')
    else:
        d.require(decoded['high_phase_140ns'] == decoded['peer'], 'MISO hold')
    wanted = [f'verified engine={i} profile=0701 words={len(code.splitlines())}'
              for i, code in enumerate(programs(role))]
    if uart:
        wanted.append('halt engine=0')
    if bad:
        wanted.append('fault engine=1 status=4')
    else:
        received = decoded['high_phase_140ns'] if name == 'spi-late' else decoded['peer']
        wanted += [f'rx index={i} byte={x:02x}' for i, x in enumerate(bytes.fromhex(received))]
        wanted.append(f'halt engine={int(uart)}')
    d.require(log == wanted + ['released'], 'loader transcript')
    decoded['readback'] = None if bad else received
    return decoded


def flip(rows, pin, start, stop):
    # Invert one whole data bit, keeping the pad and peer electrically consistent.
    times = [r[0] for r in rows]
    changed = []
    for t in sorted(set(times + [start, stop])):
        _, h, drive, pads, oe = rows[bisect_right(times, t)-1]
        mask = 1 << pin if start <= t < stop else 0
        row = (t, h ^ (mask & drive), drive, pads ^ mask, oe)
        if not changed or row[1:] != changed[-1][1:] or t == times[-1]:
            changed.append(row)
    return changed


def controls(name, rows, log):
    uart = name.startswith('uart')
    tx = (0, 1070, 2070) if uart else (0, 530, 930)
    peer = (4, 1447, 2447) if uart else (1, 510, 910)
    changes = [('TX payload', flip(rows, *tx), log), ('peer payload', flip(rows, *peer), log)]
    if uart:
        changes.append(('stop bit', flip(rows, 4, 39447, 40447), log))
    else:
        skew = [(t + (20 if t == 690 else 0), *x) for t, *x in rows]
        changes.append(('SCK high', skew, log))
    wrong = log.copy()
    i = next(i for i, line in enumerate(log) if line.startswith(('rx ', 'fault ')))
    wrong[i] = wrong[i][:-1] + format(int(wrong[i][-1], 16) ^ 1, 'x')
    changes.append(('loader transcript', rows, wrong))
    rejected = []
    for label, altered, transcript in changes:
        try:
            grade(name, altered, transcript)
        except ValueError as exc:
            d.require(str(exc) == label, f'{name}: unexpected mutation failure {exc}')
            rejected.append(label)
        else:
            raise ValueError(f'{name}: undetected {label}')
    return rejected


def replay(folder):
    rig.check_inputs()
    records = {}
    code = {role: [dict(words=len(x.splitlines()), sha256=rig.digest(x.encode()))
                   for x in programs(role)] for role in TX}
    for name in CASES:
        case = folder / name
        raw = case / 'pins.csv'
        rows = d.read(raw)
        sha = rig.digest(raw.read_bytes())
        transcripts = [(case / f'{m}.txt').read_text().splitlines() for m in ('rtl', 'gates')]
        d.require(transcripts[0] == transcripts[1] and transcripts[0][-1] == f'pins_sha256={sha}',
                  f'{name}: model mismatch')
        log = transcripts[0][:-1]
        detail = grade(name, rows, log)
        detail.update(rejected=controls(name, rows, log), pins_sha256=sha, rows=len(rows))
        records[name] = detail
        print(name, 'TX', detail['tx'], 'peer', detail['peer'], 'RX', detail['readback'] or 'FAULT')
    for variant in ('base', 'changed', 'late'):
        d.require(records['spi-' + variant]['pins_sha256'] == records['aligned-' + variant]['pins_sha256'],
                  'original and aligned SPI waveforms differ')
    return dict(clock_hz=50000000, sdf=False, models=['rtl', 'gates'],
                netlist_sha256=rig.FREEZE['netlist'], qualification_sha256=rig.FREEZE['qualification_zip'],
                simulator=(folder / 'simulator.txt').read_text().strip(),
                source_sha256={p.name: rig.digest(p.read_bytes()) for p in
                               [HERE / 'firmware.py', HERE / 'pins_tb.sv', rig.ROOT / 'tools/uart_program.py']},
                programs=code, cases=records)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--records', type=Path, default=RESULTS)
    folder = parser.parse_args().records
    record = replay(folder)
    d.require(record == json.loads((folder / 'result.json').read_text()), 'result mismatch')
    print(f'{len(CASES)} matched RTL/gate pairs, {sum(len(x["rejected"]) for x in record["cases"].values())} rejected mutations')


if __name__ == '__main__':
    main()
