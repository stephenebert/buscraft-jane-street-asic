from pathlib import Path
import hashlib, random, json, os, sys, datetime
here=Path(__file__).resolve().parent
root=here.parent
MAPPINGS=('1023','0213','0123','0321')
SWEEP=list(range(200,16801,200))+list(range(17000,20000,10))
assert len(SWEEP)==384
cases=['paired']
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def utc():return datetime.datetime.now(datetime.timezone.utc).isoformat()
def verify():
    freeze=json.loads((root/'lock.json').read_text())
    for path,h in freeze['files'].items():
        assert digest(root/path)==h,path
    return digest(root/'lock.json')
def generate(seed):
    def rng(label):return random.Random(int.from_bytes(hashlib.sha256(seed+label.encode('ascii')).digest(),'big'))
    data=rng('samples')
    samples=[[data.getrandbits(24) for k in range(32)]+[0xAAAAAA]*32 for i in range(4)]
    def build():
        queue={}
        def add(t,p,b):
            assert p not in queue.setdefault(t,{})
            queue[t][p]=b
        released=[]
        for stage in ['record','play']:
            for i in range(4):
                c=rng(stage+str(i))
                if stage=='play':
                    diagnostic=[SWEEP[:],SWEEP[:]]
                    for pol,order in enumerate(diagnostic):
                        rng(f'polarity-{i}-{pol}').shuffle(order)
                t=0 if stage=='record' else barrier
                for k in range(64):
                    t+=c.randint(30000,35500)*1000
                    for n in range(25):
                        if (25*k+n)%20==0:
                            phases=list(range(20));c.shuffle(phases)
                        phase=500+phases.pop()*1000
                        if stage=='play' and k>=32 and n<24:
                            phase=diagnostic[n%2].pop()
                        t+=(phase-t)%20000
                        hi=c.randint(10,20)*20000
                        lo=c.randint(10,20)*20000
                        if stage=='record' and not n:add(t-2000000,2*i+1,0)
                        add(t,2*i,1)
                        add(t+hi,2*i,0)
                        if stage=='record':
                            level=1 if n==24 else (samples[i][k]>>(23-n))&1
                            add(t+100000,2*i+1,level)
                        elif (i,k,n)==(1,5,7):lo+=1000000000
                        t+=hi+lo
                if stage=='record':
                    add(t,2*i+1,-1);released.append(t)
            if stage=='record':barrier=max(released)+40000000
        value=0;drive=255;rows=[]
        for t in sorted(queue):
            for p,b in queue[t].items():
                if b==-1:drive &= ~(1<<p)
                if b==1:value|=1<<p
                else:value&=~(1<<p)
            assert value&~drive==0
            if t>=barrier:assert drive==0x55 and value&0xaa==0
            rows.append(f'{t} {value:02x} {drive:02x}\n')
        return (str(len(rows))+'\n'+''.join(rows)).encode()
    return {'paired':build()}
if __name__=='__main__':
    assert __debug__
    h=verify()
    out=root/'draw'
    out.mkdir(mode=0o700)
    seed=os.urandom(32)
    stamp=dict(utc=utc(),seed=seed.hex(),lock_sha256=h,python=sys.version)
    (out/'seed.json').write_text(json.dumps(stamp,indent=2)+'\n')
    files=generate(seed)
    for name,b in files.items():(out/(name+'.txt')).write_bytes(b)
    (out/'inventory.json').write_text(json.dumps({n:digest(out/(n+'.txt')) for n in files},indent=1)+'\n')
    print('Single draw made after freeze',stamp['utc'], 'seed file digest',digest(out/'seed.json'))
