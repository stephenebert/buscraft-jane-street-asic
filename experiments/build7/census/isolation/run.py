# SPDX-License-Identifier: Apache-2.0
"""Load the same two images into clean and fault simulations on both models."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess

from ..bench import base, image
from .firmware import receiver, transmitter

HERE = Path(__file__).resolve().parent
LEFT = (0x93e5, 0x4001, 0x00ff, 0xf3a8, 0xa56c)
RIGHT = (0x1234, 0x9abc, 0x8001, 0x00ff, 0xfe11)
CASES = {'clean': (16, 16, 16, 16, 16), 'fault': (16, 15, 16, 17, 16)}


def peer(widths):
    # One leading right LSB. Update SD and WS on falling edges.
    events = [(0, 0xfb, 7)]
    when = 2000
    bits = [(0, 0)]
    for left, right, width in zip(LEFT, RIGHT, widths):
        stereo = (left << 16) | right
        for index in range(32):
            bits.append((int(width - 1 <= index < 31), (stereo >> (31 - index)) & 1))
    for ws, sd in bits:
        low = 0xf8 | (sd << 2) | (ws << 1)
        events.extend([(when, low, 7), (when + 320, low | 1, 7)])
        when += 640
    events.append((113_600, events[-1][1], 7))
    return events


def simulate(out, archive, model, images):
    folder = out / model
    folder.mkdir()
    base.extract_models(archive, folder, model == 'gates')
    sources = [folder / f for f in base.RAM]
    if model == 'gates':
        sources.extend(folder / f for f in (*base.CELLS, base.NET))
    else:
        sources.extend(base.ROOT / 'src' / f for f in base.RTL)
    binary = folder / 'dual.vvp'
    subprocess.run(['iverilog', '-g2012', '-DFUNCTIONAL', '-s', 'dual_tb',
                    '-I', base.LOADER.parent, '-I', base.ROOT / 'src',
                    '-o', binary, *sources, HERE / 'dual_tb.sv'], check=True, cwd=folder)
    rx, tx = map(len, images)
    for case, widths in CASES.items():
        trial = folder / case
        trial.mkdir()
        for name, words in zip(('rx', 'tx'), images):
            (trial / f'{name}.hex').write_text(image(words))
        (trial / 'host.txt').write_text(base.stimulus_text(peer(widths)))
        with (trial / 'simulation.log').open('w') as log:
            subprocess.run(['vvp', binary, f'+RX={rx}', f'+TX={tx}'], cwd=trial, timeout=600,
                           check=True, stdout=log, stderr=subprocess.STDOUT)
        report = (trial / 'simulation.log').read_text()
        base.require(f'verified rx={rx} tx={tx} starts=2' in report, report[-500:])
        print(model, case, rx, tx, 'words read back', flush=True)


def verify(out, images):
    from .decoder import check, negative_controls
    result = dict(clock_hz=50_000_000, sdf=False, netlist_sha256=base.FREEZE['netlist'],
                  physical_sha256=base.FREEZE['physical_zip'], cases={})
    for name, words in zip(('rx', 'tx'), images):
        result[name] = dict(words=len(words), sha256=base.digest(image(words).encode()))
    previous = None
    for case, widths in CASES.items():
        expected = peer(widths)
        pins = (out / 'rtl' / case / 'pins.csv').read_bytes()
        for model in ('rtl', 'gates'):
            trial = out / model / case
            base.require((trial / 'pins.csv').read_bytes() == pins, 'model trace mismatch')
            base.require((trial / 'host.txt').read_text() == base.stimulus_text(expected), 'peer file')
            for name, words in zip(('rx', 'tx'), images):
                base.require((trial / f'{name}.hex').read_text() == image(words), 'firmware file')
        rows, dac, report = check(out / 'rtl' / case / 'pins.csv', expected, LEFT, RIGHT, widths)
        if previous is not None:
            base.require(previous == dac, 'DAC event times, levels or enables changed')
        previous = dac
        report.update(rows=len(rows), pins_sha256=base.digest(pins),
                      peer_sha256=base.digest(base.stimulus_text(expected).encode()),
                      rejected_mutations=negative_controls(rows, LEFT, RIGHT, widths))
        result['cases'][case] = report
    result['dac_events'] = len(previous)
    result['dac_sha256'] = base.digest(''.join(f'{t},{pins},{oe}\n' for t, pins, oe in previous).encode())
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out', type=Path)
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args()
    base.require(__debug__, 'run without -O')
    base.check_inputs()
    out = args.out.resolve()
    images = receiver(), transmitter()
    if not args.verify_only:
        archive = Path(os.environ['B7_PHYSICAL'])
        base.require(base.digest(archive.read_bytes()) == base.FREEZE['physical_zip'], 'physical kit')
        out.mkdir(parents=True, exist_ok=False)
        with ThreadPoolExecutor(2) as pool:
            jobs = [pool.submit(simulate, out, archive, model, images) for model in ('rtl', 'gates')]
            for job in jobs:
                job.result()
    result = verify(out, images)
    receipt = out / 'result.json'
    if args.verify_only:
        base.require(receipt.read_text() == json.dumps(result, indent=2, sort_keys=True) + '\n',
                     'recorded result differs from decode')
    else:
        base.save(receipt, result)
    print(receipt.read_text())


if __name__ == '__main__':
    main()
