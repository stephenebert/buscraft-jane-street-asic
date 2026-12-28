import os, sys, time, json, shutil, subprocess, hashlib
from pathlib import Path
from contextlib import contextmanager
from sim.run import command
from linux.adapter import scan
ROOT=Path(__file__).resolve().parent
def sig(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def writejson(p,obj):p.write_text(json.dumps(obj,indent=2,sort_keys=True)+'\n')
@contextmanager
def active(work,model,training):
    work.mkdir(mode=0o700,parents=True)
    s0=time.monotonic()
    def report(s):print(work.name,round(time.monotonic()-s0,2),s,flush=True)
    extra=[]
    for stem in ('learn','left','right'):
        src=ROOT/'images'/(stem+'.hex')
        shutil.copyfile(src,work/src.name)
        extra.append('+'+stem.upper()+'='+str(len(src.read_text().splitlines())))
    shutil.copyfile(ROOT/'data'/(training+'.txt'),work/'train.txt')
    writejson(work/'inputs.json',dict(model=model,training=training,utc=time.strftime('%Y-%m-%d %H:%M:%S',time.gmtime()),files={p.name:sig(p) for p in [ROOT/'bench.sv',ROOT/'sim/build.json',ROOT/'firmware.py',ROOT/'trial.py',*work.glob('*.hex'),work/'train.txt']}))
    with command(model) as args, (work/'sim.log').open('w') as log,(work/'requests.txt').open('w') as req:
        c=subprocess.Popen(args+extra,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,bufsize=1,text=True,cwd=work)
        seq=0;warnings=0;heard=0
        def read():
            nonlocal warnings,heard
            for line in c.stdout:
                log.write(line)
                if line.startswith('SDF WARNING:') and line.strip().endswith('TIMINGCHECK not supported.'):
                    warnings+=1;continue
                log.flush()
                if line.startswith('HEARD '):
                    heard=int(line.split()[1])
                    report(line.strip());continue
                if line.startswith(('SLOT ','READY','COMPLETE')):return line.strip()
                if 'FATAL' in line or 'ERROR' in line:raise RuntimeError(line)
            raise RuntimeError('Exit %s'%c.wait())
        def exchange(op,mask,alt=0):
            nonlocal seq
            seq+=1
            mode={'R':2,'1':1,'0':0}[op]
            msg=f'{seq} {mode} {mask} {alt}'
            print(msg,file=req,flush=True);print(msg,file=c.stdin,flush=True)
            reply=read().split()
            assert reply[0]=='SLOT' and reply[1:5]==msg.split() and reply[5] in ('0','1'),reply
            if seq%40==0:report('slot '+str(seq))
            return int(reply[5])
        try:
            assert read()=='READY' and heard==404
            assert warnings==(0 if model=='rtl' else 3044),warnings
            report('ready')
            yield exchange
            print('0 0 0 0',file=c.stdin,flush=True)
            assert read()=='COMPLETE'
            log.write(c.stdout.read())
            assert c.wait()==0
            guard=next((Path(a.split('=',1)[1]).read_text().strip() for a in args if a.startswith('+WIRE_PROOF=')),None)
        finally:
            if c.poll() is None:c.kill();c.wait()
    writejson(work/'complete.json',dict(slots=seq,seconds=round(time.monotonic()-s0,3),wire_ps=guard,warnings=warnings,files={p.name:sig(p) for p in work.iterdir() if p.is_file()}))
    report('complete')
def search(ask,prefer):
    assert ask('R')==0
    for bit in '00001111':assert ask(bit)==int(bit)
    n=0
    for j in range(64):
        a=ask('1');b=ask('1')
        assert not a*b,(j,a,b)
        direction=prefer if a==b else a
        assert ask(str(direction))==direction
        n|=direction<<j
    return '%016x'%n
def run(tag,training):
    work=ROOT/'runs'/tag
    with active(work,'rtl',training) as exchange:
        for mask in (3,2,1,0):
            result=scan(lambda op:exchange(op,mask),work/('linux%d'%mask))
            print('LINUX',mask,result,flush=True)
            writejson(work/('found%d.json'%mask),result)
        first=int(training=='train')
        rev=[search(lambda op:exchange(op,3,1),d) for d in (first,1-first)]
        print('REVERSE',rev,flush=True)
        writejson(work/'reverse.json',rev)
def replay(tag,source,model,mask):
    work=ROOT/'runs'/tag
    inp=ROOT/'runs'/source
    req=inp/'requests.txt'
    assert sig(req)==json.loads((inp/'complete.json').read_text())['files']['requests.txt']
    with active(work,model,'train') as exchange:
        for row in req.read_text().splitlines():
            seq,mode,m,t=map(int,row.split())
            if m==int(mask) and not t:exchange('01R'[mode],m)
    writejson(work/'replayed.json',dict(source=source,requests=sig(req),mask=mask))
if __name__=='__main__':
    if sys.argv[1]=='run':run(*sys.argv[2:])
    else:replay(*sys.argv[2:])
