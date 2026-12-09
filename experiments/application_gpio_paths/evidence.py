# SPDX-License-Identifier: Apache-2.0
"""Portable source/observation packet; executable boot bytes are excluded."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

ROOT=Path(__file__).resolve().parents[2]
OLD_BOOT_CHECK='''                require(base.sha(case/'initramfs.cpio.gz')==execution['initramfs_sha256'],'initramfs digest differs')
                archive=base.cpio_files(gzip.decompress((case/'initramfs.cpio.gz').read_bytes()))
                for name,digest in expected.items():
                    require(hashlib.sha256(archive[name]).hexdigest()==digest==base.sha(case/'rootfs'/name),'wrong actual boot bytes: '+name)
'''


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def pack(directory,archive):
    directory=Path(directory);archive=Path(archive)
    if archive.exists():raise ValueError('refusing existing packet')
    paths=[]
    for path in directory.rglob('*'):
        if not path.is_file() or path.is_symlink():continue
        relative=path.relative_to(directory)
        if any(x in relative.parts for x in ('rootfs','sim_build','artifacts','__pycache__')):continue
        if path.suffix in ('.ko','.o','.cmd','.gz'):continue
        if path.suffix not in ('.json','.py','.c','.h','.inc','.log','.txt','.md','.sh','.xml','.patch','.v') and path.name not in ('Kbuild','LICENSE','NOTICE','LICENSE.GPL-2.0'):continue
        paths.append(path)
    index=dict(schema='application-gpio-paths-packet-v1',verifier_sha256=sha(__file__),
        files={p.relative_to(directory).as_posix():dict(sha256=sha(p),bytes=p.stat().st_size) for p in sorted(paths)},
        omitted='All executable kernel, module, fixture, guest, compiled-control, initramfs and rootfs bytes. Their digests and local full-audit result remain recorded.')
    index_path=directory/'observation-packet-index.json'
    with index_path.open('x') as stream:stream.write(json.dumps(index,indent=2)+'\n')
    with tarfile.open(archive,'w:gz') as tar:
        for path in paths+[index_path]:tar.add(path,arcname='application-gpio-paths/'+path.relative_to(directory).as_posix(),recursive=False)
    return dict(path=str(archive),sha256=sha(archive),bytes=archive.stat().st_size,files=len(paths)+1)


VERIFY_CODE='''
import hashlib,json,sys
from pathlib import Path
def require(ok,message):
 if not ok:raise ValueError(message)
p=Path(sys.argv[1]);old_boot_check=sys.argv[2]
freeze=json.loads((p/'freeze.json').read_text())
source=p/'sources/experiments/application_gpio_paths/audit.py'
code=source.read_text()
require(hashlib.sha256(source.read_bytes()).hexdigest()==freeze['sources']['experiments/application_gpio_paths/audit.py'],'wrong frozen full auditor')
old="for group in ('binaries','build_files'):"
require(code.count(old)==1 and code.count(old_boot_check)==1,'omitted-boot check anchors differ')
code=code.replace(old,"for group in ('build_files',):",1).replace(old_boot_check,'',1)
namespace={'__name__':'application_gpio_paths_reaudit','__file__':str(source)}
exec(compile(code,'explicit-omitted-boot-byte-adapter','exec'),namespace)
report=namespace['audit'](p)
require(report==json.loads((p/'audit.json').read_text()),'source/observation re-audit differs from original full audit')
controls=json.loads((p/'handler-controls/report.json').read_text())
require(controls['status']=='passed' and controls['cases']==2063 and controls['failures']==[],'compiled control report differs')
for saved,original in [('driver_irq.inc','driver_irq.c'),('cdev_event_level.inc','cdev_event_level.c'),('harness.c','control_harness.c')]:
 raw=(p/'handler-controls'/saved).read_bytes()
 require(hashlib.sha256(raw).hexdigest()==controls['source_sha256'][saved],'control source hash differs')
 require(raw==(p/'sources/experiments/both_edge_repair'/original).read_bytes(),'control source differs from frozen candidate')
cases=json.loads((p/'handler-controls/cases.json').read_text());rows=(p/'handler-controls/raw.txt').read_text().splitlines()
require(len(cases)==len(rows)==2063,'control inventory differs')
for case,row in zip(cases,rows):
 expected=' '.join(map(str,[case['cached'],case['reads'],len(case['events']),len(case['events'])*4]))+''.join(f' {pin}:{level}' for pin,level in case['events'])
 require(row==expected,'retained compiled control disagrees: '+case['name'])
print(json.dumps(dict(status='passed',qualified_cases=report['qualified_cases'],complete_uart_frames=report['complete_uart_frames'],
 candidate_requirements=report['candidate_requirements'],requirement_mismatches=report['requirement_mismatches'],
 original_full_auditor_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
 observation_adapter_sha256=hashlib.sha256(code.encode()).hexdigest(),
 boot_binary_bytes_rechecked=False,source_derivations_and_wire_observations_rechecked=True,
 adapter_scope='Only actual omitted binary-file hashing and cpio/rootfs member byte checks are skipped. All source derivation, declaration, receipt, command, wire, ordered-event, live-value and UART checks are retained.')))
'''


def verify(archive):
    archive=Path(archive)
    with tempfile.TemporaryDirectory(prefix='application-gpio-paths-verify-') as temp:
        destination=Path(temp)
        with tarfile.open(archive,'r:gz') as tar:
            members=tar.getmembers();names=[m.name for m in members]
            if len(set(names))!=len(names):raise ValueError('duplicate packet entry')
            for m in members:
                path=Path(m.name)
                if not m.isfile() or path.is_absolute() or '..' in path.parts or not path.parts or path.parts[0]!='application-gpio-paths':raise ValueError('unsafe packet entry')
            tar.extractall(destination)
        restored=destination/'application-gpio-paths';index=json.loads((restored/'observation-packet-index.json').read_text())
        if index['verifier_sha256']!=sha(__file__):raise ValueError('packet verifier version differs')
        wanted=set(index['files'])|{'observation-packet-index.json'}
        if {p.relative_to(restored).as_posix() for p in restored.rglob('*') if p.is_file()}!=wanted:raise ValueError('packet inventory differs')
        for name,record in index['files'].items():
            path=restored/name
            if sha(path)!=record['sha256'] or path.stat().st_size!=record['bytes']:raise ValueError('packet digest differs: '+name)
        # The only Python executed from the packet must also be the currently
        # installed, independently reviewable repository source. Metadata and
        # C source snapshots may legitimately predate documentation edits.
        for path in (restored/'sources').rglob('*.py'):
            relative=path.relative_to(restored/'sources')
            if sha(path)!=sha(ROOT/relative):raise ValueError('executed Python source differs from current repository: '+str(relative))
        result=subprocess.run([sys.executable,'-B','-c',VERIFY_CODE,str(restored),OLD_BOOT_CHECK],cwd=restored/'sources',capture_output=True,text=True)
        if result.returncode:raise ValueError('source/observation verification failed: '+result.stderr[-4000:])
        return dict(schema='application-gpio-paths-packet-verification-v1',archive_sha256=sha(archive),files=len(wanted),**json.loads(result.stdout))


if __name__=='__main__':
    parser=argparse.ArgumentParser();sub=parser.add_subparsers(dest='command',required=True)
    p=sub.add_parser('pack');p.add_argument('directory',type=Path);p.add_argument('archive',type=Path)
    p=sub.add_parser('verify');p.add_argument('archive',type=Path);p.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.command=='pack':report=pack(args.directory,args.archive)
    else:
        report=verify(args.archive)
        with args.output.open('x') as stream:stream.write(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report))
