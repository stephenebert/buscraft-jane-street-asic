#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build and execute the complete private reviewer handoff from committed source."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import uuid

ROOT=Path(__file__).resolve().parents[2]
ENV=dict(os.environ,GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL=os.devnull,
         GIT_NO_REPLACE_OBJECTS='1',PYTHONDONTWRITEBYTECODE='1')

def capture(command,cwd=ROOT):
    return subprocess.check_output(command,cwd=cwd,env=ENV,text=True).strip()
def git(*args,cwd=ROOT):return capture(['git','-c','core.hooksPath=/dev/null',*args],cwd)
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def save(path,data):path.write_text(json.dumps(data,indent=2)+'\n')
def require(value,message):
    if not value:raise RuntimeError(message)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--fresh-runtime',action='store_true',required=True,
                   help='required: rebuild both runtime recipes without Docker build cache')
    p.add_argument('--output',type=Path)
    args=p.parse_args()
    require(not git('status','--porcelain','--untracked-files=all'),'Commit source changes before release verification')
    commit=git('rev-parse','HEAD');tree=git('rev-parse','HEAD^{tree}')
    context=capture(['docker','context','show'])
    endpoint=capture(['docker','context','inspect',context,'--format','{{.Endpoints.docker.Host}}'])
    require(endpoint.startswith('unix://'),'A local Unix-socket Docker context is required')
    docker=['docker','--context',context]
    capture(docker+['info','--format','{{.Architecture}}'])
    out=(args.output or ROOT/'build'/('consolidated-'+time.strftime('%Y%m%dT%H%M%SZ',time.gmtime())+'-'+uuid.uuid4().hex[:6])).resolve();out.mkdir(parents=True,exist_ok=False)
    save(out/'declaration.json',dict(schema='consolidated-reviewer-declaration-v1',source_commit=commit,
         source_tree=tree,fresh_runtime=True,local_docker_endpoint=endpoint,
         no_preexisting_build_inputs=True,physical_flow_rerun=False))
    prefix='protocol-release-'+uuid.uuid4().hex[:12]
    volume=prefix+'-kernel';containers=[];volume_created=False
    commands=[];failure=None
    def logged(name,command,cwd=ROOT):
        print(name,flush=True);began=time.monotonic()
        with (out/(name+'.log')).open('w') as stream:
            result=subprocess.run(command,cwd=cwd,env=ENV,stdout=stream,stderr=subprocess.STDOUT)
        commands.append(dict(name=name,command=command,returncode=result.returncode,
                             elapsed_seconds=time.monotonic()-began))
        save(out/'commands.json',commands)
        if result.returncode:
            print((out/(name+'.log')).read_text(errors='replace')[-6000:],flush=True)
            raise RuntimeError(name+' failed; all logs retained')
    def phase(name,image,arguments,network,kernel=False):
        container=prefix+'-'+name;containers.append(container)
        command=docker+['create','--name',container,'--platform','linux/arm64','--init',
          '--network',network,'--read-only','--cpus','6','--memory','6g',
          '--tmpfs','/tmp:rw,nosuid,nodev,size=512m,mode=1777',
          '--mount','type=bind,source='+str(out/'linux-source')+',target=/work',
          '--mount','type=bind,source='+str(out/'linux-build')+',target=/work/build',
          '--workdir','/work','--env','PYTHONDONTWRITEBYTECODE=1','--env','PYTHONUNBUFFERED=1',
          '--env','GIT_CONFIG_NOSYSTEM=1','--env','GIT_CONFIG_GLOBAL=/dev/null',
          '--env','GIT_CONFIG_COUNT=1','--env','GIT_CONFIG_KEY_0=safe.directory',
          '--env','GIT_CONFIG_VALUE_0=/work']
        if kernel:command+=['--mount','type=volume,source='+volume+',target=/kernel-work']
        command += ['--entrypoint','python3',image,'-B','-m','experiments.release_integration.run']+arguments
        logged(name+'-create',command)
        save(out/(name+'-container.json'),json.loads(capture(docker+['inspect',container])))
        try:logged(name+'-execute',docker+['start','--attach',container])
        finally:
            save(out/(name+'-final.json'),json.loads(capture(docker+['inspect',container])))
    try:
        # Preserve the accepted nine-chapter runner and its existing contract.
        logged('reviewer',['bash',str(ROOT/'demo/reviewer/run.sh'),'--fresh-runtime','--output',str(out/'reviewer')])
        base_id=(out/'reviewer/container-image-id.txt').read_text().strip()
        base_tag='protocol-emulator-reviewer:'+commit[:12]+'-arm64'
        require(capture(docker+['image','inspect',base_tag,'--format','{{.Id}}'])==base_id,'Base tag differs from freshly executed runtime')
        linux_tag='protocol-linux-release:'+commit[:12]+'-arm64'
        logged('linux-runtime-build',docker+['build','--no-cache','--platform','linux/arm64','--progress','plain',
            '--build-arg','REVIEWER_IMAGE='+base_tag,'--tag',linux_tag,'--file',
            str(out/'reviewer/source/experiments/release_integration/Dockerfile'),str(out/'reviewer/source/experiments/release_integration')])
        require(capture(docker+['image','inspect',base_tag,'--format','{{.Id}}'])==base_id,'Base tag changed during extension build')
        image=capture(docker+['image','inspect',linux_tag,'--format','{{.Id}}'])
        save(out/'linux-image.json',json.loads(capture(docker+['image','inspect',image])))
        save(out/'runtime-binding.json',dict(base_image=base_id,linux_image=image,
            base_fresh_runtime=True,linux_build_cache_disabled=True,
            base_manifest_sha256=sha(out/'reviewer/source/demo/reviewer/runtime-manifest.json'),
            extension_dockerfile_sha256=sha(out/'reviewer/source/experiments/release_integration/Dockerfile')))
        logged('linux-clone',['git','-c','core.hooksPath=/dev/null','-c','protocol.allow=never',
            '-c','protocol.file.allow=always','clone','--local','--no-hardlinks','--no-checkout',
            str(out/'reviewer/source'),str(out/'linux-source')])
        git('config','core.hooksPath','/dev/null',cwd=out/'linux-source')
        git('remote','remove','origin',cwd=out/'linux-source')
        logged('linux-checkout',['git','checkout','--detach',commit],cwd=out/'linux-source')
        require(not git('status','--porcelain','--untracked-files=all',cwd=out/'linux-source'),'Fresh Linux clone is dirty')
        require(not (out/'linux-source/build').exists(),'Fresh Linux clone contains build inputs')
        (out/'linux-source/build').mkdir();(out/'linux-build').mkdir()
        logged('kernel-volume-create',docker+['volume','create',volume]);volume_created=True
        save(out/'kernel-volume.json',json.loads(capture(docker+['volume','inspect',volume])))
        phase('prepare',image,['--prepare'],'bridge')
        phase('linux',image,['--run','--output','build/linux-release-01','--runtime-image',image],'none',True)
        require(not git('status','--porcelain','--untracked-files=all',cwd=out/'linux-source'),'Tracked or unignored Linux source changed')
        # Renderers verify the new child receipts before creating either page.
        logged('linux-chapter',[sys.executable,'-B',str(out/'linux-source/demo/reviewer/linux_bringup_page.py'),
            'chapter','--directory',str(out/'linux-build/linux-release-01'),'--raw-build-root',str(out/'linux-build')]
        )
        logged('landing',[sys.executable,'-B',str(out/'linux-source/demo/reviewer/linux_bringup_page.py'),
            'landing','--directory',str(out),'--legacy-report',str(out/'reviewer/result/report.json'),
            '--linux-report',str(out/'linux-build/linux-release-01/report.json'),'--revision',commit])
        require(git('rev-parse','HEAD')==commit and not git('status','--porcelain','--untracked-files=all'),'Original release checkout changed while running')
        save(out/'completion.json',dict(schema='consolidated-reviewer-completion-v1',status='passed',
          source_commit=commit,source_tree=tree,base_image=base_id,linux_image=image,
          reviewer_report_sha256=sha(out/'reviewer/result/report.json'),
          linux_report_sha256=sha(out/'linux-build/linux-release-01/report.json'),
          landing_sha256=sha(out/'index.html'),physical_execution=False,published=False,submitted=False))
        print('Consolidated reviewer: '+str(out/'index.html'),flush=True)
    except BaseException as error:
        failure=str(error)
        save(out/'failure.json',dict(error=repr(error),source_commit=commit))
        raise
    finally:
        clean=[]
        for name in containers:
            r=subprocess.run(docker+['rm','--force',name],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
            clean.append(dict(container=name,returncode=r.returncode,output=r.stdout))
        # Retain the newly built kernel volume for audit/rebuild; its identity
        # and creation are explicit. It is never reused by another fresh run.
        save(out/'lifecycle.json',dict(containers=clean,kernel_volume=volume if volume_created else None,
             kernel_volume_retained=volume_created,failure=failure))

if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_: (_ for _ in ()).throw(InterruptedError('terminated')))
    main()
