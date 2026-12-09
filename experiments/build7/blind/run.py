# SPDX-License-Identifier: Apache-2.0
"""Rebuild and decode one single-engine trial on the two frozen implementations."""
import argparse
import csv
from hashlib import sha256
from importlib import import_module
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
from zipfile import ZipFile

from .draw import draw

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FREEZE = json.loads((HERE / 'freeze.json').read_text())
RTL = ('flex_core.v', 'flex_loader.v', 'shared_sram.v', 'flex_top_6.v')
RAM = ('RM_IHPSG13_1P_core_behavioral_bm_bist.v', 'RM_IHPSG13_1P_512x16_c2_bm_bist.v')
CELLS = ('sg13cmos5l_udp.v', 'sg13cmos5l_stdcell.v')
NET = 'tt_um_stephen_ebert_flex6.nl.v'
LOADER = ROOT / 'experiments/hx711_timing/loader_tasks.vh'


def require(ok, what):
    if not ok:
        raise ValueError(what)


def digest(data):
    return sha256(data).hexdigest()


def save(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + '\n')


def registered():
    data = json.loads((HERE / 'beacon.json').read_text())
    result = draw([r['response'] for r in data['responses']])
    require(result == data['draw'], 'beacon draw')
    return result


def check_inputs():
    for path in [LOADER, ROOT / 'tools/protocol_program.py', ROOT / 'tools/hardware_profile.py']:
        require(digest(path.read_bytes()) == FREEZE['files'][path.name], path.name)
    manifest = (HERE.parent / 'qualification-inputs.sha256').read_text().splitlines()
    require(len(manifest) == 18, 'input count')
    for line in manifest:
        sha, path = line.split(None, 1)
        require(digest((ROOT / path).read_bytes()) == sha, path)
    for name in RTL:
        require(digest((ROOT / 'src' / name).read_bytes()) == FREEZE['files'][name], name)


def extract_models(archive, folder, gates):
    with ZipFile(archive) as kit:
        raw = kit.read('build7-qualification.zip')
    require(digest(raw) == FREEZE['qualification_zip'], 'hosted archive')
    with ZipFile(BytesIO(raw)) as z:
        sources = list(RAM) + (list(CELLS) + [NET] if gates else [])
        for name in sources:
            data = z.read(('final/nl/' if name == NET else 'models/') + name)
            require(digest(data) == FREEZE['files'][name], name)
            (folder / name).write_bytes(data)


def stimulus_text(events):
    require(events and events[0][0] == 0 and len(events) > 1, 'missing first or final row')
    last = -1
    for t, host, drive in events:
        require(last < t and t % 20 != 10 and 0 <= host <= 255 and 0 <= drive <= 255,
                f'invalid peer event {t} ns')
        last = t
    return ''.join(f'{t} {h:02x} {d:02x}\n' for t, h, d in events)


def capture(path, events):
    with path.open() as f:
        reader = csv.reader(f)
        require(next(reader) == ['ns', 'host', 'drive', 'pads', 'oe'], 'trace header')
        rows = [(int(t), *(int(field, 16) for field in fields)) for t, *fields in reader]
    require(rows[0][0] == 0 and rows[-1][0] == events[-1][0], 'capture bounds')
    actual = []
    last = -1
    for t, h, d, pads, oe in rows:
        require(t >= last and not (oe & d) and not ((h ^ pads) & ~oe) and not (oe & 0xf0),
                f'invalid public pin record at {t} ns')
        if not actual or actual[-1][1:] != (h, d):
            actual.append((t, h, d))
        last = t
    expected = [(t,h,d) for i,(t,h,d) in enumerate(events)
                if i == 0 or events[i-1][1:] != (h,d)]
    require(actual == expected, 'peer stimulus changed')
    return rows


def inputs(role, seed, alternate):
    """Only the test peer changes in the supplementary run, never the assembler seed."""
    peer = import_module(f'{__package__}.{role}.peer')
    values = seed
    if alternate and role != 'sent':
        values = seed[:1] + seed[5:7] + seed[3:]
    events = [tuple(e) for e in peer.stimulus(values)]
    if alternate and role == 'sent':
        # Invert SELECT until the stop request. The physical code image remains identical.
        events = [(t, h ^ 2 if i < 4 else h, d) for i, (t, h, d) in enumerate(events)]
    return events, values


def decode(role, rows, seed, alternate=False):
    decoder = import_module(f'{__package__}.{role}.decoder')
    options = {'swapped': True} if alternate and role == 'sent' else {}
    result = decoder.check(rows, seed, **options)
    changed = decoder.corrupt(rows.copy())
    require(changed != rows and len(changed) == len(rows), 'no pin mutation')
    try:
        decoder.check(changed, seed, **options)
    except (ValueError, AssertionError) as exc:
        return {'observations': result, 'rows': len(rows), 'mutation_rejected': str(exc) or type(exc).__name__}
    raise ValueError('accepted an altered trace')


def simulate(folder, gates, size):
    sources = [folder / f for f in RAM]
    sources += ([folder / f for f in (*CELLS, NET)] if gates else [ROOT / 'src' / f for f in RTL])
    cmd = ['iverilog', '-g2012', '-DFUNCTIONAL', '-s', 'pins_tb', '-I', LOADER.parent,
           '-I', ROOT / 'src', '-o', 'trial.vvp', *sources, HERE / 'pins_tb.sv']
    subprocess.run(cmd, cwd=folder, check=True)
    with (folder / 'simulation.log').open('w') as log:
        proc = subprocess.run(['vvp', 'trial.vvp', f'+SIZE={size}'], cwd=folder, stdout=log,
                              stderr=subprocess.STDOUT, timeout=600)
    report = (folder / 'simulation.log').read_text()
    print(report, flush=True)
    require(proc.returncode == 0 and f'verified_words={size} arms=1 engine=0' in report, 'simulation')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('role', choices=registered()['selected'])
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--physical', type=Path, default=os.environ.get('B7_PHYSICAL'))
    parser.add_argument('--gates', action='store_true', help='run both models and compare every event')
    parser.add_argument('--alternate', action='store_true', help='supplemental test with different inputs and unchanged firmware')
    args = parser.parse_args()
    if not args.physical:
        parser.error('pass --physical Buscraft-physical.zip or set B7_PHYSICAL')
    require(__debug__, 'run without -O')
    check_inputs()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    seed = bytes.fromhex(registered()['randomness'])
    role = args.role
    fw = import_module(f'{__package__}.{role}.firmware')
    words = fw.assemble(seed)
    require(1 <= len(words) <= 512, 'word count')
    image = ''.join(f'{word:04x}\n' for word in words)
    events, values = inputs(role, seed, args.alternate)
    text = stimulus_text(events)
    result = {'role': role, 'alternate': args.alternate, 'words': len(words), 'clock_hz': 50000000, 'sdf': False,
              'image_sha256': digest(image.encode()), 'peer_sha256': digest(text.encode()),
              'simulator': subprocess.check_output(['iverilog','-V'], text=True, stderr=subprocess.STDOUT).splitlines()[0]}
    print(role, len(words), 'words,', len(events), 'stimuli,', events[-1][0], 'ns', flush=True)
    for model in (['rtl', 'gates'] if args.gates else ['rtl']):
        folder = out / model
        folder.mkdir()
        (folder / 'image.hex').write_text(image)
        (folder / 'host.txt').write_text(text)
        extract_models(args.physical, folder, model == 'gates')
        simulate(folder, model == 'gates', len(words))
        pins = folder / 'pins.csv'
        result[model] = decode(role, capture(pins, events), values, args.alternate)
        result[model]['pins_sha256'] = digest(pins.read_bytes())
        if model == 'gates':
            require(pins.read_bytes() == (out / 'rtl/pins.csv').read_bytes(), 'raw pin traces differ')
            require(result['rtl'] == result['gates'], 'different decoded results')
            result['netlist_sha256'] = FREEZE['netlist']
        save(out / 'result.json', result)
        print(model, result[model], flush=True)


if __name__ == '__main__':
    main()
