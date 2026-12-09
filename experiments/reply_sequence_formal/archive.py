#!/usr/bin/env python3
"""Package the retained local attempts, or restore and verify the evidence."""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[2]
NAME = 'reply-sequence-decision-evidence'
ATTEMPTS = [f'reply-sequence-formal-20261030-0{i}' for i in (1,2,3)]
ATTEMPTS += ['reply-sequence-formal-offline-20261030-01']


def need(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True)+'\n')


def pack(output, staging):
    need(not output.exists() and not staging.exists(), 'preserve previous package and staging')
    payload = staging/NAME
    payload.mkdir(parents=True)
    for attempt in ATTEMPTS:
        shutil.copytree(ROOT/'build'/attempt, payload/'attempts'/attempt)
    for name in ('verify.py', 'archive.py', 'README.md', 'PLAN.md'):
        path = payload/'tools'/name
        path.parent.mkdir(exist_ok=True)
        shutil.copyfile(ROOT/'experiments/reply_sequence_formal'/name, path)
    summary = json.loads((payload/'attempts'/ATTEMPTS[2]/'verified.json').read_text())
    need(summary['status'] == 'passed', 'accepted verification receipt required')
    save(payload/'summary.json', summary)
    files = {str(p.relative_to(payload)): sha(p) for p in sorted(payload.rglob('*')) if p.is_file()}
    save(payload/'manifest.json', dict(schema='buscraft-reply-decision-archive-v1', files=files,
                                      accepted_attempt=ATTEMPTS[2], retained_attempts=ATTEMPTS))
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('wb') as raw, gzip.GzipFile(filename='',mode='wb',fileobj=raw,mtime=0) as gz:
        with tarfile.open(fileobj=gz,mode='w') as archive:
            for path in sorted(payload.rglob('*')):
                if not path.is_file():
                    continue
                data = path.read_bytes()
                info = tarfile.TarInfo(str(path.relative_to(staging)))
                info.size=len(data);info.mode=0o644;info.mtime=0
                archive.addfile(info,io.BytesIO(data))
    receipt=dict(archive=str(output),sha256=sha(output),bytes=output.stat().st_size,
                 files=len(files),manifest_sha256=sha(payload/'manifest.json'))
    print(json.dumps(receipt,sort_keys=True))


def restore(archive, expected, output):
    need(not output.exists(), 'choose a fresh restoration directory')
    need(sha(archive)==expected, 'archive SHA-256 differs')
    output.mkdir(parents=True)
    seen=set()
    with tarfile.open(archive,'r:gz') as packed:
        for member in packed.getmembers():
            relative=PurePosixPath(member.name)
            need(not relative.is_absolute() and '..' not in relative.parts and relative.parts[0]==NAME,
                 'unsafe archive path')
            need(member.isfile() and member.name not in seen, 'nonregular or duplicate archive member')
            seen.add(member.name)
            target=output.joinpath(*relative.parts);target.parent.mkdir(parents=True,exist_ok=True)
            with packed.extractfile(member) as source, target.open('xb') as destination:
                shutil.copyfileobj(source,destination)
    payload=output/NAME
    manifest=json.loads((payload/'manifest.json').read_text())
    actual={str(p.relative_to(payload)) for p in payload.rglob('*') if p.is_file()}
    need(actual==set(manifest['files'])|{'manifest.json'}, 'manifest file inventory differs')
    need(all(sha(payload/path)==digest for path,digest in manifest['files'].items()), 'manifest hash differs')
    script=payload/'tools/verify.py'
    result=subprocess.run([sys.executable,'-B',str(script),'--input',str(payload/'attempts'/manifest['accepted_attempt']),
                           '--output',str(output/'verified-restored.json')],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    (output/'verification.log').write_text(result.stdout)
    need(result.returncode==0, 'restored verifier failed; see verification.log')
    receipt=dict(status='passed',archive_sha256=expected,files=len(manifest['files']),
                 manifest_sha256=sha(payload/'manifest.json'),verifier_sha256=sha(script),
                 verified_receipt_sha256=sha(output/'verified-restored.json'))
    save(output/'restore-receipt.json',receipt)
    print(json.dumps(receipt,sort_keys=True))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='action',required=True)
    p=sub.add_parser('pack');p.add_argument('--output',type=Path,required=True);p.add_argument('--staging',type=Path,required=True)
    p=sub.add_parser('restore');p.add_argument('--archive',type=Path,required=True);p.add_argument('--sha256',required=True);p.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.action=='pack':pack(args.output.resolve(),args.staging.resolve())
    else:restore(args.archive.resolve(),args.sha256,args.output.resolve())


if __name__=='__main__':
    main()
