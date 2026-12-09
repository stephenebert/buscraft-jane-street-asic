# SPDX-License-Identifier: Apache-2.0
"""Separate post-start sequence check; frozen simulation and audit stay intact.

The first run's plan already declares both-edge labels in prose. This stricter
observer was added after that run started, following independent source review.
Its timing is disclosed rather than retroactively added to the source freeze.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import re
import sys


EXPECTED = {
    'required-1500us': [1], 'required-1800us': [1], 'no-event': [],
    'persistent': [1], 'late-1800us': [1], 'falling-1500us': [2],
    'falling-persistent': [], 'both-1500us': [2], 'both-1800us': [1, 2],
}


def compare(case_id, actual):
    if case_id not in EXPECTED or type(actual) is not list or any(type(x) is not int or x not in (1,2) for x in actual):
        raise ValueError('invalid sequence input')
    return actual == EXPECTED[case_id]


def controls():
    accepted=[]; rejected=[]
    for name,sequence in EXPECTED.items():
        if not compare(name,sequence): raise ValueError('positive sequence failed')
        accepted.append(dict(case=name,sequence=sequence))
    for name,sequence in [('both-1500us',[1]),('both-1800us',[2,1]),
                          ('both-1800us',[1,1]),('both-1800us',[2,2]),
                          ('required-1500us',[]),('required-1500us',[1,1]),('no-event',[1])]:
        if compare(name,sequence): raise ValueError('negative sequence accepted')
        rejected.append(dict(case=name,sequence=sequence))
    fixture=dict(status='qualified',qualified_cases=18,cases=[])
    raw={}
    for case_id,sequence in EXPECTED.items():
        for variant in ('complete_fix','capture_fix'):
            name=variant+'-'+case_id
            content=''.join(f'LI_EVENT id={edge} timestamp={n+1}\n' for n,edge in enumerate(sequence)).encode()
            raw[name]=content
            fixture['cases'].append(dict(case_id=case_id,variant=variant,actual_event_ids=sequence,
                evidence_sha256={'console.log':hashlib.sha256(content).hexdigest()}))
    if validate(fixture,raw)['candidate_mismatches']: raise ValueError('valid full fixture rejected')
    corruptions=[]
    def reject(name,changed,changed_raw=raw):
        try: validate(changed,changed_raw)
        except ValueError as error: corruptions.append(dict(name=name,rejected=True,reason=str(error)))
        else: raise ValueError('corrupt acceptance input passed: '+name)
    changed=copy.deepcopy(fixture); changed['status']='qualification_failed'; reject('failed qualification',changed)
    changed=copy.deepcopy(fixture); changed['cases'].pop(); reject('missing case',changed)
    changed=copy.deepcopy(fixture); changed['cases'][-1]=changed['cases'][0]; reject('duplicate case',changed)
    changed=copy.deepcopy(fixture); changed['qualified_cases']=17; reject('wrong qualified count',changed)
    changed_raw=dict(raw); changed_raw['capture_fix-both-1800us']=b'LI_EVENT id=2 timestamp=1\nLI_EVENT id=1 timestamp=2\n'
    reject('raw console differs from frozen audit digest',fixture,changed_raw)
    changed=copy.deepcopy(fixture)
    case=next(c for c in changed['cases'] if c['variant']=='capture_fix' and c['case_id']=='both-1800us')
    case['actual_event_ids']=[2,1]
    case['evidence_sha256']['console.log']=hashlib.sha256(changed_raw['capture_fix-both-1800us']).hexdigest()
    result=validate(changed,changed_raw)
    if len(result['candidate_mismatches'])!=1: raise ValueError('consistent wrong sequence was accepted')
    corruptions.append(dict(name='consistently changed both-edge sequence',rejected=True,reason='candidate acceptance mismatch'))
    return dict(accepted=accepted,rejected=rejected,report_corruptions=corruptions,status='passed')


def validate(frozen,raw_consoles):
    expected={(variant,case_id) for variant in ('complete_fix','capture_fix') for case_id in EXPECTED}
    if frozen.get('status')!='qualified' or frozen.get('qualified_cases')!=18 or len(frozen.get('cases',[]))!=18:
        raise ValueError('require qualified complete eighteen-case audit')
    actual=[(case.get('variant'),case.get('case_id')) for case in frozen['cases']]
    if len(set(actual))!=18 or set(actual)!=expected: raise ValueError('missing, duplicate or unexpected case inventory')
    results=[]
    for case in frozen['cases']:
        name=case['variant']+'-'+case['case_id']
        raw=raw_consoles[name]
        if hashlib.sha256(raw).hexdigest()!=case['evidence_sha256']['console.log']:
            raise ValueError('raw console differs from frozen audit evidence: '+name)
        events=[int(x) for x in re.findall(rb'^LI_EVENT id=(\d+) timestamp=\d+\r?$',raw,re.M)]
        if events!=case['actual_event_ids']: raise ValueError('raw/audit sequence mismatch: '+name)
        results.append(dict(case=name,case_id=case['case_id'],variant=case['variant'],
            expected=EXPECTED[case['case_id']],actual=events,matched=compare(case['case_id'],events),
            raw_console_sha256=hashlib.sha256(raw).hexdigest()))
    pairs=[]
    for case_id in EXPECTED:
        pair={r['variant']:r['actual'] for r in results if r['case_id']==case_id}
        if set(pair)!={'complete_fix','capture_fix'}: raise ValueError('pair incomplete')
        pairs.append(dict(case_id=case_id,sequences=pair,equal=pair['complete_fix']==pair['capture_fix']))
    return dict(cases=results,pairs=pairs,
        candidate_mismatches=[r for r in results if r['variant']=='capture_fix' and not r['matched']])


def audit(output):
    output=Path(output); frozen=json.loads((output/'audit.json').read_text())
    raw={variant+'-'+case_id:(output/'matrix'/(variant+'-'+case_id)/'console.log').read_bytes()
        for variant in ('complete_fix','capture_fix') for case_id in EXPECTED}
    result=validate(frozen,raw)
    return dict(schema='short-pulse-repair-sequence-acceptance-v1',status='qualified',
        check_development='Added after run start; original frozen plan already states both-edge labels in prose. No simulation, source freeze, raw result or expectation changed.',
        frozen_audit_sha256=hashlib.sha256((output/'audit.json').read_bytes()).hexdigest(),
        checker_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        controls=controls(),**result)


if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('directory',type=Path); parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    try: report=audit(args.directory)
    except (ValueError,KeyError,FileNotFoundError) as error:
        report=dict(schema='short-pulse-repair-sequence-acceptance-v1',status='qualification_failed',error=str(error))
    with args.output.open('x') as stream: stream.write(json.dumps(report,indent=2)+'\n')
    print(json.dumps({key:report[key] for key in ('status','candidate_mismatches','error') if key in report}))
    if report['status']!='qualified': sys.exit(1)
    if report['candidate_mismatches']: sys.exit(2)
