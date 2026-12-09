#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Validate a fresh consolidated run and export source plus observed evidence.

The earlier nine-chapter package remains intact. New Linux executables,
initramfs, SDK/kernel archives and tool binaries are regenerated from documented
sources; they are omitted from this distribution and itemized by digest.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tools import package_final_release as legacy


def require(value,message):
    if not value:raise ValueError(message)
def sha(path):return legacy.sha(path)
def save(path,value):path.write_text(json.dumps(value,indent=2,sort_keys=True)+'\n')
def load(path):return json.loads(path.read_text())

def export_reason(relative,path):
    """Only source, observations and receipts travel in the new supplement."""
    parts=Path(relative).parts
    if 'rootfs' in parts:return 'generated guest filesystem; kernel/BusyBox/native executables regenerated'
    if path.is_symlink():return 'generated tool or filesystem symlink; regenerated'
    if 'tools' in parts and parts[0]=='tools':return 'runtime toolchain cache; supplied by pinned runtime recipe'
    if path.name=='race-fix-disassembly.txt':
        return 'generated module disassembly; digest and checked mutex offset retained in provenance report'
    if path.name in ('pi4-base.dts','merged.dts','cpp.stdout','merged-dts.stdout'):
        return 'generated device-tree view; resolved observations and original source references retained'
    if path.name.endswith(('.tar.gz','.tar.xz','.tgz','.cpio.gz','.dtb','.dtbo')):
        return 'downloaded archive or generated binary; hash retained and regenerated'
    if path.name.endswith(('.o','.ko','.mod','.cmd','.vvp')) or path.name in ('simulation.vvp',):
        return 'compiled execution product; hash retained and regenerated'
    if path.is_file():
        with path.open('rb') as f:magic=f.read(4)
        if magic==b'\x7fELF' or path.name=='Image':return 'kernel/native executable; corresponding build recipe retained'
    return None


def validate_supplement(run,commit,hashes):
    completion=load(run/'completion.json');declaration=load(run/'declaration.json')
    require(completion['status']=='passed' and completion['source_commit']==commit and
            declaration['source_commit']==commit and declaration['fresh_runtime'] is True and
            declaration['no_preexisting_build_inputs'] is True,'Exact clean source/fresh setup not established')
    require(completion['source_tree']==legacy.git('rev-parse','HEAD^{tree}').decode().strip(),'Tree differs')
    for path,key in [('reviewer/result/report.json','reviewer_report_sha256'),
                     ('linux-build/linux-release-01/report.json','linux_report_sha256'),('index.html','landing_sha256')]:
        require(sha(run/path)==completion[key],'Completion digest mismatch: '+path)
    commands=load(run/'commands.json')
    require(commands and all(c['returncode']==0 for c in commands),'Failed command in consolidated run')
    byname={c['name']:c for c in commands}
    require(len(byname)==len(commands),'Duplicated phase command')
    require('--fresh-runtime' in byname['reviewer']['command'] and '--no-cache' in byname['linux-runtime-build']['command'],'Fresh builds missing')
    image=load(run/'linux-image.json')[0]
    binding=load(run/'runtime-binding.json')
    require(image['Id']==completion['linux_image']==binding['linux_image'],'Supplemental image differs')
    require(binding['base_image']==completion['base_image'] and binding['base_fresh_runtime'] and binding['linux_build_cache_disabled'],'Runtime parent binding mismatch')
    require(binding['base_manifest_sha256']==hashes['demo/reviewer/runtime-manifest.json'] and
            binding['extension_dockerfile_sha256']==hashes['experiments/release_integration/Dockerfile'],'Runtime recipe differs')
    config=load(run/'linux-container.json')[0]
    require(config['Image']==image['Id'] and config['HostConfig']['NetworkMode']=='none' and config['HostConfig']['ReadonlyRootfs'],'Offline runtime binding missing')
    final=load(run/'linux-final.json')[0]
    require(final['State']['ExitCode']==0 and final['Id']==config['Id'],'Supplementary execution failed')
    lifecycle=load(run/'lifecycle.json')
    require(lifecycle['failure'] is None and all(x['returncode']==0 for x in lifecycle['containers']),'Incomplete wrapper cleanup')
    # Validate the runner's independently audited data and all bound artifacts.
    from experiments.release_integration.run import validate_release
    report=validate_release(run/'linux-build/linux-release-01',build_root=run/'linux-build',source_root=ROOT)
    require(report['source_commit']==commit,'Supplemental source revision differs')
    for name,h in report['source_sha256'].items():require(hashes.get(name)==h,'Supplemental source differs: '+name)
    return completion,report


def package(args):
    run=args.run.resolve();out=args.output.resolve();physical=args.physical_supplement.resolve()
    require(not out.exists(),'Output exists; preserved unchanged')
    require(not legacy.git('status','--porcelain','--untracked-files=all').strip(),'Committed source must be clean')
    commit=legacy.git('rev-parse','HEAD').decode().strip()
    paths=legacy.git('ls-files','-z').decode().rstrip('\0').split('\0')
    hashes={name:sha(ROOT/name) for name in paths}
    # Validate the intact nine-chapter contract before creating package output.
    legacy.validate_run(run/'reviewer',commit,hashes)
    completion,supp=validate_supplement(run,commit,hashes)
    out.mkdir(parents=True,exist_ok=False)
    subprocess.run([sys.executable,'-B',str(ROOT/'tools/package_final_release.py'),
        '--reviewer-run',str(run/'reviewer'),'--physical-supplement',str(physical),
        '--output',str(out/'legacy-validation')],check=True,cwd=ROOT)
    stage=out/'release';shutil.copytree(out/'legacy-validation/release',stage)
    (stage/'MANIFEST.json').unlink()
    bound={name.removeprefix('build/'):digest for name,digest in supp['artifact_sha256'].items()}
    bound['linux-release-inputs.json']=supp['prepared_inputs_sha256']
    prepared=load(run/'linux-build/linux-release-inputs.json')
    for phase in prepared['phases']:
        require(phase['returncode']==0,'Failed source preparation phase')
        bound[phase['log'].removeprefix('build/')]=phase['log_sha256']
    bound['linux-release-01/report.json']=completion['linux_report_sha256']
    rendered=load(run/'linux-chapter.log')
    require(rendered['renderer_sha256']==hashes['demo/reviewer/linux_bringup_page.py'] and
            rendered['report_sha256']==completion['linux_report_sha256'] and
            not rendered['historical_layout_preview'],'Linux renderer binding differs')
    bound['linux-release-01/index.html']=rendered['sha256']
    omissions={};exported={}
    for path in sorted((run/'linux-build').rglob('*')):
        if path.is_dir() and not path.is_symlink():continue
        relative=path.relative_to(run/'linux-build').as_posix();legacy.safe(relative)
        require(path.is_file() or path.is_symlink(),'Nonregular evidence: '+relative)
        reason=export_reason(relative,path)
        if reason:
            omissions[relative]=dict(reason=reason,symlink=path.is_symlink(),bound_in_report=relative in bound)
            if path.is_symlink():omissions[relative]['target']=os.readlink(path)
            else:omissions[relative].update(sha256=sha(path),bytes=path.stat().st_size)
            continue
        require(path.is_file(),'Nonregular evidence: '+relative)
        require(relative in bound and sha(path)==bound[relative],'Unbound or altered supplemental export: '+relative)
        dest=stage/'linux-build'/relative;dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(path,dest);require(sha(path)==sha(dest),'Evidence changed during copy')
        exported[relative]=sha(dest)
    save(stage/'LINUX-EXPORT.json',dict(schema='linux-source-observation-export-v1',source_commit=commit,
        binary_products_distributed=False,files=exported,omitted=omissions,
        explanation='Full run validated before export; listed execution products are rebuilt, not included. Report hashes identify those original products.'))
    (stage/'setup').mkdir()
    for path in sorted(run.iterdir()):
        if path.is_file():shutil.copy2(path,stage/'setup'/path.name)
    shutil.copy2(run/'index.html',stage/'index.html')
    # The landing uses reviewer/... and linux-build/... paths, retained above.
    branch=legacy.git('symbolic-ref','--short','HEAD').decode().strip()
    (stage/'README.md').write_text(f'''# Protocol emulator ASIC: consolidated private handoff

Exact tested source: `{commit}`. Start with [the reviewer overview](index.html).
The nine original reviewer chapters and the full Linux/bring-up supplement
were freshly executed from separate clean clones of this exact commit. Both
runtime recipes rebuilt with Docker build caching disabled. Pinned base-image
blobs may be reused by Docker; no old simulator image, kernel build, source
cache or experiment output was mounted into these runs.

The supplement builds its kernel from a newly downloaded pinned source archive
in a newly created Docker volume. Its execution is offline. It covers full
Linux driver behavior, current MCP pin setup, the host module, Pi device-tree
bindings, manual and continuous board controllers, and modeled board delays.
These are separate bounded simulations, not a complete physical Pi/RP/ASIC run.
Final shuttle identities/electrical limits and hardware measurements remain pending.

## Reproduce

Prerequisites: Python3, Bash, Git and local Docker on the tested Apple-silicon
macOS host with a Linux ARM64 container, network access for pinned setup downloads, and enough
space for a fresh toolchain, Linux build and traces (allow 10GB).

```sh
git clone --branch {branch} source.bundle reproduced-source
cd reproduced-source
git checkout --detach {commit}
./demo/submission/run.sh --fresh-runtime --output "$PWD/build/consolidated-new"
```

[Complete instructions](source/demo/submission/README.md) define setup and
acceptance. `source/` is a reading copy; use the full-history bundle to run.
[Setup receipts](setup/completion.json) and the child reports identify actual
runs, source hashes, images and outcomes. The old physical companion retains
its historical source identity; physical design was not rerun.

## Distribution and integrity

`LINUX-EXPORT.json` identifies every included new observation/source artifact
and every omitted build product by hash/size. New Linux executables, modules,
initramfs, toolchains and downloaded archives are **not distributed**; regenerate
them with the supplied code and pinned sources. The prior nine-chapter evidence
retains its existing native-source/licensing contract. Preserve all file-level
licenses, NOTICE, LGPL SDK notices and the third-party inventory.

`MANIFEST.json` covers every other distributed file. The adjacent packaging
receipt checks all ZIP bytes/modes, bundle restoration, source identity and
accepted runs. This package is local/private, not published or submitted.
''')
    manifest=legacy.inventory(stage)
    save(stage/'MANIFEST.json',dict(schema='consolidated-release-files-v1',source_commit=commit,files=manifest))
    archive=out/('protocol-emulator-consolidated-'+commit[:12]+'.zip')
    with zipfile.ZipFile(archive,'x',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for p in sorted(stage.rglob('*')):
            if p.is_file():z.write(p,p.relative_to(stage).as_posix())
    expected=legacy.inventory(stage)
    with zipfile.ZipFile(archive) as z:
        require(len(z.namelist())==len(set(z.namelist()))==len(expected),'Archive member mismatch')
        require(z.testzip() is None,'ZIP CRC mismatch')
        for n,info in expected.items():
            data=z.read(n)
            require(hashlib.sha256(data).hexdigest()==info['sha256'] and len(data)==info['bytes'],'Archived bytes differ: '+n)
            require((z.getinfo(n).external_attr>>16)&0o777==info['mode'],'Archived mode differs: '+n)
    restored=load(out/'legacy-validation/report.json')
    receipt=dict(schema='consolidated-submission-package-v1',status='passed',source_commit=commit,
        source_tree=completion['source_tree'],source_files=len(hashes),
        fresh_base_runtime=True,fresh_linux_runtime=True,fresh_kernel_build=True,
        old_demonstrations=9,linux_report_sha256=completion['linux_report_sha256'],
        source_bundle_sha256=sha(stage/'source.bundle'),restored_bundle_clean=restored['restored_bundle_clean'],
        restored_sources_verified=restored['restored_sources_verified'],
        linux_exported_files=len(exported),linux_omitted_build_products=len(omissions),
        archive=dict(file=archive.name,sha256=sha(archive),bytes=archive.stat().st_size,members=len(expected),
                     every_byte_and_mode_verified=True,crc_passed=True),published=False,submitted=False,physical_execution=False)
    save(out/'report.json',receipt);print(json.dumps(receipt,indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',type=Path,required=True)
    p.add_argument('--physical-supplement',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    package(p.parse_args())
