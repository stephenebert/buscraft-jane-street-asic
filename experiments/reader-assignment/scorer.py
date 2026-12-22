#!/usr/bin/env python3
"""Re-score the archived pin traces. No checkout, simulator or network required."""
import sys
sys.dont_write_bytecode = True
import argparse, hashlib, itertools, json, random, re
from bisect import bisect_right
from pathlib import Path

if not __debug__:
    sys.exit('Run without Python -O. Integrity checks use assertions.')
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'protocol'))
from draw import digest, generate
from independent import decode

from draw import MAPPINGS, SWEEP
import csv, io
LANES = 'ABCD'
RETURNS = (10000, 20000, 22000)
PAUSE = 1_000_000_000
CUT = 5*25 + 7  # zero-based clock index

def load(path):
    return json.loads(path.read_text())

def inputs(full):
    LOCK = digest(ROOT/'lock.json')
    lock = load(ROOT/'lock.json')
    stamp = load(ROOT/'draw/seed.json')
    assert lock['utc'] < stamp['utc'] and stamp['lock_sha256'] == LOCK
    for path, expected in lock['files'].items():
        if full or not path.startswith('models/'):
            assert digest(ROOT/path) == expected, path
    views = load(ROOT/'protocol/layout.json')['timings']
    assert len(views) == 3
    meta = load(ROOT/'reference/delay-inputs.json')
    assert digest(ROOT/'reference/timed-build.log')==lock['files']['models/timed.log']
    for file, sha in meta['inputs'].items():
        assert lock['files']['models/'+file] == sha
    for corner,v in views.items():
        sdf = 'nom_'+corner
        expected = meta['views'][sdf]
        assert lock['files']['models/'+sdf+'.sdf']==expected['adapted']
        assert lock['files']['models/final/sdf/'+sdf+'/tt_um_stephen_ebert_flex6__'+sdf+'.sdf']==expected['original']
        p = v['paths']
        logs = (ROOT/'reference'/(corner+'.log')).read_text()
        assert logs.count('BEGIN ')==80 and logs.count('slack (MET)')==80
        for label,record in p.items():
            for kind in ('min','max'):
                segment = logs.split('BEGIN '+label+' '+kind+'\n')[1].split('BEGIN ')[0]
                assert 'Path Type: '+kind in segment
                assert float(re.search(r'([-\d.]+)\s+slack \(MET\)',segment)[1]) == record[kind]

        assert len(p) == 40 and min(x for s in p.values() for x in s.values()) > 0
        for i, e in itertools.product(range(4), repeat=2):
            assert v['bounds'][i][e] == round(100-p[f'{e}-{i}-in']['max']-p[f'{e}-{i}-out']['max'],6)
    ranking = sorted([max(v['bounds'][i][e] for v in views.values() for i,e in enumerate(perm)),
                      sum(i != e for i,e in enumerate(perm)), ''.join(map(str,perm))]
                     for perm in itertools.permutations(range(4)))
    assert ranking == load(ROOT/'protocol/rank.json') and ranking[0][2] == '1023'
    seed = bytes.fromhex(stamp['seed'])
    assert [next(x[2] for x in ranking if x[0]==limit) for limit in sorted(set(r[0] for r in ranking))] == list(MAPPINGS)
    assert lock['jobs']==[[m,c] for m in ('slow','rtl','gates') for c in MAPPINGS]
    assert all(v['bounds'][1][int(c[1])]==max(v['bounds'][i][int(e)] for i,e in enumerate(c))
               for c in MAPPINGS for v in views.values())
    stimuli = generate(seed)  # regenerate, never redraw
    inventory = load(ROOT/'draw/inventory.json')
    for key, raw in stimuli.items():
        p = ROOT/'draw'/(key+'.txt')
        assert p.read_bytes() == raw and digest(p) == inventory[key]
    data = random.Random(int.from_bytes(hashlib.sha256(seed+b'samples').digest(),'big'))
    samples = [[data.getrandbits(24) for _ in range(32)]+[0xaaaaaa]*32 for _ in LANES]
    return lock,stamp,inventory,{'paired':parse(stimuli['paired'],samples)}

def parse(raw, words):
    """Separate host clock trains and check source data on the wire against the seed."""
    lines = raw.splitlines()
    assert int(lines[0]) == len(lines)-1
    rows = [(int(t),int(h,16),int(mask,16)) for t,h,mask in (s.split() for s in lines[1:])]
    assert all(x[0] < y[0] for x,y in zip(rows,rows[1:]))
    assert all(mask & 85 == 85 and h & ~mask == 0 for t,h,mask in rows)
    assert rows[-1][1:] == (0,85)
    out = {}
    for i,lane in enumerate(LANES):
        ck = 1 << (i*2)
        d = ck << 1
        prev, mask = 0,255
        rise, release = None,None
        pairs = []
        for t,h,drive in rows:
            if (mask ^ drive) & d:
                assert release is None and not drive & d and len(pairs)==1600
                release = t
            if (prev ^ h) & ck:
                if h & ck:
                    assert rise is None
                    rise = t
                    if len(pairs) < 1600:
                        assert drive & d
                        if len(pairs)%25 == 0:
                            assert not prev & d
                    else:
                        assert release and t > release and drive == 85
                else:
                    assert rise is not None and 200000 <= t-rise <= 400000
                    if len(pairs) < 1600:
                        f,b = divmod(len(pairs),25)
                        assert bool(prev & d) == (1 if b == 24 else (words[i][f] >> (23-b)) & 1)
                    pairs.append((rise,t))
                    rise = None
            prev,mask = h,drive
        assert release and rise is None and len(pairs)==3200
        for j in range(0,2400,20):
            assert sorted(a%20000 for a,b in pairs[j:j+20]) == list(range(500,20000,1000))
        for pol in (0,1):
            coords = [a%20000 for k,(a,b) in enumerate(pairs[2400:]) if k%25<24 and (k%25)%2==pol]
            assert sorted(coords)==SWEEP
        for k in range(1,1600):
            if k%25:
                gap = pairs[1600+k][0] - pairs[1599+k][1]
                if lane=='B' and k==CUT+1:gap-=PAUSE
                assert 200000 <= gap < 420000
        assert pairs[1599][1] < release < pairs[1600][0]
        out[lane] = dict(capture=pairs[:1600],play=pairs[1600:],release=release,words=words[i])
    return out

def validate(path, lock, stamp, inventory):
    m,case = path.name.split('-')
    key = 'paired'
    job,res = load(path/'job.json'),load(path/'result.json')
    assert job['model'] == m and job['case'] == case
    assert stamp['utc'] < job['utc_start'] < res['utc_end']
    assert [m,case] in lock['jobs'] and res['code']==0 and res['complete']
    for i in range(4):
        assert digest(path/f'e{i}.hex') == lock['files'][f'protocol/e{i}.hex']
    assert digest(path/'input.txt') == job['input'] == inventory[key]
    assert digest(path/'edges.txt') == res['edges'] and digest(path/'run.log') == res['log']
    a = job['args']
    timed = m not in ('rtl','gates')
    assert a[0]=='vvp' and Path(a[1]).name == ('timed' if timed else m)+'.vvp'
    engine = int(case[1])
    assert a[2] == f'+BENGINE={engine}' and len(a)==3+int(timed)
    if timed:
        assert digest(path/'probe.txt') == res['probe']
        assert a[3].startswith('+SDF=') and Path(a[3][5:]).name.startswith('nom_'+m+'_')
        assert 'models/'+Path(a[3][5:]).name in lock['files']
    log = (path/'run.log').read_text().splitlines()
    warnings = [s for s in log if 'WARNING:' in s]
    assert res['skipped']==len(warnings)==(3044 if timed else 0)
    assert all(s.startswith('SDF WARNING:') and s.endswith('TIMINGCHECK not supported.') for s in warnings)
    assert any(s.startswith(f'readbacks 1604, B engine {engine}, core falling edge ') for s in log)
    assert log[-2]=='PASS loader, ownership, final status 4/4' and '$finish called' in log[-1]
    last_t = int((path/'input.txt').read_text().splitlines()[-1].split()[0])
    assert log[-3] == f'end_ps {last_t+1000000}'
    return key,last_t+1000000

def active(path, plan, last):
    """Keep active drive changes per output. Reject unknowns and any re-release."""
    lanes = {l: [] for l in LANES}
    oe, t = 0,-1
    for ix,row in enumerate((path/'edges.txt').read_text().splitlines()):
        p,x,y = row.split()
        now,enabled,po = int(p),int(x,16),int(y,16)
        assert t <= now <= last and enabled | oe == enabled and not enabled & 85
        if not ix:
            assert now==0 and enabled==0
        for i,l in enumerate(LANES):
            mask = 2 << (2*i)
            if enabled & mask:
                assert now >= plan[l]['release']+10000
                level = int(bool(po & mask))
                if not lanes[l] or lanes[l][-1][1]!=level:
                    lanes[l].append((now,level))
        t,oe = now,enabled
    assert oe == 170 and all(e[-1][1]==1 for e in lanes.values())
    return lanes

def score(lane, inp, edges, delay):
    """Evaluate at the reader with pure return transport. Check all inter-pulse gaps too."""
    times = [t+delay for t,_ in edges]
    levels = [v for _,v in edges]
    def at(t):
        j=bisect_right(times,t)
        assert j>0
        return levels[j-1]
    def changes(start,end):
        return list(zip(times[bisect_right(times,start):bisect_right(times,end)],
                        levels[bisect_right(times,start):bisect_right(times,end)]))
    wrong, bad_busy, ready, late, anomalies = [],[],[],[],[]
    before_fall, wrong_at_fall, busy_at_fall, bits = [],[],[],[]
    worst = {'data':None,'busy':None}
    ntrans = 0
    for k,(rise,fall) in enumerate(inp['play']):
        f,b = divmod(k,25)
        target = 1 if b==24 else (inp['words'][f] >> (23-b)) & 1
        if b == 0:
            if at(rise-1) != 0:
                ready.append(f+1)
            prev = 0
        if k:
            gap = changes(inp['play'][k-1][1],rise)
            if [v for t,v in gap] != ([0] if b==0 else []) or any(t==rise for t,v in gap):
                anomalies.append([f+1,b+1,'gap',gap])
        elif [v for t,v in edges if t+delay <= rise] not in ([1,0],[0]):
            anomalies.append([1,1,'startup'])
        events = changes(rise,fall)
        needed = [target] if target!=prev else []
        if at(rise)!=prev or [v for t,v in events] != needed or any(t<rise+10000+delay for t,v in events):
            anomalies.append([f+1,b+1,'pulse',events])
        ntrans += len(events)
        for t,v in events:
            cat = 'busy' if b==24 else 'data'
            obs = dict(ps=t-rise,frame=f+1,pulse=b+1,rise_ps=rise,port_ps=t-delay,to=v)
            if not worst[cat] or worst[cat]['ps'] < t-rise:
                worst[cat]=obs
            if t-rise>100000:
                late.append(obs)
        sample,end = at(rise+100000),at(fall-1)
        if sample != target:
            (wrong if b<24 else bad_busy).append([f+1,b+1])
        if end != target:
            (wrong_at_fall if b<24 else busy_at_fall).append([f+1,b+1])
        bits.append(sample)
        before_fall.append(end)
        prev = target
    if times[-1]>fall:
        anomalies.append([64,25,'trailing'])
    def pack(samples):
        return [sum(samples[25*i+j] << (23-j) for j in range(24)) for i in range(64)]
    observed = pack(bits)
    misses = [dict(frame=i+1,expected=f'{a:06x}',sampled=f'{b:06x}',
                   pulses=[p for f,p in wrong if f==i+1]) for i,(a,b) in enumerate(zip(inp['words'],observed)) if a!=b]
    counts = dict(words=len(misses),bits=len(wrong),busy=len(bad_busy),ready=len(ready),
                  pre_fall_words=len(set(f for f,p in wrong_at_fall)),pre_fall_bits=len(wrong_at_fall),
                  pre_fall_busy=len(busy_at_fall),late=len(late),anomalies=len(anomalies))
    return dict(counts=counts,clean=not any(counts.values()),worst=worst,clock_changes=ntrans,
                wrong_words=misses,busy_misses=bad_busy,ready_misses=ready,late=late,anomalies=anomalies,
                release_gap_ps=edges[0][0]-inp['release']-10000), (bits,before_fall)

def crosscheck(out, other):
    """A different decoder uses chip-side pulse windows and only the source wires."""
    assert other['wrong_ready'] == out['counts']['ready']
    for p,prefix in [('at_100ns',''),('pre_fall','pre_fall_')]:
        for metric in ['words','bits','busy']:
            assert other[p]['wrong_'+metric] == out['counts'][prefix+metric]
        assert not other[p]['unknown_or_z']
    errors = [(e['frame'],e['expected'][2:],e['seen'][2:],e['wrong_pulses'])
              for e in other['at_100ns']['failures'] if e['wrong_pulses']]
    assert errors == [(e['frame'],e['expected'],e['sampled'],e['pulses']) for e in out['wrong_words']]
    timing = other['timing']
    assert timing['observed_transitions'] == out['clock_changes']
    assert timing['late_transitions'] == out['counts']['late']
    assert not timing['anomalies'] and timing['expected_transitions'] == out['clock_changes']
    assert max(w['ps'] for w in out['worst'].values() if w) == timing['worst']['reader_ps']

def run(path, lock, stamp, inventory, plans, write):
    key,last = validate(path, lock, stamp, inventory)
    plan = plans[key]
    edges = active(path,plan,last)
    other = decode.analyze(path)
    stored = ROOT/'checks'/(path.name+'.json')
    if write and not stored.exists():
        stored.write_text(json.dumps(other,indent=2)+'\n')
    if stored.exists():
        assert load(stored)==other, path
    results,controls = {},{}
    for delay in RETURNS:
        lanes = {}
        for lane in LANES:
            ref = other['return_ps'][str(delay)]['lanes'][lane]
            assert [int(w,16) for w in other['source_hex'][lane]] == plan[lane]['words']
            lanes[lane],probes = score(lane,plan[lane],edges[lane],delay)
            crosscheck(lanes[lane],ref)
            if delay==20000:
                controls[lane]=probes
        totals = {name:sum(v['counts'][name] for v in lanes.values()) for name in lanes['A']['counts']}
        worst = {part:max([dict(lane=l,**v['worst'][part]) for l,v in lanes.items() if v['worst'][part]],
                          key=lambda x:x['ps']) for part in ('data','busy')}
        results[str(delay)] = dict(clean=not any(totals.values()),counts=totals,worst=worst,lanes=lanes)
    return results,edges,controls

def packet(edges, start, end):
    a=bisect_right(edges[0],start)
    b=bisect_right(edges[0],end)
    return list(zip(edges[0][a:b],edges[1][a:b]))

def groups(entries):
    """Intervals refer only to sampled phases. Adjacent samples can be separated by 200 or 10 ps."""
    ans=[]
    last=False
    for p,d in entries:
        if d>100000:
            if not last:ans.append([p,p])
            else:ans[-1][1]=p
        last=d>100000
    return ans

def analyze(path,plan,history,table):
    import census
    trace={k:[] for k in ('M','S','Q')}
    for s in (path/'probe.txt').read_text().splitlines():
        t,kind,value=s.split()
        trace[kind].append((int(t),int(value)))
    buckets={kind:list(zip(*values)) for kind,values in trace.items()}
    result={}
    rows=[]
    host=census.records(path/'input.txt',True)
    ports=census.records(path/'edges.txt')
    for i,lane in enumerate(LANES):
        independent=census.measure(host,ports,i)
        edge=list(zip(*history[lane]))
        sweep={'rise':[], 'fall':[]}
        intervals={}
        for j,(rise,fall) in enumerate(plan[lane]['play']):
            f,b=divmod(j,25)
            if b==0:
                prior=0
            bit=1 if b==24 else (plan[lane]['words'][f]>>(23-b))&1
            level='rise' if bit else 'fall'
            events=packet(edge,rise,fall)
            assert [v for t,v in events]==([bit] if prior!=bit else [])
            if f>=32 and b<24:
                t=events[0][0]
                p=rise%20000
                delay=t+22000-rise
                sweep[level].append((p,delay))
                r=dict(mapping=path.name[-4:],lane=lane,engine=int(path.name[-4:][i]),
                       direction=level,phase_ps=p,frame=f+1,pulse=b+1,launch_ps=rise,port_ps=t,
                       at10_ps=delay-12000,at20_ps=delay-2000,at22_ps=delay,late22=int(delay>100000),
                       meta_ps='',sync_ps='',q_ps='')
                if lane=='B':
                    for phase,name in [('M','meta_ps'),('S','sync_ps'),('Q','q_ps')]:
                        transitions=packet(buckets[phase],rise,fall)
                        assert len(transitions)==1 and transitions[0][1]==(bit if phase=='Q' else 1), (r,name,transitions)
                        r[name]=transitions[0][0]-rise
                    assert 10000<=r['meta_ps']<r['sync_ps']<r['q_ps']<=t-rise, r
                rows.append(r)
            prior=bit
        for level in sweep:
            items=sorted(sweep[level])
            assert [p for p,d in items]==SWEEP and items==sorted(independent[level])
            intervals[level]=dict(peak_ps=max(d for p,d in items),
                late=sum(d>100000 for p,d in items),late_sample_runs=groups(items),
                jumps=[[p,q,d,e] for (p,d),(q,e) in zip(items,items[1:]) if abs(e-d)>10000])
        result[lane]=intervals
    assert len(rows)==3072
    for delay in (10000,20000,22000):
        endpoint=table[str(delay)]
        for lane in LANES:
            chunk=[r for r in rows if r['lane']==lane and r['at22_ps']+delay-22000>100000]
            matching=[(v['frame'],b) for v in endpoint['lanes'][lane]['wrong_words'] if v['frame']>32 for b in v['pulses']]
            assert [(r['frame'],r['pulse']) for r in chunk]==matching
    samples=table['22000']['lanes']
    wrong=[(l,w) for l,v in samples.items() for w in v['wrong_words']]
    maxps=max(row['at22_ps'] for row in rows)
    summary=dict(peak_ps=maxps,headroom_ps=100000-maxps,largest_return_ps_on_grid=122000-maxps,
                late=sum(row['late22'] for row in rows),fresh_words_wrong=sum(w['frame']<=32 for l,w in wrong),
                fresh_bits_wrong=sum(len(w['pulses']) for l,w in wrong if w['frame']<=32),
                diagnostic_words_wrong=sum(w['frame']>32 for l,w in wrong),by_lane=result)
    return summary,rows

def save(path,text,write):
    if write and not path.exists():
        path.write_text(text)
    if path.exists():
        assert path.read_text()==text, path

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--full',action='store_true',help='Check compiled files in addition to archived inputs')
    ap.add_argument('--write',action='store_true',help='Save checks without overwriting results')
    opts=ap.parse_args()
    lock,stamp,inventory,plans=inputs(opts.full)
    if opts.write:(ROOT/'checks').mkdir(exist_ok=True)
    outputs,histories,detail,grid={},{},{},[]
    for m,c in lock['jobs']:
        name=m+'-'+c
        path=ROOT/'runs'/name
        results,h,samples=run(path,lock,stamp,inventory,plans,opts.write)
        outputs[name]=results
        histories[name]=h
        print(name, 'wrong words for 10/20/22 ns', [r['counts']['words'] for r in results.values()],
              'busy at 22',results['22000']['counts']['busy'])
        if m=='slow':
            summary,records=analyze(path,plans['paired'],h,results)
            detail[c]=summary
            grid.extend(records)
            print('  diagnostic peak ps',summary['peak_ps'],'late',summary['late'],
                  'fresh words wrong',summary['fresh_words_wrong'],'B',summary['by_lane']['B'])
    peaks=[detail[c]['peak_ps'] for c in MAPPINGS]
    verdict=dict(
        functional=all(histories['gates-'+c]==histories['rtl-'+c] for c in MAPPINGS),
        nominal=all(t['10000']['clean'] for t in outputs.values()),
        main=all(t['20000']['clean'] for t in outputs.values()),
        early_probes=all(not any(s['counts'][k] for k in ('ready','pre_fall_words','pre_fall_bits',
                       'pre_fall_busy','anomalies')) for t in outputs.values() for s in t.values()),
        better_than_both=peaks[0]<min(peaks[2:]),
        poor_worse_than_original=peaks[3]>peaks[2],
        predicted_order=all(x<y for x,y in zip(peaks,peaks[1:])),
        selected_22_clean=outputs['slow-1023']['22000']['clean'])
    print('Checks and predictions, separately scored',verdict)
    out=dict(lock_hash=digest(ROOT/'lock.json'),seed_record_hash=digest(ROOT/'draw/seed.json'),
             verdicts=verdict,diagnostic=detail,runs=outputs)
    save(ROOT/'scores.json',json.dumps(out,indent=1)+'\n',opts.write)
    f=io.StringIO()
    w=csv.DictWriter(f,fieldnames=list(grid[0]),lineterminator='\n')
    w.writeheader()
    w.writerows(sorted(grid,key=lambda r:(r['mapping'],r['lane'],r['direction'],r['phase_ps'])))
    save(ROOT/'sweep.csv',f.getvalue(),opts.write)
    print('Validated locked evidence and two decoders for 12 trials. See predictions above.')
    if not all(verdict[key] for key in ['functional','nominal','main','early_probes']):
        sys.exit('Control failure recorded.')
if __name__=='__main__':
    main()
