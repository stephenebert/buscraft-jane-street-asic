#!/usr/bin/env python3
"""Package unchanged observations with a standalone copy of the review tools."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.identity_regression.run import need, sha, save


def package(source, output):
    source, output = Path(source).resolve(), Path(output).resolve()
    need(source.is_dir() and not output.exists() and source not in output.parents,
         'choose a new output outside the raw packet')
    output.mkdir(parents=True)
    stage = output/'full-linux-01'
    stage.mkdir()
    omitted = []
    for path in sorted(source.rglob('*')):
        relative = path.relative_to(source)
        if 'rootfs' in relative.parts:
            if relative.name == 'rootfs':
                omitted.append(dict(path=str(relative)+'/', reason='redundant expanded boot tree; exact boot bytes retained in initramfs.cpio.gz'))
            continue
        if path.is_file():
            if path.suffix == '.vvp':
                omitted.append(dict(path=str(relative), reason='compiled simulation; source, build command and raw observations retained',
                                    size=path.stat().st_size, sha256=sha(path)))
                continue
            need(not path.is_symlink(), 'unexpected raw evidence symlink: '+str(relative))
            target = stage/relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
    # Keep the pre-execution source untouched. This distinct tree contains the
    # later verifier and the corrected negative-case classifier, clearly labeled.
    review = stage/'review-tools'
    shutil.copytree(stage/'source', review)
    for path in Path(__file__).parent.iterdir():
        if path.is_file():
            shutil.copyfile(path, review/'experiments/reply_sequence_acquisition'/path.name)
    (stage/'READ-ME.txt').write_text('''Full Linux acquisition evidence, 30 October 2026.

Original launch.json and linux-result.json retain failed aggregate status and
exit code 1. All five boots completed. The separate independent verification
explains the omitted-arm classification correction. No successful second full
execution is claimed.

source/ is the unchanged pre-execution snapshot. review-tools/ is a separate
copy with the subsequent verifier and negative-case classifier correction.
packet-manifest.json inventories every included file and explicitly lists
omissions. Expanded rootfs trees are redundant with retained initramfs files.

From any working directory, using an absolute packet path:
python3 -B /path/full-linux-01/review-tools/experiments/reply_sequence_acquisition/verify.py --input /path/full-linux-01 --review-completed-attempt --output /path/new-verification.json

This needs only Python for re-auditing. A fresh Linux execution additionally
needs the pinned local Docker runtime described in the experiment README.
''')
    manifest = {str(path.relative_to(stage)): dict(size=path.stat().st_size, sha256=sha(path))
                for path in sorted(stage.rglob('*')) if path.is_file()}
    save(stage/'packet-manifest.json', dict(files=manifest, omissions=omitted,
         original_evidence_unmodified=True, review_tools_scope='separate post-execution audit tooling'))
    archive = output/'linux-acquisition-evidence.tar.gz'
    with archive.open('wb') as raw, gzip.GzipFile(filename='', mode='wb', fileobj=raw, mtime=0) as packed:
        with tarfile.open(fileobj=packed, mode='w|') as tar:
            for path in sorted(stage.rglob('*')):
                if not path.is_file():
                    continue
                info = tar.gettarinfo(str(path), arcname='full-linux-01/'+str(path.relative_to(stage)))
                info.uid = info.gid = info.mtime = 0
                info.uname = info.gname = ''
                with path.open('rb') as stream:
                    tar.addfile(info, stream)
    restored = output/'restored'
    restored.mkdir()
    with tarfile.open(archive, 'r:gz') as tar:
        for member in tar:
            path = Path(member.name)
            need(member.isfile() and not path.is_absolute() and '..' not in path.parts, 'unsafe archive member')
            target = restored/path
            target.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(member) as stream, target.open('wb') as destination:
                shutil.copyfileobj(stream, destination)
    packet = restored/'full-linux-01'
    actual = {str(path.relative_to(packet)): dict(size=path.stat().st_size, sha256=sha(path))
              for path in packet.rglob('*') if path.is_file() and path.name != 'packet-manifest.json'}
    need(actual == manifest, 'restored file manifest differs')
    need(sha(packet/'packet-manifest.json') == sha(stage/'packet-manifest.json'), 'restored manifest bytes differ')
    command = [sys.executable, '-B', str(packet/'review-tools/experiments/reply_sequence_acquisition/verify.py'),
               '--input', str(packet), '--review-completed-attempt', '--output', str(output/'restored-verification.json')]
    with (output/'restore-verification.log').open('x') as log:
        subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True)
    result = dict(status='passed', archive=archive.name, archive_bytes=archive.stat().st_size,
        archive_sha256=sha(archive), packet_manifest_sha256=sha(stage/'packet-manifest.json'),
        files=len(manifest), omitted=omitted, restored_verification_sha256=sha(output/'restored-verification.json'),
        restore_command=command)
    save(output/'package-result.json', result)
    (output/'SHA256SUMS').write_text(sha(archive)+'  '+archive.name+'\n')
    return result


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    print(json.dumps(package(args.input, args.output)))
