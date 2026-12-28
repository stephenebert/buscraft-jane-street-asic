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
        while True:
            seq+=1
            calls=[request(p,seq) if p.poll() is None else None for p in ps]
            if not any(calls):break
            row=str(seq)+' '+' '.join(c['wire'] if c else '0' for c in calls)
            for stream in [cmds,s.stdin]:print(row,file=stream,flush=True)
            answers=expect(s,'RESULT %d '%seq,log).split()[2:]
            assert len(answers)==4
            for i,(call,val) in enumerate(zip(calls,answers)):
                if call is None:assert val=='0000';continue
                rx=bytes.fromhex(val)[2-call['n']:]
                print(json.dumps(dict(lane=i,rx=rx.hex(),**call)),file=tx,flush=True)
                print('R',seq,0,rx.hex(' '),file=ps[i].stdin,flush=True)
        for p in ps:assert p.wait(timeout=10)==0
        for stream in [cmds,s.stdin]:print('0 0 0 0 0',file=stream,flush=True)
        expect(s,'COMPLETE',log)
        assert s.wait(timeout=20)==0
        assert all('MATRIX_GUEST_EXIT 0' in (folder/f'lane{i}/linux-console.log').read_text() for i in range(4))
    return {str(f.relative_to(folder)):dig(f) for f in folder.rglob('*') if f.is_file()}
def live(home):
    key=verify()
    home.mkdir()
    start=time.monotonic()
    seals={}
    def jobs(kind):
        for j in key['jobs']:
            if j['model']==kind:yield j
    def run1(j):
        try:
            out=run(home/j['id'],j,key['groups'][j['group']])
            save(home/(j['id']+'.sealed'),out)
            print(j['id'],j['model'],'sealed',round(time.monotonic()-start,2),flush=True)
            return out
        except Exception:
            (home/(j['id']+'.err')).write_text(traceback.format_exc())
            print(j['id'],j['model'],'ERROR',flush=True);return None
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures={pool.submit(run1,j):j for j in [next(jobs('gates')), *list(jobs('gates'))[1:2], *jobs('rtl'), *list(jobs('gates'))[2:]]}
        for f in as_completed(futures):
            j=futures[f];seals[j['id']]=f.result()
    verify()
    save(home/'sealed.json',dict(draw=dig(D/'draw.json'),results=seals))
    assert len(seals)==8 and all(seals.values())
def grade(home):
    key=verify()
    seals=read(home/'sealed.json')
    assert seals['draw']==dig(D/'draw.json')
    result={};matches={}
    for j in key['jobs']:
        case=home/j['id']
        for n,h in seals['results'][j['id']].items():assert dig(case/n)==h
        g=key['groups'][j['group']]
        score=check.check(case,g['drivers'],g['limits'],j['build']=='fixed')
        events=[json.loads(l) for l in (case/'exchange.jsonl').read_text().splitlines()]
        for i,rows in enumerate(check._rows(case/'pins.csv')):
            calls,_=check._decode(rows)
            bridge=[(r['tx'],r['rx']) for r in events if r['lane']==i]
            assert [(w.hex(),v.hex()) for w,v in calls]==bridge
            log=(case/f'lane{i}/linux-console.log').read_text()
            assert 'Linux version 7.3.8 ' in log and 'MATRIX_GUEST_COMPLETE' in log
        result[j['id']]=dict(**j,**score)
        signatures=[dig(case/n) for n in ('requests.txt','pins.csv','exchange.jsonl')]
        assert matches.setdefault(j['group'],signatures)==signatures,'different edges or exchanges'
    assert len(result)==8
    save(home/'results.json',dict(cases=result,match=matches))
    print('PASS',len(result),'live cases, matching all comparisons')
    for j in result.values():
        print(j['group'],j['model'],j['build'],j['transfers'],j['overlap_ps'],[l['values_mc'] for l in j['lanes']])
if __name__=='__main__':
    if sys.argv[1]=='freeze':freeze()
    elif sys.argv[1]=='draw':draw()
    elif sys.argv[1]=='live':live(D/sys.argv[2])
    elif sys.argv[1]=='grade':grade(D/sys.argv[2])
