"""Two-state Verilator RTL simulation of the original pin bench, including idle."""
import csv
import json
import os
from pathlib import Path
import subprocess

from chip import livechip as normal
from chip.livechip import REPO, MODELS, base, _check, _sha, _write, target, observer

HERE = Path(__file__).resolve().parent


def build(model='rtl'):
    """Check all inputs and compile the same bench and RTL with Verilator."""
    _check(model=='rtl', 'this accelerator is RTL only')
    normal.ensure_models(False)
    sources = [MODELS/n for n in base.RAM] + [REPO/'src'/n for n in base.RTL]
    manifest = REPO/'experiments/build7/qualification-inputs.sha256'
    for line in manifest.read_text().splitlines():
        digest, name = line.split(None, 1)
        _check(_sha(REPO/name) == digest, name)
    for f in [base.LOADER, *sources]:
        _check(_sha(f) == base.FREEZE['files'][f.name], f)
    script = HERE/'compile.sh'
    inputs = {f.name: _sha(f) for f in [base.LOADER, manifest, *sources,
                                        normal.HERE/'bench.sv', script]}
    image = HERE/'obj_dir/fast_sim'
    cache = image.with_suffix('.json')
    if cache.exists() and image.exists():
        if json.loads(cache.read_text()) == {'inputs': inputs, 'verilator': _sha(image)}:
            return image
    with (HERE/'compile.log').open('w') as fp:
        subprocess.run(['/bin/bash', script], cwd=HERE, stdout=fp,
                       stderr=subprocess.STDOUT, check=True)
    _write(cache, {'inputs': inputs, 'verilator': _sha(image)})
    return image


class Chip(normal.Chip):
    """Preserve the existing runtime, command validation and close checks."""
    def __init__(self, folder, first, second, model='rtl'):
        self.folder = folder = Path(folder).resolve()
        _check(folder.is_dir() and not any(folder.iterdir()), 'need empty run directory')
        firmware = [target(first, second), observer()]
        self.frames = (first, second)
        self.seq = self.ns = self.starts = self.tail_ns = 0
        self.closed = False
        self.model = model
        image = build(model)
        for name, words in zip(('target.hex', 'observer.hex'), firmware):
            _check(1 <= len(words) <= 512 and not any(0x4c00 <= w < 0x5000 for w in words), name)
            (folder/name).write_text(''.join(f'{w:04x}\n' for w in words))
        sizes = list(map(len, firmware))
        self.config = dict(model=model, clock_hz=50000000, first=first.hex(),
                           second=second.hex(), words=sizes, routes=['0008','ba90'],
                           compiled=json.loads(image.with_suffix('.json').read_text()),
                           source_sha256={f.name: _sha(f) for f in (
                               REPO/'tools/protocol_program.py', REPO/'tools/hardware_profile.py',
                               normal.HERE/'firmware.py', normal.HERE/'livechip.py')})
        self.config['source_sha256']['fast/livechip.py'] = _sha(HERE/'livechip.py')
        _write(folder/'config.json', self.config)
        self.log = (folder/'sim.log').open('w')
        self.commands = (folder/'commands.jsonl').open('w')
        self.proc = subprocess.Popen([image, f'+SIZE0={sizes[0]}', f'+SIZE1={sizes[1]}'],
            cwd=folder, env=dict(os.environ, TMPDIR=str(folder)), stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self._receive('READY')
        self.pins = (folder/'pins.csv').open()
        self.fields = next(csv.reader([self.pins.readline()]))
        self._read_pins('ready')
