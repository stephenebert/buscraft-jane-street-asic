#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Retain bounded sensor-path observations and verify their restored audit."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tarfile

ROOT=Path(__file__).resolve().parents[2]
PREFIX='application-sensor-paths-evidence'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path,data):
    with Path(path).open('x') as f:
        json.dump(data,f,indent=2,sort_keys=True);f.write('\n')


def safe_extract(archive,destination):
    destination=Path(destination);destination.mkdir(parents=True,exist_ok=False)
    seen=set();total=0
    with tarfile.open(archive,'r:gz') as tar:
        for member in tar:
            name=PurePosixPath(member.name);total+=member.size
            if (not member.isfile() or name.is_absolute() or '..' in name.parts or not name.parts or
                name.parts[0]!=PREFIX or member.name in seen or member.size>16*1024**2 or total>128*1024**2 or len(seen)>=10000):
                raise ValueError('unsafe archive member: '+member.name)
            seen.add(member.name)
            path=destination.joinpath(*name.parts);path.parent.mkdir(parents=True,exist_ok=True)
            with tar.extractfile(member) as source,path.open('xb') as target:
                shutil.copyfileobj(source,target)
    return destination/PREFIX


def package(run,audit,work,archive,verification):
    run,audit,work,archive,verification=map(Path,(run,audit,work,archive,verification))
    if archive.exists() or verification.exists():
        raise FileExistsError('choose fresh archive/receipt paths')
    local=json.loads(audit.read_text())
    if not local['passed'] or local['metrics']['partial'] or not local['metrics']['binary_bytes_verified']:
        raise ValueError('requires complete passing local binary audit')
    stage=work/'stage'/PREFIX;stage.mkdir(parents=True,exist_ok=False)
    def copy(source,name):
        if source.is_symlink() or not source.is_file():
            raise ValueError('regular source required: '+str(source))
        target=stage/name;target.parent.mkdir(parents=True,exist_ok=True)
        with target.open('xb') as t,source.open('rb') as s:
            shutil.copyfileobj(s,t)
    for path in sorted(run.rglob('*')):
        rel=path.relative_to(run)
        if not path.is_file() or 'rootfs' in rel.parts or '__pycache__' in rel.parts or path.suffix in ('.pyc','.vvp') or path.name=='initramfs.cpio.gz':
            continue
        if 'binaries' in rel.parts and path.name!='config':
            continue
        if path.name=='iio_max31855_fault_buffer_wrapped':
            continue
        copy(path,rel)
    copy(audit,Path('local-audit.json'))
    copy(ROOT/'test/test_application_sensor_paths.py',Path('tests/test_application_sensor_paths.py'))
    copy(ROOT/'docs/application-sensor-paths.md',Path('README.md'))
    copy(Path(__file__),Path('package.py'))
    with tarfile.open(ROOT/'results/max31855_linux_evidence.tar.gz','r:gz') as tar:
        for member in tar:
            if member.isfile() and member.name.startswith('max31855-linux-evidence/licenses/'):
                name=PurePosixPath(member.name)
                if '..' in name.parts or member.size>1024**2:
                    raise ValueError('invalid license')
                target=stage.joinpath(*name.parts[1:]);target.parent.mkdir(parents=True,exist_ok=True)
                with tar.extractfile(member) as s,target.open('xb') as t:
                    shutil.copyfileobj(s,t)
    manifest={}
    for path in sorted(stage.rglob('*')):
        if path.is_file():
            if path.read_bytes()[:4]==b'\x7fELF':
                raise ValueError('unexpected executable')
            manifest[str(path.relative_to(stage))]=dict(sha256=sha(path),bytes=path.stat().st_size)
    save(stage/'manifest.json',dict(files=manifest,excluded=['executables','rootfs','initramfs','compiled RTL simulation']))
    with archive.open('xb') as f,gzip.GzipFile(fileobj=f,mode='wb',mtime=0) as z,tarfile.open(fileobj=z,mode='w') as tar:
        for path in sorted(stage.rglob('*')):
            if path.is_file():
                info=tar.gettarinfo(str(path),arcname=PREFIX+'/'+str(path.relative_to(stage)))
                info.uid=info.gid=info.mtime=0;info.uname=info.gname='';info.mode=0o644
                with path.open('rb') as s:
                    tar.addfile(info,s)
    restored=safe_extract(archive,work/'restored')
    if {str(p.relative_to(restored)) for p in restored.rglob('*') if p.is_file()}!=set(manifest)|{'manifest.json'}:
        raise ValueError('restored file set differs')
    for name,record in manifest.items():
        if sha(restored/name)!=record['sha256'] or (restored/name).stat().st_size!=record['bytes']:
            raise ValueError('restored hash/size mismatch: '+name)
    command=[sys.executable,'-I','-B',str(restored/'source/experiments/application_sensor_paths/audit.py'),
             '--input',str(restored),'--output',str(work/'restored-audit.json'),'--observations-only']
    result=subprocess.run(command,capture_output=True,text=True)
    (work/'restored-audit.log').write_text(result.stdout+result.stderr)
    replay=json.loads((work/'restored-audit.json').read_text())
    if result.returncode or not replay['passed'] or replay['metrics']['cases']!=local['metrics']['cases']:
        raise ValueError('restored audit differs: '+result.stdout+result.stderr)
    for name,record in manifest.items():
        if sha(restored/name)!=record['sha256']:
            raise ValueError('replay changed observation: '+name)
    receipt=dict(schema='application-sensor-paths-restoration-v1',passed=True,archive_sha256=sha(archive),
                 archive_bytes=archive.stat().st_size,archive_files=len(manifest)+1,manifest_sha256=sha(restored/'manifest.json'),
                 command=command,local_audit_sha256=sha(audit),restored_audit_sha256=sha(work/'restored-audit.json'),
                 case_metrics_equal=True,local_binary_bytes_verified=True,archived_binary_bytes_verified=False)
    save(verification,receipt)
    return receipt

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('run','audit','work','archive','verification'):
        p.add_argument('--'+name,type=Path,required=True)
    a=p.parse_args();print(json.dumps(package(a.run,a.audit,a.work,a.archive,a.verification),indent=2))
