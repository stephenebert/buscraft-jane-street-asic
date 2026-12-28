"""One persistent pair of Build 7 engines, reached through public pins only."""
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
MODELS = HERE / 'build/models'
sys.path.insert(0, str(REPO))
from experiments.build7.blind import run as base
from .firmware import target, observer
sys.path.pop(0)


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + '\n')


def _check(ok, msg):
    if not ok:
        raise ValueError(msg)


def ensure_models(gates):
    """Use the same release inputs as the other Build 7 experiments."""
    files = (*base.RAM, *base.CELLS, base.NET) if gates else base.RAM
    if all((MODELS / name).is_file() for name in files):
        return
    _check('B7_PHYSICAL' in os.environ, 'Set B7_PHYSICAL to Buscraft-physical.zip')
    MODELS.mkdir(mode=0o700, exist_ok=True, parents=True)
    base.extract_models(os.environ['B7_PHYSICAL'], MODELS, gates)


def build(model='rtl'):
    """Compile once per source digest. Return the absolute Icarus image path."""
    _check(model in ('rtl', 'gates'), model)
    ensure_models(model == "gates")
    sources = [MODELS/n for n in base.RAM]
    sources += ([REPO/'src'/n for n in base.RTL] if model == 'rtl'
                else [MODELS/n for n in (*base.CELLS, base.NET)])
    manifest = REPO/'experiments/build7/qualification-inputs.sha256'
    for line in manifest.read_text().splitlines():
        digest, name = line.split(None, 1)
        _check(_sha(REPO/name) == digest, name)
    for f in [base.LOADER, *sources]:
        _check(_sha(f) == base.FREEZE['files'][f.name], f)
    bench = HERE/'bench.sv'
    out = HERE/'build'
    out.mkdir(mode=0o700, exist_ok=True)
    inputs = {f.name: _sha(f) for f in [base.LOADER, manifest, *sources, bench]}
    log = out/(model+'.log')
    cache = out/(model+'.json')
    image = out/(model+'.vvp')
    if cache.exists() and image.exists():
        record = json.loads(cache.read_text())
        if record == {'inputs': inputs, 'vvp': _sha(image)}:
            return image
    with log.open('w') as fp:
        subprocess.run(['iverilog', '-g2012', '-DFUNCTIONAL', '-s', 'pins_tb',
                        '-I', base.LOADER.parent, '-I', REPO/'src', '-o', image,
                        *sources, bench], cwd=out, stdout=fp, stderr=subprocess.STDOUT,
                       env=dict(os.environ, TMPDIR=str(out)), check=True)
    _write(cache, {'inputs': inputs, 'vvp': _sha(image)})
    return image


def _duration(ns):
    _check(type(ns) is int and ns >= 0, 'duration must be nonnegative integer ns')
    ticks = (ns + 10) // 20
    _check(ticks < 2**31, 'duration too large')
    return ticks


class Chip:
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
                               HERE/'firmware.py', HERE/'livechip.py')})
        _write(folder/'config.json', self.config)
        self.log = (folder/'sim.log').open('w')
        self.commands = (folder/'commands.jsonl').open('w')
        self.proc = subprocess.Popen(['vvp', image, f'+SIZE0={sizes[0]}', f'+SIZE1={sizes[1]}'],
            cwd=folder, env=dict(os.environ, TMPDIR=str(folder)), stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self._receive('READY')
        self.pins = (folder/'pins.csv').open()
        self.fields = next(csv.reader([self.pins.readline()]))
        self._read_pins('ready')

    def _receive(self, token):
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError(f'no {token}, inspect {self.folder}/sim.log')
            self.log.write(line)
            self.log.flush()
            if line.split()[:1] == [token]:
                return line.split()[1:]

    def _read_pins(self, until):
        rows = []
        while True:
            raw = self.pins.readline()
            _check(raw, 'short trace')
            row = dict(zip(self.fields, next(csv.reader([raw]))))
            row = {k: v if k == 'event' else int(v) for k,v in row.items()}
            _check(row['seq'] == self.seq, row)
            _check(row['oe'] == (14 | row['oe0']) and not (row['host_low'] & row['oe0']), row)
            _check(row['bus'] == 1 - (row['host_low'] | row['oe0']), row)
            _check(row['po'] == 2*row['qualified'] + 4*row['armed'] + 8*row['repeat_low'], row)
            _check(row['pads'] == (240 | row['po'] | row['bus']) and row['uo'] >> 5 == 1, row)
            rows.append(row)
            if row['event'] == until:
                _check(row['armed'] == row['bus'] == 1 and row['po'] == 4, row)
                return rows

    def _exchange(self, kind, ns):
        _check(not self.closed, 'already closed')
        ticks = _duration(ns)
        if kind == 1:
            _check(ticks >= 5050, 'use a host low of at least 101 us')
        self.seq += 1
        self.proc.stdin.write(f'{kind} {ticks}\n')
        self.proc.stdin.flush()
        seq, end_ns = map(int, self._receive('RESULT'))
        rows = self._read_pins('end')
        _check(seq == self.seq and rows[0]['event'] == 'begin' and rows[0]['ns'] == self.ns
               and rows[-1]['ns'] == end_ns, rows[:1])
        _check(all(a['ns'] <= b['ns'] and a['armed'] in (0,1) for a,b in zip(rows, rows[1:])), 'time')
        markers = [dict(ns=r['ns'], armed=r['armed'], qualified=r['qualified'],
                        repeat_low=r['repeat_low']) for prev,r in zip(rows, rows[1:])
                   if prev['po'] != r['po']]
        rec = dict(seq=seq, kind='request' if kind==1 else 'idle', requested_ns=ns,
                   rounded_ns=ticks*20, begin_ns=self.ns, end_ns=end_ns, markers=markers,
                   armed_begin=rows[0]['armed'], armed_end=rows[-1]['armed'])
        edges = []
        if kind == 1:
            host = [r['ns'] for prev,r in zip(rows, rows[1:]) if prev['host_low'] != r['host_low']]
            release = self.ns + ticks * 20
            _check(host == [self.ns, release], host)
            edges = [r['ns']-release for prev,r in zip(rows, rows[1:]) if prev['oe0'] != r['oe0']]
            _check(len(edges) == 84 and edges[0] == 30010, (len(edges), edges[:2]))
            widths = [b-a for a,b in zip(edges, edges[1:])]
            _check(widths[:2] == [80000,80000] and widths[-1] == 50000, widths)
            _check(widths[2:-1:2] == [50000]*40 and set(widths[3:-1:2]) <= {26000,70000}, widths)
            bits = ''.join('1' if n == 70000 else '0' for n in widths[3:-1:2])
            data = int(bits, 2).to_bytes(5, 'big')
            _check(data == self.frames[min(1, self.starts)], data.hex())
            _check([(m['armed'], m['qualified'], m['repeat_low']) for m in markers]
                    == [(0,0,0), (0,1,int(self.starts>0)), (0,0,0), (1,0,0)], markers)
            _check(self.ns < markers[0]['ns'] < markers[1]['ns'] < release <
                   markers[2]['ns'] < release + edges[0] < release + edges[-1] <
                   markers[3]['ns'] <= end_ns, markers)
            self.starts += 1
            self.tail_ns = end_ns - release - edges[-1]
            rec.update(release_ns=release, edges_ns=edges, frame=data.hex(),
                       last_edge_ns=release+edges[-1], tail_ns=self.tail_ns)
        else:
            _check(end_ns-self.ns == ticks*20 and len(rows)==2 and not markers, rec)
            rec['tail_ns'] = 0
        self.ns = end_ns
        rec['starts'] = self.starts
        self.commands.write(json.dumps(rec)+'\n')
        self.commands.flush()
        return edges

    def request(self, low_ns):
        """Return measured sensor edge times, in ns since host release."""
        return self._exchange(1, low_ns)

    def idle(self, ns):
        """Clock the same DUT with the bus released and require it to remain armed."""
        self._exchange(2, ns)

    def close(self):
        if self.closed:
            return
        self.proc.stdin.write('0 0\n')
        self.proc.stdin.flush()
        self._receive('COMPLETE')
        rows = self._read_pins('close')
        _check(len(rows)==1 and rows[0]['ns']==self.ns, rows)
        self.proc.stdin.close()
        self.log.write(self.proc.stdout.read())
        self.proc.stdout.close()
        _check(self.proc.wait()==0, 'simulator exit')
        self.pins.close()
        self.log.close()
        self.commands.close()
        self.closed = True
        _write(self.folder/'result.json', dict(model=self.model, starts=self.starts,
               commands=self.seq, duration_ns=self.ns, armed_end=True, running_end=[0,1],
               sha256={f.name: _sha(f) for f in sorted(self.folder.iterdir()) if f.is_file()}))
