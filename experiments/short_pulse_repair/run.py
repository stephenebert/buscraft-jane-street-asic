# SPDX-License-Identifier: Apache-2.0
"""Build candidate in new output, freeze identities, execute paired Linux boots."""
import concurrent.futures
from datetime import datetime, timezone
import difflib
import json
import os
from pathlib import Path
import shutil
import subprocess

from experiments.short_pulse_linux import run as retained
from experiments.short_pulse_repair.patch import apply
from experiments.short_pulse_repair.plan import make_plan
from experiments.short_pulse_repair.controls import run as controls
from tools.check_race_window_dependencies import verify, freeze_checker_sources


def main():
    root=Path('/work'); out=Path(os.environ['REPAIR_OUTPUT']); inputs=Path('/inputs')
    if any(out.iterdir()): raise ValueError('refusing nonempty output')
    save=retained.save; sha=retained.sha
    commands=[]
    def command(name,args):
        args=list(map(str,args))
        with (out/(name+'.log')).open('x') as stream:
            start=datetime.now(timezone.utc).isoformat()
            result=subprocess.run(args,stdout=stream,stderr=subprocess.STDOUT)
        commands.append(dict(name=name,command=args,started=start,exit_code=result.returncode))
        save(out/'commands.json',commands); result.check_returncode()
    binding=verify('/dependency-release/completion.json',inputs,os.environ['REPAIR_RUNTIME'],kernel_build='/kernel-work/build')
    save(out/'dependency-binding.json',binding)
    freeze_checker_sources(out/'dependency-checker-source',binding['checker_source_sha256'])
    source=inputs/'upstream/complete_fix/pinctrl-mcp23s08.c'
    report=controls(source,out/'handler-controls')
    if report['status']!='passed': raise ValueError('candidate failed focused semantic controls')
    artifacts=out/'artifacts'; artifacts.mkdir()
    shutil.copytree(inputs/'kernel-artifacts',artifacts/'kernel-artifacts')
    drivers=artifacts/'driver-modules'; drivers.mkdir()
    shutil.copytree(inputs/'driver-modules/complete_fix',drivers/'complete_fix')
    build=out/'candidate-source'; build.mkdir()
    for path in (inputs/'upstream/complete_fix').iterdir():
        if path.is_file(): shutil.copy2(path,build/path.name)
    original=source.read_bytes(); patched=apply(original)
    (build/source.name).write_bytes(patched)
    (out/'driver.patch').write_text(''.join(difflib.unified_diff(original.decode().splitlines(True),patched.decode().splitlines(True),fromfile='complete_fix/pinctrl-mcp23s08.c',tofile='capture_fix/pinctrl-mcp23s08.c')))
    (build/'Kbuild').write_text('obj-m += pinctrl-mcp23s08.o\nobj-m += pinctrl-mcp23s08_i2c.o\n')
    command('candidate-build',['make','-C','/kernel-work/build','ARCH=arm64','M='+str(build),'-j2','modules'])
    (drivers/'capture_fix').mkdir()
    for path in build.glob('*.ko'): shutil.copy2(path,drivers/'capture_fix'/path.name)
    fixture_build=out/'fixture-source/race_window'; fixture_build.mkdir(parents=True)
    for name in ('kernel_fixture.c','Kbuild'): shutil.copy2(root/'experiments/race_window'/name,fixture_build/name)
    (out/'fixture-source/linux_integration').mkdir()
    shutil.copy2(root/'experiments/linux_integration/guest_protocol.h',out/'fixture-source/linux_integration/guest_protocol.h')
    command('fixture-build',['make','-C','/kernel-work/build','ARCH=arm64','M='+str(fixture_build),'modules'])
    shutil.copy2(fixture_build/'kernel_fixture.ko',out/'kernel_fixture.ko')
    guests=out/'guests'; guests.mkdir()
    guest_original=(root/'experiments/short_pulse_linux/guest.c').read_text()
    for edge,macro in [('rising','GPIOEVENT_REQUEST_RISING_EDGE'),('falling','GPIOEVENT_REQUEST_FALLING_EDGE'),('both','GPIOEVENT_REQUEST_BOTH_EDGES')]:
        source_text=guest_original.replace('event.eventflags = GPIOEVENT_REQUEST_RISING_EDGE;', 'event.eventflags = '+macro+';')
        path=guests/(edge+'.c'); path.write_text(source_text)
        # Preserve the source's relative header lookup in the generated copy.
        command('guest-'+edge,['gcc','-static','-O2','-Wall','-Wextra','-Werror','-I'+str(root/'experiments/short_pulse_linux'),path,
            root/'experiments/linux_physical_profile/outputs.c','-Wl,--wrap=ioctl','-o',guests/edge])
    plan=make_plan(); save(out/'plan.json',plan)
    save(out/'programs.json',retained.program_manifest(plan))
    manifest=retained.source_manifest()
    for path in (root/'experiments/short_pulse_repair').iterdir():
        if path.is_file(): manifest[str(path.relative_to(root))]=sha(path)
    for name,digest in manifest.items():
        path=out/'sources'/name; path.parent.mkdir(parents=True,exist_ok=True); shutil.copy2(root/name,path)
        if sha(path)!=digest: raise ValueError('source changed during freeze')
    binaries={str(p.relative_to(out)):sha(p) for p in artifacts.rglob('*') if p.is_file()}
    binaries.update({'kernel_fixture.ko':sha(out/'kernel_fixture.ko'),**{'guests/'+edge:sha(guests/edge) for edge in ('rising','falling','both')}})
    build_files={str(p.relative_to(out)):sha(p) for p in [out/'driver.patch',out/'commands.json',out/'dependency-binding.json',
        *build.glob('*.c'),*build.glob('*.h'),build/'Kbuild',*guests.glob('*.c'),out/'handler-controls/report.json']}
    freeze=dict(schema='short-pulse-repair-freeze-v1',frozen_at_utc=datetime.now(timezone.utc).isoformat(),
        source_parent_commit=os.environ['REPAIR_PARENT'],runtime_image=os.environ['REPAIR_RUNTIME'],
        kernel_volume=os.environ['REPAIR_KERNEL_VOLUME'],dependency_access='read-only',
        sources=manifest,binaries=binaries,build_files=build_files,plan_sha256=sha(out/'plan.json'),programs_sha256=sha(out/'programs.json'))
    save(out/'freeze.json',freeze)
    retained.BASE=artifacts; retained.SOURCE_ROOT=out/'sources'
    matrix=out/'matrix'; matrix.mkdir(); results=[]; errors=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futures={pool.submit(retained.case_run,matrix,variant,spec,out/'kernel_fixture.ko',guests/spec['edge_request'],360):(variant,spec['id'])
            for spec in plan['cases'] for variant in plan['variants']}
        for future in concurrent.futures.as_completed(futures):
            try: results.append(future.result())
            except Exception as error: errors.append(dict(case=futures[future],error=repr(error)))
            save(out/'execution-summary.json',dict(cases=results,errors=errors,expected_cases=plan['declared_boot_count']))
    from experiments.short_pulse_repair.audit import audit
    report=audit(out); save(out/'audit.json',report)
    print(json.dumps({k:report[k] for k in ('status','candidate_requirements','qualified_cases','requirement_mismatches','qualification_failures')}),flush=True)
    if errors or report['status']!='qualified' or report['candidate_requirements']!='met': raise SystemExit(2)


if __name__=='__main__': main()
