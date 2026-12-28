import sys,os,time,hashlib,json,secrets,subprocess,shutil,select,traceback,contextlib
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor,as_completed
import qemu,check
D=Path(__file__).resolve().parent
sys.path.insert(0,str(D.parent/'buscraft-jane-street-asic/experiments/wire-delay'))
import wire_delay
assert __debug__ and 'MATRIX_IMAGE' not in os.environ
BIN=D.parent/'protocol-emulator-asic/build/tools/oss-cad-suite/bin'
os.environ['PATH']=str(BIN)+':'+os.environ['PATH']
def dig(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def save(p,d):
    with p.open('x') as f: print(json.dumps(d,indent=2,sort_keys=True),file=f)
def read(p):return json.loads(p.read_text())
def manifest():
    paths=[D/f for f in ('PROTOCOL.md PREDICTIONS.sha256 target.py target.hex bench.sv check.py build.py trial.py qemu.py guest.c guest.sh kernel.sh fixture.c init Kbuild kernel.requested wire.h offline.sh conversion.patch sim/guarded.sv'.split())]
    for name in ('stock','fixed'):
        paths += [D/name/n for n in ('kernel/Image','kernel/fixture.ko','kernel/.config','guest.cpio.gz','guest.aarch64')]
    for pat in ('*.vvp','*.v','*.sdf'):
        paths+=list((D/'sim').glob(pat))
    return {str(p.relative_to(D)):dig(p) for p in paths}
def freeze():
    assert dig(D/'PROTOCOL.md')==(D/'PREDICTIONS.sha256').read_text().split()[0]
    for name in ['kernel/fixture.ko','kernel/.config','guest.aarch64','guest.cpio.gz']:
        assert dig(D/'stock'/name)==dig(D/'fixed'/name)
    assert dig(D/'stock/kernel/Image')!=dig(D/'fixed/kernel/Image')
    data=dict(utc=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),files=manifest(),image=qemu.IMAGE,repo='18501ff0e19907b9356c097fd176ad11cc8d3ea8')
    save(D/'freeze.json',data)
    print('freeze',dig(D/'freeze.json'),data['utc'])
def draw():
    assert manifest()==read(D/'freeze.json')['files']
    rnd=secrets.SystemRandom()
    pos=list(range(4));rnd.shuffle(pos)
    pairs=[('lm77',-1),('lm77',1),('lm92',-1),('lm92',1)]
    # A and B swap the two pairs of drivers. Each physical lane reverses its limit order.
    groups=[]
    for k in range(2):
        lanes=[pairs[j ^ (3 if k else 0)] for j in pos]
        groups.append(dict(drivers=[d for d,s in lanes],limits=[[s*10,-s*10,-s*10,s*10] for d,s in lanes],
                           half=rnd.choice([1320,1380,1440])*1000,offset=rnd.choice([3,4,5,6,7])*1000))
    jobs=[dict(group=k,model=m,build=b,id=secrets.token_hex(6)) for k in range(2) for b in ('stock','fixed') for m in ('rtl','gates')]
    rnd.shuffle(jobs)
    save(D/'key.json',dict(utc=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),groups=groups,jobs=jobs))
    save(D/'draw.json',dict(freeze=dig(D/'freeze.json'),key=dig(D/'key.json')))
    print('draw',read(D/'draw.json'))
def verify():
    assert read(D/'draw.json')==dict(freeze=dig(D/'freeze.json'),key=dig(D/'key.json'))
    assert manifest()==read(D/'freeze.json')['files']
    return read(D/'key.json')
def expect(proc,prefix,log):
    line=proc.stdout.readline().strip()
    print(line,file=log,flush=True)
    if not line.startswith(prefix):raise ValueError((prefix,line))
    return line
def request(p,seq):
    if not select.select([p.stdout],[],[],150)[0]:raise TimeoutError('QEMU bus')
    line=p.stdout.readline()
    if not line:
        assert p.wait(timeout=15)==0
        return
    tag,num,phase,addr,nwrite,nread,*data=line.split()
    tx=bytes.fromhex(''.join(data));n=int(nread)
    assert tag=='BUS' and int(num)==seq and int(addr,16)==0x48 and int(nwrite)==len(tx)
    assert (len(tx),n) in ((1,1),(1,2),(3,0)),line
    return dict(seq=seq,tx=tx.hex(),n=n,phase=int(phase),wire='48%d%d%s'%(len(tx),n,tx.ljust(3,b'\0').hex()))
def close(p):
    if p.poll() is None:
        p.terminate()
        try:p.wait(timeout=6)
        except subprocess.TimeoutExpired:p.kill();p.wait()
def run(folder,job,g):
    folder.mkdir(parents=True)
    shutil.copyfile(D/'target.hex',folder/'target.hex')
    with contextlib.ExitStack() as ctx:
        def op(n):return ctx.enter_context((folder/n).open('x'))
        def launch(cmd,err):
            p=subprocess.Popen(cmd,cwd=folder,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=err,text=True)
            ctx.callback(close,p)
            return p
        log,err,cmds,tx=map(op,['sim.log','sim.err','requests.txt','exchange.jsonl'])
        s=launch([BIN/'vvp',D/'sim'/(job['model']+'.vvp'),'+SIZE=328','+H='+str(g['half']),'+OFFSET='+str(g['offset'])],err)
        for i in range(4):expect(s,'ARM %d 328'%i,log)
        expect(s,'READY',log)
        ps=[]
        for i in range(4):
            lane=folder/f'lane{i}';lane.mkdir()
            cmd=qemu.launch(D/job['build'],lane,g['drivers'][i],72,g['limits'][i][0]//10,121)
            ps.append(launch(cmd,op(f'lane{i}/qemu.log')))
        seq=0
        buffered=[None]*4
        lane_seq=[0]*4
        while True:
            seq+=1
            for i,p in enumerate(ps):
                if buffered[i] is None and p.poll() is None:
                    buffered[i]=request(p,lane_seq[i]+1)
            if not any(buffered):break
            waiting=any(c is not None and c['n']!=0 for c in buffered)
            calls=[None if c and c['n']==0 and waiting else c for c in buffered]
            row=str(seq)+' '+' '.join(c['wire'] if c else '0' for c in calls)
            for stream in [cmds,s.stdin]:print(row,file=stream,flush=True)
            answers=expect(s,'RESULT %d '%seq,log).split()[2:]
            assert len(answers)==4
            for i,(call,val) in enumerate(zip(calls,answers)):
                if call is None:assert val=='0000';continue
                rx=bytes.fromhex(val)[2-call['n']:]
                print(json.dumps(dict(lane=i,rx=rx.hex(),**call)),file=tx,flush=True)
                print('R',call['seq'],0,rx.hex(' '),file=ps[i].stdin,flush=True)
                lane_seq[i]+=1
                buffered[i]=None
        for p in ps:assert p.wait(timeout=10)==0
        for stream in [cmds,s.stdin]:print('0 0 0 0 0',file=stream,flush=True)
        expect(s,'COMPLETE',log)
        assert s.wait(timeout=20)==0
        assert all('MATRIX_GUEST_EXIT 0' in (folder/f'lane{i}/linux-console.log').read_text() for i in range(4))
    return {str(f.relative_to(folder)):dig(f) for f in folder.rglob('*') if f.is_file()}
def extra(home):
    key=verify()
    home.mkdir()
    jobs=[j for j in key['jobs'] if j['group']==0 and j['model']=='gates']
    assert len(jobs)==2
    g=key['groups'][0]
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures={pool.submit(run,home/j['id'],j,g):j for j in jobs}
        for f in as_completed(futures):
            job=futures[f]
            save(home/(job['id']+'.sealed'),f.result())
            print('Sealed',job['build'],flush=True)
    verify()
def score(home):
    key=verify()
    jobs=[j for j in key['jobs'] if j['group']==0 and j['model']=='gates']
    g=key['groups'][0]
    results={}
    for j in jobs:
        case=home/j['id']
        assert all(dig(case/n)==h for n,h in read(case.with_suffix('.sealed')).items())
        assert dig(case/'exchange.jsonl')!=dig(D/'draw1'/j['id']/'exchange.jsonl')
        score=check.check(case,g['drivers'],g['limits'],j['build']=='fixed')
        events=[json.loads(l) for l in (case/'exchange.jsonl').read_text().splitlines()]
        assert len(events)==104
        runs=[]
        for i,rows in enumerate(check._rows(case/'pins.csv')):
            calls,intervals=check._decode(rows)
            prev=check._decode(check._rows(D/'draw1'/j['id']/'pins.csv')[i])[0]
            bridge=[(r['tx'],r['rx']) for r in events if r['lane']==i]
            assert calls==prev and [(w.hex(),v.hex()) for w,v in calls]==bridge
            batches=[]
            for ix,(tx,rx) in enumerate(calls):
                if len(tx)!=3:continue
                assert calls[ix+1][0]==b'\0'
                lo,hi=intervals[ix+1]
                rises=[t for (t0,h0,e0),(t,h,e) in zip(rows,rows[1:]) if lo<t<hi and h&2 and not h0&2]
                assert len(rises)==47
                batches.append(dict(start=lo,end=hi,rises=rises))
            runs.append(batches)
        assert len(runs[0])==4 and all(row==runs[0] for row in runs)
        results[j['build']]=dict(clocks_ps=runs[0],pins=dig(case/'pins.csv'),score=score)
    assert results['fixed']['pins']==results['stock']['pins']
    return results
if __name__=='__main__':
    home=D/sys.argv[1]
    extra(home)
    save(home/'aligned.json',score(home))
    print('Verified aligned reads in live Linux')
