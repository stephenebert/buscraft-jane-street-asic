#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare retained public I2C pins with the unmodified packaged sigrok decoder."""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.linux_integration.audit import frames as linux_frames
from experiments.robust_trigger.audit import decode as recipe_frames

FIELDS = ('t_ps', 'sda', 'scl', 'event', 'irq_n', 'stimulus_drive', 'output_mask',
          'output_value', 'ui_in', 'uio_in', 'uo_out', 'uio_out', 'uio_oe', 'rst_n', 'ena', 'host')
PERIOD_PS = 1000  # VCD input is 1 ps; official importer downsamples to 1 ns.


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def members(archive):
    with tarfile.open(archive) as tar:
        inventory = {m.name: m for m in tar.getmembers()}
        require(len(inventory) == len(tar.getmembers()), 'duplicate archive members')
        return {name: tar.extractfile(item).read() for name, item in inventory.items()
                if item.isfile() and (name.endswith('observations.json') or
                name.endswith('hardware.json') or '/raw/' in name and name.endswith('.csv'))}


def cases():
    archive = ROOT/'results/short_pulse_linux_evidence.tar.gz'
    linux = members(archive)
    selected = sorted(name for name in linux if name.startswith('matrix/') and name.endswith('/wire/observations.json'))
    require(len(selected) == 20, 'expected twenty Linux observations')
    for name in selected:
        data = linux[name]; item = json.loads(data)
        yield dict(id='linux-'+name.split('/')[1], family='linux', archive=archive.name,
                   member=name, raw_sha256=digest(data), rows=item['pin_rows'], mapping=item['pin_mapping'])
    archive = ROOT/'results/first_use_evidence.tar.gz'
    recipe = members(archive)
    for run in ('original-good', 'one-word-bad'):
        prefix = 'runs/'+run+'/execution/qualification/'
        mapping = json.loads(recipe[prefix+'hardware.json'])['pin_mapping']
        selected = sorted(name for name in recipe if name.startswith(prefix+'raw/') and name.endswith('.csv'))
        require(len(selected) == 120, 'expected 120 recipe traces: '+run)
        for name in selected:
            data = recipe[name]
            rows = [dict(zip(FIELDS, map(int, row))) for row in csv.reader(io.StringIO(data.decode()))]
            require(all(len(row) == len(FIELDS) for row in csv.reader(io.StringIO(data.decode()))), 'CSV column mismatch')
            yield dict(id=run+'-'+Path(name).stem, family='recipe', archive=archive.name,
                       member=name, raw_sha256=digest(data), rows=rows, mapping=mapping)


def projection(rows, mapping):
    require(rows and len(mapping) == 4 and len(set(mapping)) == 4, 'invalid route or empty trace')
    out = []
    for row in rows:
        t = row['t_ps']; sda = row['uio_in'] >> mapping[0] & 1; scl = row['uio_in'] >> mapping[1] & 1
        require(t >= 0 and (not out or t >= out[-1][0]), 'timestamps went backwards')
        require(sda == row['sda'] and scl == row['scl'], 'public port and aliases disagree')
        if not out or (scl, sda) != out[-1][1:]:
            require(not out or t//PERIOD_PS > out[-1][0]//PERIOD_PS, 'bus transitions collide on 1 ns sample grid')
            out.append((t, scl, sda))
    require(out[0][1:] == (1, 1), 'initial I2C bus is not idle')
    return out


def vcd(points, end_ps):
    require(end_ps > points[-1][0], 'missing terminal sample')
    lines = ['$timescale 1ps $end', '$scope module public_pins $end', '$var wire 1 ! SCL $end',
             '$var wire 1 " SDA $end', '$upscope $end', '$enddefinitions $end', '#0', '1!', '1"']
    previous = (1, 1)
    for t, scl, sda in points:
        if (scl, sda) == previous:
            continue
        lines.append('#'+str(t))
        for value, old, symbol in zip((scl, sda), previous, '!"'):
            if value != old:
                lines.append(str(value)+symbol)
        previous = scl, sda
    lines.append('#'+str(end_ps))
    return '\n'.join(lines)+'\n'


def project_events(case):
    rows = case['rows']; family = case['family']
    frames = linux_frames(rows) if family == 'linux' else recipe_frames(rows)
    begin = 'begin' if family == 'linux' else 'begin_ps'
    end = 'end' if family == 'linux' else 'end_ps'
    rise = 'rise' if family == 'linux' else 'rise_ps'
    fall = 'fall' if family == 'linux' else 'fall_ps'
    terminated = 'end_kind' if family == 'linux' else 'terminated_by'
    events = []
    def add(time, kind, value=None):
        events.append(dict(sample=time//PERIOD_PS, kind=kind, value=value))
    for i, frame in enumerate(frames):
        add(frame[begin], 'repeat_start' if i and frames[i-1][terminated] == 'restart' else 'start')
        read = bool(frame['bytes'][0]&1)
        for j, (value, ack) in enumerate(zip(frame['bytes'], frame['acks'])):
            pulses = frame['pulses'][j*9:j*9+9]
            require(len(pulses) == 9, 'missing observed bit')
            for pulse in pulses[:8]:
                add(pulse[rise], 'bit', pulse['sda'])
            add(pulses[0][rise], ('address_' if j == 0 else 'data_')+('read' if read else 'write'),
                value>>1 if j == 0 else value)
            if j == 0:
                add(pulses[7][rise], 'direction', int(read))
            add(pulses[8][rise], 'ack', ack)
        if frame[terminated] == 'stop':
            add(frame[end], 'stop')
    return sorted(events, key=lambda e:(e['sample'], e['kind'])), frames


def external_events(text):
    events = []
    names = {'Start':'start', 'Start repeat':'repeat_start', 'Stop':'stop'}
    for line in text.splitlines():
        match = re.fullmatch(r'(\d+)-(\d+) i2c-1: (.+)', line)
        require(match is not None, 'unrecognized sigrok output: '+line)
        start, finish, name = match.groups()
        start, finish = int(start), int(finish)
        require(finish >= start, 'negative annotation width')
        value = None
        if name in names:
            kind = names[name]; require(start == finish, 'framing annotation has width')
        elif name in ('ACK', 'NACK'):
            kind, value = 'ack', int(name == 'NACK')
        elif name in ('Write', 'Read'):
            kind, value = 'direction', int(name == 'Read')
        elif name in ('0', '1'):
            kind, value = 'bit', int(name)
        else:
            label = re.fullmatch(r'(Address|Data) (read|write): ([0-9A-F]{2})', name)
            require(label is not None, 'unrecognized annotation or decoder warning: '+name)
            kind = label[1].lower()+'_'+label[2]; value = int(label[3], 16)
        events.append(dict(sample=start, kind=kind, value=value))
    return sorted(events, key=lambda e:(e['sample'],e['kind']))


def differences(expected, actual):
    # Keep both complete records; this list locates every different event.
    return [dict(index=i, expected=expected[i] if i<len(expected) else None,
                 actual=actual[i] if i<len(actual) else None)
            for i in range(max(len(expected),len(actual)))
            if i>=len(expected) or i>=len(actual) or expected[i] != actual[i]]


def decode(points, end_ps, expected, directory):
    directory.mkdir(parents=True)
    signal = directory/'public-pins.vcd'; signal.write_text(vcd(points, end_ps))
    command = ['sigrok-cli', '-i', str(signal), '-I', 'vcd:downsample=1000:skip=0:compress=0',
               '-P', 'i2c:scl=SCL:sda=SDA:address_format=shifted', '-A', 'i2c', '--protocol-decoder-samplenum']
    result = subprocess.run(command, capture_output=True, text=True, timeout=60)
    (directory/'sigrok.txt').write_text(result.stdout)
    (directory/'sigrok.stderr').write_text(result.stderr)
    save(directory/'command.json', dict(argv=command, exit_code=result.returncode))
    require(result.returncode == 0, 'sigrok runtime failed: '+result.stderr)
    actual = external_events(result.stdout)
    delta = differences(expected, actual)
    save(directory/'comparison.json', dict(expected=expected, actual=actual, differences=delta))
    return dict(agreed=not delta, events=len(expected), external_events=len(actual), differences=len(delta),
                vcd_sha256=digest(signal.read_bytes()), sigrok_sha256=digest(result.stdout.encode()))


def changed_bit(points, rise_ps, fall_ps):
    begin, end = rise_ps-PERIOD_PS, fall_ps+PERIOD_PS
    def state(t):
        return next((scl,sda) for p,scl,sda in reversed(points) if p<=t)
    require(state(begin)[0] == 0 and state(end)[0] == 0, 'control changes SDA only while clock low')
    timeline = sorted(set([p[0] for p in points]+[begin,end]))
    return [(t, state(t)[0], state(t)[1]^int(begin <= t < end)) for t in timeline]


def runtime(directory):
    pkg = subprocess.check_output(['dpkg-query','-W','-f=${Package} ${Version} ${Architecture}\n'], text=True)
    (directory/'packages.txt').write_text(pkg)
    (directory/'sigrok-version.txt').write_bytes(subprocess.check_output(['sigrok-cli','--version']))
    paths = ['/usr/bin/sigrok-cli', '/usr/share/libsigrokdecode/decoders/i2c/pd.py',
             '/usr/share/libsigrokdecode/decoders/i2c/__init__.py']
    paths += [str(p) for root in (Path('/usr/lib/aarch64-linux-gnu'),Path('/usr/lib/x86_64-linux-gnu'))
              for p in root.glob('libsigrok*.so.*') if not p.is_symlink()]
    hashes = {path:digest(Path(path).read_bytes()) for path in paths}
    save(directory/'runtime-hashes.json',hashes)
    for pkg_name in ('sigrok-cli','libsigrokdecode4','libsigrok4'):
        (directory/(pkg_name+'-copyright.txt')).write_bytes(Path('/usr/share/doc/'+pkg_name+'/copyright').read_bytes())
    return hashes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(); output = args.output
    require(not output.exists(), 'use a new output directory')
    output.mkdir(parents=True)
    plan = ROOT/'experiments/independent_i2c_decoder/plan.json'
    save(output/'pre-execution.json', dict(plan_sha256=digest(plan.read_bytes()), sample_period_ps=PERIOD_PS,
        source_sha256={str(p.relative_to(ROOT)):digest(p.read_bytes()) for p in (
            Path(__file__), plan, ROOT/'experiments/linux_integration/audit.py',ROOT/'experiments/robust_trigger/audit.py')}))
    (output/'plan.json').write_bytes(plan.read_bytes())
    runtime_hashes = runtime(output)
    corpus = list(cases())
    selected = [next(c for c in corpus if c['id'].startswith(prefix)) for prefix in
                ('linux-old-delay_0010us_pulse_0050us', 'original-good-lifetime-full_target', 'one-word-bad-lifetime-full_target')]
    results = []
    for case in selected + [c for c in corpus if c not in selected]:
        expected, frames = project_events(case)
        points = projection(case['rows'],case['mapping'])
        result = decode(points, case['rows'][-1]['t_ps']+PERIOD_PS, expected, output/'cases'/case['id'])
        result.update({k:case[k] for k in ('id','family','archive','member','raw_sha256','mapping')})
        result.update(frames=len(frames), max_timestamp_rounding_ps=max(p[0]%PERIOD_PS for p in points))
        results.append(result)
        print(json.dumps(dict(id=case['id'],agreed=result['agreed'])), flush=True)
        if len(results) == 3:
            save(output/'pilot.json', results)
    control_case=selected[1]; expected, frames=project_events(control_case)
    points=projection(control_case['rows'],control_case['mapping']); stop=control_case['rows'][-1]['t_ps']+PERIOD_PS
    controls=[]
    for name,pulse in [('data-bit',frames[0]['pulses'][9]),('ack-bit',frames[0]['pulses'][8])]:
        changed=changed_bit(points,pulse['rise_ps'],pulse['fall_ps'])
        result=decode(changed,stop,expected,output/'controls'/name)
        controls.append(dict(id=name,detected=not result['agreed'],**result))
    cutoff=frames[0]['pulses'][12]['rise_ps']+PERIOD_PS
    result=decode([p for p in points if p[0]<cutoff],cutoff,expected,output/'controls'/'truncated')
    controls.append(dict(id='truncated',detected=not result['agreed'],**result))
    summary=dict(schema='independent-i2c-decoder-review-v1',status='passed' if all(r['agreed'] for r in results) and all(c['detected'] for c in controls) else 'disagreed',
        cases=len(results), matched=sum(r['agreed'] for r in results), frames=sum(r['frames'] for r in results), events=sum(r['events'] for r in results),
        sample_period_ps=PERIOD_PS, sample_grid='floor(original picosecond timestamp / 1000); all SDA/SCL transitions retained with no collisions',
        archives={name:digest((ROOT/'results'/name).read_bytes()) for name in sorted({r['archive'] for r in results})},
        runtime_hashes=runtime_hashes, controls=controls, results=results,
        limits=json.loads(plan.read_text())['limits'])
    save(output/'summary.json',summary)
    print(json.dumps({k:v for k,v in summary.items() if k not in ('results','runtime_hashes','controls')}))
    return 0 if summary['status']=='passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
