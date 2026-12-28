"""Additional timing replay. Same actual request bytes with no guest or response oracle."""
from trial import *
import re
def timed(home,run,j,sdf,g):
    work=home/(j['id']+'_'+sdf.stem)
    work.mkdir()
    case=run/j['id']
    req=case/'requests.txt'
    assert read(run/(j['id']+'.sealed'))['requests.txt']==dig(req)
    shutil.copyfile(D/'target.hex',work/'target.hex')
    args=[BIN/'vvp',D/'sim/timed.vvp','+SIZE=328','+H='+str(g['half']),'+OFFSET='+str(g['offset'])]
    start=time.monotonic()
    with wire_delay.verified_sdf(sdf) as view, req.open() as inp, (work/'sim.log').open('x') as log:
        subprocess.run(args+list(view.plusargs),stdin=inp,stdout=log,stderr=subprocess.STDOUT,cwd=work,check=True)
        measured=Path(view.guard_args[0].split('=')[1]).read_text().strip()
    lines=(work/'sim.log').read_text().splitlines()
    assert lines[-2]=='COMPLETE' and '$finish called' in lines[-1]
    warnings=[l for l in lines if l.startswith('SDF WARNING:')]
    assert len(warnings)==3044 and all(w.endswith('TIMINGCHECK not supported.') for w in warnings)
    results=[l for l in lines if l.startswith(('ARM ','RESULT ','READY','COMPLETE'))]
    assert results==(case/'sim.log').read_text().splitlines()
    assert len(lines)==len(results)+len(warnings)+1
    for i,edges in enumerate(check._rows(work/'pins.csv')):
        calls,times=check._decode(edges)
        assert calls==check._plan(g['drivers'][i],g['limits'][i],False)[0]
    rec=dict(view=sdf.stem,group=j['group'],source=j['id'],requests=dig(req),pins=dig(work/'pins.csv'),
        wire_ps=measured,log=dig(work/'sim.log'),warning_count=len(warnings),seconds=round(time.monotonic()-start,2))
    save(work/'verified.json',rec)
    print(work.name,'PASS',rec['seconds'],flush=True)
    return rec
def main():
    key=verify()
    run=D/sys.argv[1];home=D/sys.argv[2];home.mkdir()
    jobs=[j for j in key['jobs'] if j['model']=='rtl' and j['build']=='stock']
    assert len(jobs)==2
    for j in jobs:assert (run/(j['id']+'.sealed')).exists()
    views=sorted((D/'sim').glob('nom*.sdf'))
    assert len(views)==3
    wire_delay.calibrate()
    with ThreadPoolExecutor(max_workers=6) as pool:
        tasks=[pool.submit(timed,home,run,j,sdf,key['groups'][j['group']]) for j in jobs for sdf in views]
        records=[f.result() for f in as_completed(tasks)]
    verify()
    save(home/'replay.json',records)
if __name__=='__main__':main()
