"""Fetch exact public upstream inputs into a new experiment output directory."""
import argparse
import concurrent.futures
import hashlib
import json
from pathlib import Path
import sys
import urllib.request

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from experiments.mcp23017_autonomous.native import SOURCES

KERNEL_REV='50bdc4d44110acb5f45670227b16b9fbbaf08527'
KERNEL_SHA='ed4d93d76fcab65e489069efb987bd0dc375d8a6b6a721a9d4c7e8039389c52c'
COMPANIONS={'pinctrl-mcp23s08.h':'77fafe1e402c3fa7a4168404fca547eb7fa7290f311c13480155c5229ca0b343',
            'pinctrl-mcp23s08_i2c.c':'f1f1dc842a5ad62b1afe24cf110de72bce361947173af2761b103efceebc13ea'}


def fetch(url,destination,expected):
    with urllib.request.urlopen(url,timeout=60) as source,destination.open('xb') as output:
        while True:
            block=source.read(1024*1024)
            if not block:break
            output.write(block)
    actual=hashlib.sha256(destination.read_bytes()).hexdigest()
    if actual!=expected:raise ValueError('upstream hash mismatch: '+url)
    return dict(url=url,sha256=actual,bytes=destination.stat().st_size)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source-cache', type=Path)
    args = parser.parse_args()
    def get(url, destination, expected):
        if args.source_cache is None:
            return fetch(url, destination, expected)
        from experiments.release_integration.source_cache import acquire
        return acquire(url, destination, expected, args.source_cache)
    output=ROOT/'build/linux-integration-01'
    output.mkdir(parents=True,exist_ok=False)
    plan=ROOT/'experiments/linux_integration/plan.json'
    (output/'plan-freeze.json').write_text(json.dumps({'plan_sha256':hashlib.sha256(plan.read_bytes()).hexdigest(),
        'status':'declared_before_first_execution'},indent=2)+'\n')
    kernel=get('https://codeload.github.com/torvalds/linux/tar.gz/'+KERNEL_REV,
                 output/'linux-50bdc4d.tar.gz',KERNEL_SHA)
    (output/'kernel-download.json').write_text(json.dumps(kernel,indent=2)+'\n')
    upstream=output/'upstream';upstream.mkdir()
    jobs=[]
    for variant,spec in SOURCES.items():
        directory=upstream/variant;directory.mkdir()
        for name,expected in {'pinctrl-mcp23s08.c':spec[2],**COMPANIONS}.items():
            jobs.append((variant,spec[1],name,expected,directory/name))
    def one(job):
        variant,revision,name,expected,dest=job
        item=get(f'https://raw.githubusercontent.com/torvalds/linux/{revision}/drivers/pinctrl/{name}',dest,expected)
        item.update(variant=variant,revision=revision,file=name)
        return item
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:items=list(pool.map(one,jobs))
    (upstream/'manifest.json').write_text(json.dumps(items,indent=2)+'\n')
    print('Verified pinned Linux archive and nine driver source files.')


if __name__=='__main__':main()
