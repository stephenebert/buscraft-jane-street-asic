#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Package one retained run and verify file identities; restore only safe members."""
import argparse
import hashlib
import json
from pathlib import Path
import tarfile


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def require(condition, message):
    if not condition:
        raise ValueError(message)

def package(folder,archive,index):
    folder,archive,index=map(Path,(folder,archive,index))
    require(folder.is_dir() and not archive.exists() and not index.exists(), 'Source missing or package output already exists')
    files={str(p.relative_to(folder)):sha(p) for p in sorted(folder.rglob('*')) if p.is_file()}
    require(files and not folder.is_symlink() and all(p.is_file() or p.is_dir() for p in folder.rglob('*'))
            and all(not p.is_symlink() for p in folder.rglob('*')), 'Package requires regular files and directories')
    with tarfile.open(archive,'w:gz') as tar:
        tar.add(folder,arcname=folder.name)
    record=dict(schema='stalled-host-evidence-v1',root=folder.name,
        archive_sha256=sha(archive),archive_bytes=archive.stat().st_size,files=files)
    index.write_text(json.dumps(record,indent=2)+'\n')
    return record

def restore(archive,index,destination):
    archive,index,destination=map(Path,(archive,index,destination))
    record=json.loads(index.read_text())
    require(sha(archive)==record['archive_sha256'] and archive.stat().st_size==record['archive_bytes'], 'Archive identity differs')
    require(not destination.exists(), 'Restoration output already exists')
    destination.mkdir(parents=True)
    with tarfile.open(archive,'r:gz') as tar:
        members=tar.getmembers()
        for item in members:
            path=Path(item.name)
            require(not path.is_absolute() and '..' not in path.parts, 'Unsafe archive path')
            require(path.parts and path.parts[0]==record['root'], 'Archive root differs')
            require(item.isfile() or item.isdir(), 'No links or special archive entries')
        require(len({i.name for i in members})==len(members), 'Duplicate archive path')
        tar.extractall(destination)
    folder=destination/record['root']
    actual={str(p.relative_to(folder)):sha(p) for p in folder.rglob('*') if p.is_file()}
    require(actual==record['files'], 'Restored files differ')
    return folder

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('operation',choices=['package','restore'])
    p.add_argument('--folder',type=Path);p.add_argument('--archive',type=Path,required=True)
    p.add_argument('--index',type=Path,required=True);p.add_argument('--destination',type=Path)
    a=p.parse_args()
    if a.operation=='package':
        r=package(a.folder,a.archive,a.index);print(json.dumps({k:v for k,v in r.items() if k!='files'}))
    else:print(restore(a.archive,a.index,a.destination))
if __name__=='__main__':main()
