# SPDX-License-Identifier: Apache-2.0
"""Replay saved controller captures offline or compare a fresh simulation."""
import argparse
import json
from pathlib import Path

from ..blind import run as rig
from .decode import EXPECTED, check, parse, require
from .run import CASES, HERE, image_for

RESULTS = rig.ROOT / 'results/build7/i2c_controller'


def mutations(case, rows, loader):
    """Change actual physical observations, before consulting any saved hash."""
    rejected = {}
    def reject(name, altered, reports=loader):
        try:
            check(case, altered, reports)
        except ValueError as error:
            rejected[name] = str(error)
        else:
            raise ValueError(f'{case}: accepted {name}')

    rises = [i for i in range(1, len(rows)) if (rows[i].pads & 2) and not (rows[i-1].pads & 2)]
    # First address bit is high. Drive SDA low throughout that high phase,
    # preserving a valid wired-AND relationship throughout.
    changed = rows.copy()
    i = rises[0]
    for j in (i-1, i, i+1):
        r = rows[j]
        changed[j] = r._replace(pads=r.pads & ~1, oe=r.oe | 1)
    reject('address_bit', changed)
    changed = rows.copy()
    changed[i] = rows[i]._replace(ns=rows[i].ns+2000)
    reject('short_high', changed)
    if not case.startswith('nack_'):
        changed = rows.copy()
        i = rises[8]
        r = rows[i]
        changed[i] = r._replace(drive=0, host=255, oe=1)
        reject('controller_fakes_target_ack', changed)
        reports = loader.copy()
        t, op, uo = reports[1]
        reports[1] = (t, op, uo ^ 2)
        reject('rx_bit', rows, reports)
    if case == 'stretched':
        changed = [r._replace(drive=r.drive & ~2, host=r.host | 2,
                              pads=r.pads | (2 & ~r.oe)) for r in rows]
        reject('remove_stretch', changed)
    if case == 'nack_restart':
        # Erase STOP and its setup edges, retaining the accepted NACK and fault.
        reject('missing_abort_stop', rows[:rises[-2]+1] + rows[-2:])
    return rejected


def evaluate(case, pins, loader):
    rows, report = parse(pins.decode(), loader.decode())
    image = image_for(case)
    return dict(image=CASES[case][0], words=len(image.splitlines()), image_sha256=rig.digest(image),
                pins_sha256=rig.digest(pins), loader_sha256=rig.digest(loader),
                observations=check(case, rows, report), rejected=mutations(case, rows, report))


def phase_probe(root, fresh):
    """Keep separate captures when the peer changes SDA on a sampling edge."""
    folder = root / 'phase'
    if fresh:
        folder.mkdir(exist_ok=True)
    record = {}
    for phase in (397, 400, 403):
        captures = {}
        info = {}
        for model in ('rtl', 'gates'):
            if phase == 403:
                pins = (root / 'combined.csv').read_bytes()
                loader = (root / 'combined.loader.csv').read_bytes()
            else:
                prefix = folder / f'{phase}-{model}'
                if fresh:
                    trial = root / model / f'phase{phase}'
                    verify_run(trial, 'combined')
                    prefix.with_suffix('.csv').write_bytes((trial / 'pins.csv').read_bytes())
                    prefix.with_suffix('.loader.csv').write_bytes((trial / 'loader.csv').read_bytes())
                pins = prefix.with_suffix('.csv').read_bytes()
                loader = prefix.with_suffix('.loader.csv').read_bytes()
            rows, reports = parse(pins.decode(), loader.decode())
            observed = check('combined', rows, reports)
            # Verify the phase at the peer's SDA release after the pointer ACK.
            start = observed['starts_ns'][1]
            release = max(i for i, r in enumerate(rows) if r.ns < start and r.drive & 1)
            require(rows[release].oe == 2 and rows[release+1].ns - rows[release].ns == phase,
                    'phase fixture')
            captures[model] = (rows, reports)
            info[model] = dict(pins_sha256=rig.digest(pins), loader_sha256=rig.digest(loader),
                               repeated_start_ns=start, stop_ns=observed['stop_ns'], rx=observed['rx'])
        rtl, host = captures['rtl']
        gates, other = captures['gates']
        require([r[1:] for r in rtl] == [r[1:] for r in gates] and host == other,
                'phase probe diverged in logic or readback')
        delta = [a.ns-b.ns for a, b in zip(rtl, gates)]
        require(max(map(abs, delta)) <= (20 if phase == 400 else 0), 'phase skew')
        info.update(different_rows=sum(d != 0 for d in delta), max_skew_ns=max(map(abs, delta)),
                    identical=rtl == gates)
        record[str(phase)] = info
    return record


def verify_run(folder, case):
    image = image_for(case)
    require((folder / 'image.hex').read_bytes() == image, 'loaded image')
    size = len(image.splitlines())
    log = (folder / 'simulation.log').read_text()
    require(f'verified_words={size} arms=1 engine=0' in log and 'FATAL' not in log, 'readback')


def evaluate_all(root, fresh=False):
    rig.check_inputs()
    require(set(CASES) == set(EXPECTED), 'case manifest')
    records = {}
    for case in CASES:
        if fresh:
            folder = root / 'rtl' / case
            pins = (folder / 'pins.csv').read_bytes()
            loader = (folder / 'loader.csv').read_bytes()
            for model in ('rtl', 'gates'):
                d = root / model / case
                require((d / 'pins.csv').read_bytes() == pins and (d / 'loader.csv').read_bytes() == loader,
                        f'{case}: model mismatch')
                verify_run(d, case)
            (root / f'{case}.csv').write_bytes(pins)
            (root / f'{case}.loader.csv').write_bytes(loader)
        else:
            pins = (root / f'{case}.csv').read_bytes()
            loader = (root / f'{case}.loader.csv').read_bytes()
        records[case] = evaluate(case, pins, loader)
        print(case, records[case]['words'], 'words', records[case]['observations']['wire'],
              records[case]['observations']['terminal'])
    return dict(clock_hz=50000000, sdf=False, models=['rtl', 'gates'], nominal_captures_identical=True,
                combined_phase_probe=phase_probe(root, fresh),
                netlist_sha256=rig.FREEZE['netlist'], qualification_sha256=rig.FREEZE['qualification_zip'],
                peer_sha256=rig.digest((HERE / 'peer_tb.sv').read_bytes()), cases=records)


def collect(root):
    rig.save(root / 'result.json', evaluate_all(root, True))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--results', type=Path, default=RESULTS)
    root = cli.parse_args().results
    result = evaluate_all(root)
    require(result == json.loads((root / 'result.json').read_text()), 'record mismatch')
    for ns, probe in result['combined_phase_probe'].items():
        print(ns, 'ns peer response, max model skew', probe['max_skew_ns'], 'ns')
    print(len(CASES), 'captures checked,',
          sum(len(c['rejected']) for c in result['cases'].values()), 'mutations rejected')


if __name__ == '__main__':
    main()
