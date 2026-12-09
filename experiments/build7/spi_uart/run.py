# SPDX-License-Identifier: Apache-2.0
"""Generate fresh public-pin records from the frozen RTL and hosted gate models."""
import argparse
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from ..blind import run as rig
from .firmware import images

HERE = Path(__file__).resolve().parent
TX = {'spi': '9f', 'aligned': '9f', 'burst': '03ac704d', 'uart': 'd32871a6'}
CASES = {
    'spi-base': '62', 'spi-changed': 'bd', 'spi-late': '62',
    'aligned-base': '62', 'aligned-changed': 'bd', 'aligned-late': '62',
    'burst-base': '5ce28136', 'burst-changed': 'a31d7ec9', 'burst-late': '5ce28136',
    'uart-base': '4e91c25b', 'uart-changed': 'b16e3da4', 'uart-bad': '4e91c25b',
}


def programs(role):
    return [''.join(f'{x:04x}\n' for x in words) for words in images(role, bytes.fromhex(TX[role]))]


def compile_model(path, archive, gates):
    path.mkdir()
    rig.extract_models(archive, path, gates)
    files = [path / name for name in rig.RAM]
    files += ([path / name for name in (*rig.CELLS, rig.NET)] if gates else
              [rig.ROOT / 'src' / name for name in rig.RTL])
    subprocess.run(['iverilog', '-g2012', '-DFUNCTIONAL', '-s', 'pins_tb',
                    '-I', rig.LOADER.parent, '-I', rig.ROOT / 'src', '-o', 'pins.vvp',
                    *files, HERE / 'pins_tb.sv'], cwd=path, check=True)


def simulate(path, name, peer):
    role, variant = name.split('-')
    sizes = [0, 0]
    for i, code in enumerate(programs(role)):
        (path / f'{i}.hex').write_text(code)
        sizes[i] = len(code.splitlines())
    bad = int(variant in ('bad', 'late'))
    proc = subprocess.run(['vvp', 'pins.vvp', f'+SIZE0={sizes[0]}', f'+SIZE1={sizes[1]}',
                           f'+COUNT={len(peer)//2}', f'+PEER={peer}', f'+BAD={bad}'],
                          cwd=path, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, timeout=600)
    if proc.returncode or '\nreleased\n' not in proc.stdout:
        raise ValueError(f'{name}: {proc.stdout}')
    log = proc.stdout.split('released\n')[0] + 'released\n'
    print(path.name, name, log.splitlines(), flush=True)
    pins = (path / 'pins.csv').read_bytes()
    log += f'pins_sha256={rig.digest(pins)}\n'
    return pins, log


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--physical', type=Path, default=os.environ.get('B7_PHYSICAL'))
    args = parser.parse_args()
    if not args.physical:
        parser.error('pass --physical or set B7_PHYSICAL')
    rig.check_inputs()
    args.out.mkdir(parents=True, exist_ok=False)
    version = subprocess.check_output(['iverilog', '-V'], text=True, stderr=subprocess.STDOUT)
    (args.out / 'simulator.txt').write_text(version.splitlines()[0] + '\n')
    with TemporaryDirectory(dir=args.out) as tmp:
        for model in ('rtl', 'gates'):
            path = Path(tmp).resolve() / model
            compile_model(path, args.physical, model == 'gates')
            for name, peer in CASES.items():
                folder = args.out / name
                folder.mkdir(exist_ok=True)
                raw, log = simulate(path, name, peer)
                if model == 'rtl':
                    (folder / 'pins.csv').write_bytes(raw)
                else:
                    rig.require(raw == (folder / 'pins.csv').read_bytes(), name + ' pins differ')
                    rig.require(log == (folder / 'rtl.txt').read_text(), name + ' readbacks differ')
                (folder / f'{model}.txt').write_text(log)
    from .check import replay
    receipt = replay(args.out)
    rig.save(args.out / 'result.json', receipt)


if __name__ == '__main__':
    main()
