#!/usr/bin/env python3
"""Independent timing/image binding audit for retained 40MHz sequence captures."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from experiments.max31855.audit import Trace, bit
from experiments.reply_sequence.audit import audit


def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def write(path,value): path.write_text(json.dumps(value,indent=2,sort_keys=True)+'\n')


def verify(folder,baseline):
    if sys.flags.optimize:
        raise RuntimeError('Python optimization is forbidden: timing evidence requires assertions')
    result=json.loads((folder/'result.json').read_text())
    checked=[]
    timing=result['timing']
    assert timing['clock_period_ns']==25
    assert timing['spi_half_clocks']==128
    assert timing['watchdog_units']==128
    assert timing['uart_period_clocks']==256
    for name in ('cycle','hold_last','arbitrary'):
        old=[int(v,16) for v in (baseline/(name+'.hex')).read_text().split()]
        new=[int(v,16) for v in (folder/(name+'.hex')).read_text().split()]
        pc=result['image_binding'][name]['watchdog_pc']
        assert old[pc]==0xe040 and new[pc]==0xe080
        assert len(old)==len(new)
        assert [i for i,(a,b) in enumerate(zip(old,new)) if a!=b]==[pc]
        assert sha(folder/(name+'.hex'))==result['image_binding'][name]['sha256']
    for record in result['simulations']:
        if record['audit'] is None or record['name'].startswith('control-'): continue
        run=folder/record['name']
        meta=json.loads((run/'meta.json').read_text())
        trace=Trace(run/'trace.csv')
        assert sha(run/'trace.csv')==record['trace_sha256']
        core_edges=[int(v) for v in (run/'clock-edges.csv').read_text().splitlines()[1:]]
        assert len(core_edges)==16 and all(b-a==25000 for a,b in zip(core_edges,core_edges[1:]))
        clock,cs=meta['mapping'][1:3]
        falls=[v-1 for v in trace.edges('ext',clock,False)]
        cs_rises=[v-1 for v in trace.edges('ext',cs)]
        phase_checks=0
        for tx in record['audit']['metrics']['transactions']:
            start=tx['start'];end=tx.get('end',meta['trace_end_ns']-2)
            previous_cs=max((v for v in cs_rises if v<start),default=None)
            if previous_cs is not None: assert start-previous_cs>=3200
            for sample in tx['samples']:
                rise=sample['time']
                prior_fall=max((v for v in falls if start<=v<rise),default=start)
                next_fall=min((v for v in falls if rise<v<=end),default=end)
                assert rise-prior_fall>=3200
                assert min(next_fall,end)-rise>=3200
                phase_checks+=2
        checked.append(dict(name=record['name'],phase_checks=phase_checks,
                            clock_edges_sha256=sha(run/'clock-edges.csv')))
    # Reuse a real capture and alter one claimed/observed timing fact at a time.
    control_root=folder/'timing-controls'
    control_root.mkdir(exist_ok=False)
    source=folder/'e0-p1-cycle-transport'
    negatives=[]
    for name,code in [('wrong_clock_metadata','actual_fixture_clock'),
                      ('truncated_clock_24ns','observed_core_period'),
                      ('wrong_profile_half_period','clock_profile_values')]:
        dest=control_root/name;dest.mkdir()
        for filename in ('meta.json','schedule.json','clock-edges.csv'):
            shutil.copyfile(source/filename,dest/filename)
        (dest/'trace.csv').symlink_to(source/'trace.csv')
        meta=json.loads((dest/'meta.json').read_text())
        if name=='wrong_clock_metadata': meta['clock_period_ns']=50
        if name=='wrong_profile_half_period': meta['timing']['spi_half_clocks']=64
        if name=='truncated_clock_24ns':
            edges=[int(v) for v in (dest/'clock-edges.csv').read_text().splitlines()[1:]]
            (dest/'clock-edges.csv').write_text('time_ps\n'+''.join(str(v-i*1000)+'\n' for i,v in enumerate(edges)))
        write(dest/'meta.json',meta)
        observed=audit(dest);write(dest/'audit.json',observed)
        assert not observed['passed'] and code in observed['failure_counts']
        negatives.append(dict(name=name,rejected=True,required_error=code))
    receipt=dict(status='passed',profile=timing,image_changes='Only LIMIT immediate E040->E080 in each valid sensor image',
                 compared_baseline=str(baseline),report_sha256=sha(folder/'result.json'),
                 source_sha256=sha(Path(__file__)),capture_timing_checks=checked,negative_controls=negatives)
    write(folder/'timing-verification.json',receipt)
    return receipt

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evidence',type=Path,required=True)
    parser.add_argument('--baseline',type=Path,required=True)
    args=parser.parse_args()
    r=verify(args.evidence.resolve(),args.baseline.resolve())
    print(json.dumps(dict(status=r['status'],captures=len(r['capture_timing_checks']),negative_controls=len(r['negative_controls']))))
