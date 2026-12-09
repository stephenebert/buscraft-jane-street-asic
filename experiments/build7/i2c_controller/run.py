# SPDX-License-Identifier: Apache-2.0
"""Regenerate all controller observations from the frozen qualification inputs."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
from ..blind import run as rig
from .firmware import assemble

HERE = Path(__file__).resolve().parent
# Image, target NACK ordinal (0 = normal), stretch first returned bit, alternate register contents.
CASES = {
    'write': ('write', 0, 0, 0),
    'read': ('read', 0, 0, 0),
    'combined': ('combined', 0, 0, 0),
    'stretched': ('combined', 0, 1, 0),
    'alternate': ('combined', 0, 0, 1),
    'nack_address': ('read', 1, 0, 0),
    'nack_data': ('write', 2, 0, 0),
    'nack_restart': ('combined', 3, 0, 0),
}


def image_for(case):
    return ''.join(f'{w:04x}\n' for w in assemble(CASES[case][0])).encode()


def setup(folder, physical, gates):
    folder.mkdir()
    rig.extract_models(physical, folder, gates)
    sources = [folder / f for f in rig.RAM]
    sources += ([folder / f for f in (*rig.CELLS, rig.NET)] if gates else
                [rig.ROOT / 'src' / f for f in rig.RTL])
    subprocess.run(['iverilog', '-g2012', '-DFUNCTIONAL', '-s', 'peer_tb',
                    '-I', rig.LOADER.parent, '-I', rig.ROOT / 'src', '-o', 'trial.vvp',
                    *sources, HERE / 'peer_tb.sv'], cwd=folder, check=True)


def simulate(folder, trial):
    case = 'combined' if trial.startswith('phase') else trial
    response = int(trial[5:]) if trial.startswith('phase') else 403
    work = folder / trial
    work.mkdir()
    image = image_for(case)
    (work / 'image.hex').write_bytes(image)
    size = len(image.splitlines())
    _, nack, stretch, alt = CASES[case]
    with (work / 'simulation.log').open('w') as log:
        subprocess.run(['vvp', folder / 'trial.vvp', f'+SIZE={size}', f'+NACK={nack}',
                        f'+STRETCH={stretch}', f'+ALT={alt}', f'+RESPONSE={response}'], cwd=work, stdout=log,
                       stderr=subprocess.STDOUT, check=True, timeout=600)
    rig.require(f'verified_words={size} arms=1 engine=0' in (work / 'simulation.log').read_text(),
                'program readback')
    print(folder.name, trial, size, 'words', flush=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--physical', type=Path, default=os.environ.get('B7_PHYSICAL'))
    cli.add_argument('--out', type=Path, required=True, help='new scratch directory')
    cli.add_argument('--jobs', type=int, default=2)
    args = cli.parse_args()
    if not args.physical:
        cli.error('supply --physical or set B7_PHYSICAL')
    rig.check_inputs()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    for model in ('rtl', 'gates'):
        folder = out / model
        setup(folder, args.physical, model == 'gates')
        with ThreadPoolExecutor(args.jobs) as pool:
            list(pool.map(lambda name: simulate(folder, name), [*CASES, 'phase397', 'phase400']))
    from .check import collect
    collect(out)


if __name__ == '__main__':
    main()
