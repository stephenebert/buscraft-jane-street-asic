# SPDX-License-Identifier: Apache-2.0
"""Score saved pin captures or generate new ones on both frozen models."""
import argparse
from importlib import import_module
import json
import os
from pathlib import Path

from ..blind import run as rig
from ..blind.run import require, digest, save
from . import draw, peer, grade

RESULTS = rig.ROOT / 'results/build7/reactive'


def registration():
    rig.check_inputs()
    for row in (draw.HERE/'registered.sha256').read_text().splitlines():
        expected, path = row.split(None, 1)
        source = draw.HERE/'isa-at-draw.md.txt' if path == 'docs/isa.md' else rig.ROOT/path
        require(digest(source.read_bytes()) == expected, path)
    first, second = [json.loads((draw.HERE/(name+'.json')).read_text())
                     for name in ('draw', 'inputs')]
    require(first['responses'][0]['round'] < second['responses'][0]['round']
            and first['utc'] < second['activity']['timestamp'], 'registration order')


def image_for(role):
    module = import_module(f'{__package__}.{role}')
    words = list(module.assemble())
    require(1 <= len(words) <= 512 and all(type(x) is int and 0 <= x <= 65535
                                          for x in words), 'image')
    image = ''.join(f'{w:04x}\n' for w in words)
    record = dict(words=len(words), image_sha256=digest(image.encode()),
                  source_sha256=digest(Path(module.__file__).read_bytes()))
    require(record == json.loads((draw.HERE/'handins.json').read_text())[role], 'first hand-in')
    return image, record


def evaluate(role, seeds, root, generate=False, physical=None):
    image, record = image_for(role)
    record.update(role=role, sessions=[], clock_hz=50000000, sdf=False,
                  netlist_sha256=rig.FREEZE['files'][rig.NET])
    for i, seed in enumerate(seeds):
        q = peer.scenario(role, seed)
        host = rig.stimulus_text(q.events)
        case = dict(session=i, questions=q.labels, peer_sha256=digest(host.encode()))
        traces = []
        for model in ('rtl', 'gates'):
            folder = root / role / str(i) / model
            if generate:
                folder.mkdir(parents=True, exist_ok=False)
                (folder/'image.hex').write_text(image)
                (folder/'host.txt').write_text(host)
                rig.extract_models(physical, folder, model == 'gates')
                try:
                    rig.simulate(folder, model == 'gates', record['words'])
                except ValueError:
                    # Keep the first aborted simulation, including the partial trace.
                    print('Failed simulation', folder, flush=True)
            log = (folder/'simulation.log').read_text()
            path = folder/'pins.csv'
            info = dict(trace_sha256=digest(path.read_bytes()))
            case[model] = info
            try:
                require(f"verified_words={record['words']} arms=1 engine=0" in log
                        and 'FATAL' not in log, 'simulator aborted')
                rows = rig.capture(path, q.events)
                info.update(grade.score(q, rows))
                traces.append(rows)
            except (ValueError, IndexError) as error:
                info['error'] = str(error)
        case['pass'] = len(traces) == 2 and traces[0] == traces[1]
        record['sessions'].append(case)
    record['pass'] = all(s['pass'] for s in record['sessions'])
    if generate:
        save(root/role/'result.json', record)
    else:
        require(record == json.loads((root/role/'result.json').read_text()), 'result mismatch')
    print(role, record['words'], 'words', 'PASS' if record['pass'] else 'FAIL',
          [s['rtl'].get('events', s['rtl'].get('error')) for s in record['sessions']])
    return record['pass']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pairing', action='store_true', help='authenticate both drand signatures')
    parser.add_argument('--role', choices=draw.ROLES)
    parser.add_argument('--simulate', type=Path, help='fresh output directory for simulation')
    parser.add_argument('--physical', type=Path, default=os.environ.get('B7_PHYSICAL'))
    args = parser.parse_args()
    registration()
    roles = draw.selection(args.pairing)
    seeds = draw.trials(args.pairing)
    print('BLS signatures verified' if args.pairing else 'SKIP BLS authentication (use --pairing)')
    if args.role:
        require(args.role in roles, 'role was not drawn')
        roles = [args.role]
    if args.simulate and not args.physical:
        parser.error('--simulate requires --physical or B7_PHYSICAL')
    root = args.simulate.resolve() if args.simulate else RESULTS
    outcomes = [evaluate(role, seeds, root, bool(args.simulate), args.physical) for role in roles]
    print(sum(outcomes), 'of', len(roles), 'roles passed on the first submission')
    if not all(outcomes):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
