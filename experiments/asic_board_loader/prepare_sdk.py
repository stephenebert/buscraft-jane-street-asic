# SPDX-License-Identifier: Apache-2.0
"""Download pinned source for API-contract audit; never import a hardware SDK."""
import argparse,hashlib,io,json,sys,tarfile,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

def require(condition, message):
    if not condition:
        raise ValueError(message)

def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--source-cache',type=Path);a=p.parse_args()
    output=a.output.resolve();output.mkdir(parents=True,exist_ok=False)
    source_records=json.loads((ROOT/'demo/asic-startup/sources.json').read_text())['sources']
    records=[dict(url=r['raw_url'],path=r['path'],sha256=r['sha256']) for r in source_records if r['title'].startswith('SDK')]
    records+=json.loads((ROOT/'demo/asic-bringup/sdk-additional-sources.json').read_text())
    acquisitions=[]
    for r in records:
        destination=output/Path(r['path']).name
        if a.source_cache is not None:
            from experiments.release_integration.source_cache import acquire
            acquisitions.append(acquire(r['url'],destination,r['sha256'],a.source_cache))
        else:
            data=urllib.request.urlopen(r['url'],timeout=30).read()
            require(hashlib.sha256(data).hexdigest()==r['sha256'], 'SDK source hash differs: '+r['path'])
            destination.write_bytes(data)
    manifest=json.loads((ROOT/'demo/asic-bringup/microcotb-source.json').read_text())
    if a.source_cache is not None:
        acquisitions.append(acquire(manifest['url'],output/'microcotb.tar.gz',manifest['sha256'],a.source_cache))
        data=(output/'microcotb.tar.gz').read_bytes()
    else:
        data=urllib.request.urlopen(manifest['url'],timeout=30).read()
        require(hashlib.sha256(data).hexdigest()==manifest['sha256'], 'microcotb archive hash differs')
        (output/'microcotb.tar.gz').write_bytes(data)
    with tarfile.open(fileobj=io.BytesIO(data),mode='r:gz') as archive:
        members=archive.getmembers()
        require(len({member.name for member in members})==len(members), 'Duplicate SDK archive path')
        for member in members:
            target=(output/member.name).resolve()
            require(target.is_relative_to(output) and not Path(member.name).is_absolute()
                    and '..' not in Path(member.name).parts
                    and (member.isfile() or member.isdir()), 'Unsafe SDK archive member: '+member.name)
        archive.extractall(output)
    receipt=dict(sdk_sources=records,microcotb=manifest)
    if a.source_cache is not None:receipt['acquisitions']=acquisitions
    (output/'download-receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
if __name__=='__main__':main()
