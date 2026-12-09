#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Audit a frozen execution directory; retain failed comparator outcomes."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from experiments.stalled_host.audit import audit,controls


def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def examine(folder,negative_controls=False):
    folder=Path(folder)
    declaration=json.loads((folder/'declaration.json').read_text())
    assert all(sha(folder/n)==d for n,d in declaration['frozen_inputs'].items()), 'frozen input changed'
    finish=json.loads((folder/'finish.json').read_text())
    assert finish['frozen_inputs_unchanged'] and finish['baseline_and_prior_evidence_unchanged']
    specs=json.loads((folder/'matrix.json').read_text())
    runs=json.loads((folder/'executions.json').read_text())
    assert len(specs)==declaration['expected_runs'] and len(set(s['id'] for s in specs))==len(specs)
    assert sorted(r['id'] for r in runs)==sorted(s['id'] for s in specs)
    records={r['id']:r for r in runs}
    rows=[]
    for spec in specs:
        if spec['isolated']:continue
        case=folder/spec['id'];reference=folder/spec['arm']/'isolated'
        assert json.loads((case/'contract.json').read_text())==spec
        if records[spec['id']]['returncode'] or records[spec['arm']+'/isolated']['returncode']:
            report=dict(status='failed',failures=['simulation or isolated reference did not complete'])
        else:
            report=audit(case/'trace.csv',reference/'trace.csv',case/'events.csv',spec)
            if negative_controls and report['status']=='passed':
                report['controls']=controls(case/'trace.csv',reference/'trace.csv',case/'events.csv',spec)
                assert report['controls']['passed'], 'observer accepted corrupted evidence'
        rows.append(dict(id=spec['id'],arm=spec['arm'],case=spec['case'],report=report))
    arms={}
    for arm in sorted({r['arm'] for r in rows}):
        selected=[r for r in rows if r['arm']==arm]
        fw=json.loads((folder/arm/'firmware.json').read_text())
        arms[arm]=dict(passed=sum(r['report']['status']=='passed' for r in selected),cases=len(selected),
            word_counts=[len(e['words']) for e in fw['engines']],
            extra_loopback=fw.get('extra_loopback',False))
    return dict(schema='stalled-host-rtl-review-v1',phase=declaration['phase'],arms=arms,cases=rows,
        raw_executions=len(runs),all_simulations_completed=all(r['returncode']==0 for r in runs),
        frozen_declaration_sha256=sha(folder/'declaration.json'),
        scope=declaration['scope'],
        limitation='A tested firmware/resource comparison, not a minimality proof, full EEPROM/Linux system, SDF run, or silicon measurement.')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('folder',type=Path)
    p.add_argument('--controls',action='store_true');p.add_argument('--output',type=Path)
    a=p.parse_args();result=examine(a.folder,a.controls)
    text=json.dumps(result,indent=2)+'\n'
    if a.output:a.output.write_text(text)
    else:print(text,end='')
if __name__=='__main__':main()
