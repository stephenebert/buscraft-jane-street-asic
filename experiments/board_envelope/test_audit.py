#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Copied-evidence challenges for the revision-2 board-envelope observer.

No simulation is rerun and the original evidence is never edited. Corruptions
include consistent pin aliases, so a superficial field-consistency check alone
cannot reject every control.
"""
import argparse
import copy
import csv
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.board_envelope.audit_v2 import FIELDS, EvidenceError, audit, audit_case, decode


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def rows_from(path):
    with path.open() as stream:
        return [dict(zip(FIELDS, map(int, row))) for row in csv.reader(stream)]


def move_event(rows, event_time, gpio_delay):
    result = copy.deepcopy(rows)
    if event_time is not None:
        for t in (event_time, event_time + gpio_delay):
            if not any(r['t_ps'] == t for r in result):
                before = max((r for r in result if r['t_ps'] < t), key=lambda r: r['t_ps'])
                result.append(dict(before, t_ps=t))
        result.sort(key=lambda r: r['t_ps'])
    for row in result:
        level = int(event_time is not None and row['t_ps'] >= event_time)
        row['event'] = level
        row['gpio_recognized'] = int(event_time is not None and row['t_ps'] >= event_time + gpio_delay)
        row['uio_out'] = (row['uio_out'] & ~64) | (level << 6)
        row['uio_in'] = (row['uio_in'] & ~64) | (level << 6)
    return result


def run(directory):
    directory = directory.resolve()
    baseline = audit(directory)
    assert baseline['status'] == 'passed', 'Need a valid baseline before auditor challenges'
    plan = json.loads((directory/'source/experiments/board_envelope/plan.json').read_text())
    specs = json.loads((directory/'stimuli.json').read_text())
    spec = next(s for s in specs if s['id'] == 'target-p0')
    profile = next(p for p in plan['profiles'] if p['id'] == 'nominal')
    raw = directory/'nominal-rtl/raw/target-p0.csv'
    rows = rows_from(raw)
    expected = audit_case(rows, spec, profile, plan)
    assert expected['functional_status'] == expected['electrical_status'] == 'passed'
    cases = []

    def rejected(label, changed, structural=False):
        try:
            audit_case(changed, spec, profile, plan)
        except ValueError as error:
            if structural:
                assert isinstance(error, EvidenceError), 'Structural corruption was not distinguished'
            cases.append(dict(id=label, rejected=True, evidence_invalid=isinstance(error, EvidenceError),
                              reason=str(error)))
        else:
            raise AssertionError('Corruption accepted: '+label)

    changed = copy.deepcopy(rows)
    changed[len(changed)//2]['uio_in'] ^= 16
    rejected('input_alias_mismatch', changed, structural=True)
    changed = copy.deepcopy(rows)
    changed[len(changed)//2]['uo_out'] |= 64
    rejected('hidden_public_fault', changed, structural=True)
    rejected('missing_terminal_observation', rows[:-1], structural=True)
    rejected('coherent_missing_event', move_event(rows, None, 0))
    mcp = [dict(t_ps=r['t_ps'], sda=r['sda_mcp'], scl=r['scl_mcp']) for r in rows]
    pulses = decode(mcp)[-1]['pulses']
    delay = profile['output_ps'] + plan['mcp_gpio_delay_ps']
    rejected('coherent_event_one_bit_early', move_event(rows, pulses[19]['fall_ps'] + 50_000, delay))
    rejected('coherent_event_one_bit_late', move_event(rows, pulses[21]['fall_ps'] + 50_000, delay))
    changed = copy.deepcopy(rows)
    changed[-2]['host'] ^= 1
    rejected('post_arm_host_mutation', changed, structural=True)

    # Corrupt BOTH RTL/routed copies identically: pairwise equality cannot be
    # the reason for rejecting malformed negative-control evidence.
    with tempfile.TemporaryDirectory(prefix='board-envelope-observer-control-') as temp:
        packet = Path(temp)/directory.name
        shutil.copytree(directory, packet, ignore=shutil.ignore_patterns('sim.vvp', '*-auditor-source'))
        for implementation in ('rtl', 'routed'):
            path = packet/('over_capacitance-'+implementation)/'raw/target-p0.csv'
            bad = rows_from(path)
            bad[len(bad)//2]['uio_in'] ^= 16
            with path.open('w', newline='') as stream:
                csv.writer(stream, lineterminator='\n').writerows([[r[n] for n in FIELDS] for r in bad])
        result = audit(packet)
        matching = [c for c in result['cases'] if c['id'] == 'target-p0' and c['profile'] == 'over_capacitance']
        assert result['status'] == 'failed' and result['rtl_routed_traces_identical'] is True
        assert len(matching) == 2 and all(c['evidence_status'] == 'invalid' and not c['expectation_met'] for c in matching)
        cases.append(dict(id='malformed_negative_cannot_satisfy_rejection', rejected=True,
                          evidence_invalid=True, both_implementations_corrupted_identically=True,
                          reason=matching[0]['error']))
    return dict(schema='board-envelope-observer-controls-v1', status='passed', baseline_cases=baseline['cases_executed'],
                baseline_raw_sha256=sha(raw), controls=cases, controls_rejected=len(cases),
                source_sha256={str(Path(__file__).relative_to(ROOT)): sha(__file__),
                               'experiments/board_envelope/audit_v2.py': sha(ROOT/'experiments/board_envelope/audit_v2.py')},
                limitation='Copied-evidence observer controls; no additional DUT or physical executions.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise ValueError('refusing to overwrite control result')
    result = run(args.directory)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True)+'\n')
    print(json.dumps(dict(status=result['status'], controls_rejected=result['controls_rejected'])))


if __name__ == '__main__':
    main()
