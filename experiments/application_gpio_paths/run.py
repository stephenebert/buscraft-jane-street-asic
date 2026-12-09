# SPDX-License-Identifier: Apache-2.0
"""Freeze the rebuilt kernel, paired modules, guests and plan, then boot Linux."""
import concurrent.futures
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import shutil
import subprocess

from experiments.short_pulse_linux import run as retained
from experiments.application_gpio_paths.plan import make_plan
from experiments.application_gpio_paths.guest_sources import guest,physical_outputs
from experiments.both_edge_repair.controls import run as controls


def main():
    root=Path('/work');out=Path(os.environ['BOTH_EDGE_OUTPUT']);prepared=Path('/prepared')
    if any(out.iterdir()):raise ValueError('need empty output')
    save=retained.save;sha=retained.sha
    preparation=json.loads((prepared/'preparation.json').read_text())
    if preparation['status']!='built' or not preparation['original_volume_unchanged']:raise ValueError('unqualified preparation')
    for name,digest in preparation['binaries'].items():
        if sha(prepared/name)!=digest:raise ValueError('prepared binary changed: '+name)
    # Retain complete correspondence needed to inspect the new kernel ABI and
    # both recompiled drivers without mutating the successful preparation.
    for name in ('artifacts','original-sources','patched-kernel-sources','driver-source','build-tool-source','fixture-source','dependency-checker-source'):
        shutil.copytree(prepared/name,out/name)
    for path in prepared.iterdir():
        if path.is_file():shutil.copy2(path,out/path.name)
    focused=controls(out/'handler-controls')
    if focused['status']!='passed':raise ValueError('compiled controls failed')
    guests=out/'guests';guests.mkdir();(guests/'outputs.c').write_text(physical_outputs())
    plan=make_plan();save(out/'plan.json',plan);save(out/'programs.json',retained.program_manifest(plan))
    commands=[]
    for spec in plan['cases']:
        key=f"{spec['abi']}-{spec['edge_request']}-low{int(spec['active_low'])}"
        if (guests/key).exists():continue
        (guests/(key+'.c')).write_text(guest(spec))
        cmd=['gcc','-static','-O2','-Wall','-Wextra','-Werror','-I'+str(root/'experiments/short_pulse_linux'),str(guests/(key+'.c')),str(guests/'outputs.c'),'-Wl,--wrap=ioctl','-o',str(guests/key)]
        with (guests/(key+'.log')).open('x') as stream:result=subprocess.run(cmd,stdout=stream,stderr=subprocess.STDOUT)
        commands.append(dict(command=cmd,exit_code=result.returncode));save(out/'guest-build-commands.json',commands);result.check_returncode()
    from experiments.application_gpio_paths.binding import verify_derivations
    save(out/'source-derivations.json',verify_derivations(out,plan))
    sources=retained.source_manifest()
    for directory in ('experiments/short_pulse_repair','experiments/both_edge_repair','experiments/application_gpio_paths'):
        for path in (root/directory).iterdir():
            if path.is_file():sources[str(path.relative_to(root))]=sha(path)
    for path in root.glob('test/test_application_gpio_paths*.py'):sources[str(path.relative_to(root))]=sha(path)
    for name,digest in sources.items():
        dest=out/'sources'/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(root/name,dest)
        if sha(dest)!=digest:raise ValueError('source changed while freezing')
    binaries={str(p.relative_to(out)):sha(p) for p in (out/'artifacts').rglob('*') if p.is_file()}
    binaries['kernel_fixture.ko']=sha(out/'kernel_fixture.ko')
    binaries.update({str(p.relative_to(out)):sha(p) for p in guests.iterdir() if p.is_file() and not p.suffix})
    build_files={str(p.relative_to(out)):sha(p) for directory in ('original-sources','patched-kernel-sources','driver-source','build-tool-source','fixture-source','guests')
        for p in (out/directory).rglob('*') if p.is_file() and (p.suffix in ('.c','.h','.py','.sh') or p.name=='Kbuild')}
    for name in ('preparation.json','patch-source-binding.json','build-commands.json','dependency-binding.json','dependency-binding-after.json','guest-build-commands.json','handler-controls/report.json','kernel.patch','source-derivations.json'):
        build_files[name]=sha(out/name)
    save(out/'freeze.json',dict(schema='application-gpio-paths-freeze-v1',frozen_at_utc=datetime.now(timezone.utc).isoformat(),
        source_parent_commit=os.environ['BOTH_EDGE_PARENT'],runtime_image=os.environ['BOTH_EDGE_RUNTIME'],execution_root=str(out),
        sources=sources,binaries=binaries,build_files=build_files,plan_sha256=sha(out/'plan.json'),programs_sha256=sha(out/'programs.json'),
        kernel_volume=preparation['new_volume'],prepared_dependencies_access='read-only'))
    retained.BASE=out/'artifacts';retained.SOURCE_ROOT=out/'sources'
    matrix=out/'matrix';matrix.mkdir();results=[];errors=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        pending={}
        for spec in plan['cases']:
            key=f"{spec['abi']}-{spec['edge_request']}-low{int(spec['active_low'])}"
            for variant in plan['variants']:
                future=pool.submit(retained.case_run,matrix,variant,spec,out/'kernel_fixture.ko',guests/key,360)
                pending[future]=(variant,spec['id'])
        for future in concurrent.futures.as_completed(pending):
            try:results.append(future.result())
            except Exception as error:errors.append(dict(case=pending[future],error=repr(error)))
            save(out/'execution-summary.json',dict(cases=results,errors=errors,expected_cases=24))
    from experiments.application_gpio_paths.audit import audit
    try:report=audit(out)
    except Exception as error:report=dict(status='qualification_failed',error=str(error))
    save(out/'audit.json',report)
    print(json.dumps({k:report[k] for k in ('status','candidate_requirements','qualified_cases','qualification_failures','requirement_mismatches','error') if k in report}),flush=True)
    if report['status']!='qualified':raise SystemExit(1)
    if report['candidate_requirements']!='met':raise SystemExit(2)


if __name__=='__main__':main()
