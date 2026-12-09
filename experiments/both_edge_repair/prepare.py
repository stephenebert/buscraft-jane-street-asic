# SPDX-License-Identifier: Apache-2.0
"""Copy verified kernel workspace to a new volume, patch, and rebuild locally."""
from datetime import datetime, timezone
import difflib
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

from experiments.both_edge_repair.patches import patch, prior_capture_fix, PINS
from tools.check_race_window_dependencies import verify, freeze_checker_sources


def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(path,value): Path(path).write_text(json.dumps(value,indent=2)+'\n')


def main():
    root=Path('/work'); out=Path(os.environ['BOTH_EDGE_OUTPUT']); inputs=Path('/inputs')
    if {p.name for p in out.iterdir()} != {'new-volume.txt'}:
        raise ValueError('require new output containing only the volume-creation receipt')
    work=Path('/kernel-work')
    if any(work.iterdir()): raise ValueError('require new empty kernel volume')
    commands=[]
    def run(name,args):
        args=list(map(str,args)); start=datetime.now(timezone.utc).isoformat()
        print(name,flush=True)
        with (out/(name+'.log')).open('x') as stream:
            result=subprocess.run(args,stdout=stream,stderr=subprocess.STDOUT)
        commands.append(dict(name=name,command=args,start_utc=start,exit_code=result.returncode))
        save(out/'build-commands.json',commands); result.check_returncode()
    binding=verify('/dependency-release/completion.json',inputs,os.environ['BOTH_EDGE_RUNTIME'],kernel_build='/original-kernel/build')
    save(out/'dependency-binding.json',binding)
    freeze_checker_sources(out/'dependency-checker-source',binding['checker_source_sha256'])
    run('copy-kernel-workspace',['cp','-a','/original-kernel/.','/kernel-work/'])
    original=out/'original-sources'; changed=out/'patched-kernel-sources'
    original.mkdir(); changed.mkdir()
    sources={}
    for name in ('drivers/gpio/gpiolib-cdev.c','include/linux/gpio/driver.h'):
        source=work/'linux'/name; raw=source.read_bytes(); updated=patch(name,raw)
        for dest,data in [(original/name,raw),(changed/name,updated)]:
            dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(data)
        source.write_bytes(updated)
        sources[name]=dict(original_sha256=hashlib.sha256(raw).hexdigest(),patched_sha256=hashlib.sha256(updated).hexdigest())
    (out/'kernel.patch').write_text(''.join(''.join(difflib.unified_diff((original/name).read_text().splitlines(True),(changed/name).read_text().splitlines(True),fromfile='a/'+name,tofile='b/'+name)) for name in sources))
    for name in ('driver_irq.c','cdev_event_level.c','patches.py','prepare.py','prepare.sh'):
        dest=out/'build-tool-source'/name;dest.parent.mkdir(exist_ok=True);shutil.copy2(root/'experiments/both_edge_repair'/name,dest)
    shutil.copy2(root/'experiments/robust_trigger/LICENSE.GPL-2.0',out/'LICENSE.GPL-2.0')
    save(out/'patch-source-binding.json',dict(kernel=sources,tools={p.name:sha(p) for p in (out/'build-tool-source').iterdir()},source_parent=os.environ['BOTH_EDGE_PARENT']))
    run('kernel-build',['make','-C','/kernel-work/linux','ARCH=arm64','O=/kernel-work/build','-j2','Image','modules'])
    artifacts=out/'artifacts'; (artifacts/'kernel-artifacts').mkdir(parents=True)
    for name,rel in [('Image','arch/arm64/boot/Image'),('config','.config'),('System.map','System.map'),('regmap-i2c.ko','drivers/base/regmap/regmap-i2c.ko')]:
        shutil.copy2(work/'build'/rel,artifacts/'kernel-artifacts'/name)
    drivers=artifacts/'driver-modules';drivers.mkdir()
    for variant in ('capture_fix','edge_snapshot'):
        build=out/'driver-source'/variant;build.mkdir(parents=True)
        for name in ('pinctrl-mcp23s08.c','pinctrl-mcp23s08.h','pinctrl-mcp23s08_i2c.c'):
            raw=(inputs/'upstream/complete_fix'/name).read_bytes()
            dest=original/'driver'/name;dest.parent.mkdir(exist_ok=True);dest.write_bytes(raw)
            content=prior_capture_fix(raw) if variant=='capture_fix' and name.endswith('s08.c') else patch(name,raw) if variant=='edge_snapshot' and name in PINS else raw
            (build/name).write_bytes(content)
        (build/'Kbuild').write_text('obj-m += pinctrl-mcp23s08.o\nobj-m += pinctrl-mcp23s08_i2c.o\n')
        run(variant+'-build',['make','-C','/kernel-work/build','ARCH=arm64','M='+str(build),'-j2','modules'])
        (drivers/variant).mkdir()
        for path in build.glob('*.ko'): shutil.copy2(path,drivers/variant/path.name)
    fixture=out/'fixture-source/race_window';fixture.mkdir(parents=True)
    for name in ('kernel_fixture.c','Kbuild'):shutil.copy2(root/'experiments/race_window'/name,fixture/name)
    (out/'fixture-source/linux_integration').mkdir()
    shutil.copy2(root/'experiments/linux_integration/guest_protocol.h',out/'fixture-source/linux_integration/guest_protocol.h')
    run('fixture-build',['make','-C','/kernel-work/build','ARCH=arm64','M='+str(fixture),'modules'])
    shutil.copy2(fixture/'kernel_fixture.ko',out/'kernel_fixture.ko')
    # Recheck the historical workspace after all builds; it was read-only.
    after=verify('/dependency-release/completion.json',inputs,os.environ['BOTH_EDGE_RUNTIME'],kernel_build='/original-kernel/build')
    save(out/'dependency-binding-after.json',after)
    stable=lambda receipt:{key:value for key,value in receipt.items() if key!='checked_at_utc'}
    if stable(after)!=stable(binding):raise ValueError('historical dependency binding changed')
    save(out/'preparation.json',dict(status='built',runtime_image=os.environ['BOTH_EDGE_RUNTIME'],original_volume=os.environ['BOTH_EDGE_ORIGINAL_VOLUME'],
        new_volume=os.environ['BOTH_EDGE_NEW_VOLUME'],original_volume_unchanged=True,kernel_patches=sources,
        build_commands_sha256=sha(out/'build-commands.json'),binaries={str(p.relative_to(out)):sha(p) for p in [*artifacts.rglob('*.ko'),artifacts/'kernel-artifacts/Image',out/'kernel_fixture.ko']},
        source_parent=os.environ['BOTH_EDGE_PARENT'],network='none',scope='copied qualified cached kernel workspace; patched core and both driver variants rebuilt; no DUT boots yet'))
    print('Kernel, fair baseline, candidate and fixture built; no DUT boots yet.',flush=True)


if __name__=='__main__':main()
