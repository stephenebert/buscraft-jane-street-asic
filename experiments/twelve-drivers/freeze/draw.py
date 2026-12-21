import json,hashlib,sys
from pathlib import Path
here=Path(__file__).resolve().parent
def draw(path):
    payload=json.loads(Path(path).read_bytes())
    rnd=int((here/'round.txt').read_text())
    assert payload['round']==rnd
    sig=bytes.fromhex(payload['signature'])
    assert len(sig)==48
    seed=hashlib.sha256(sig).digest()
    pool=(here/'pool.txt').read_text().splitlines()
    assert len(set(pool))==len(pool)==24 and not set(pool).intersection((here/'excluded.txt').read_text().splitlines())
    ranks=sorted((hashlib.sha256(seed+name.encode('ascii')).hexdigest(),name) for name in pool)
    return dict(round=rnd,seed=seed.hex(),selected=[name for _,name in ranks[:12]],ranks=ranks)
if __name__=='__main__': print(json.dumps(draw(sys.argv[1]),indent=2))
