# SPDX-License-Identifier: Apache-2.0
"""Boot Linux and run the actual host module against virtual GPIO wires."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from experiments.linux_integration.prepare_guest import rootfs,make_initramfs

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def run(command,log):
    with log.open('w') as stream:
        subprocess.run(command,stdout=stream,stderr=subprocess.STDOUT,check=True,timeout=60)

def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    fixture=ROOT/'experiments/linux_host_kernel_test'; host=ROOT/'experiments/linux_host_bridge'
    sources=[fixture/'gpio_fixture.c',fixture/'guest.c',fixture/'run.py',fixture/'Makefile',host/'tt_linux_bridge.c',host/'bridge_protocol.h',host/'Makefile']
    manifest={str(s.relative_to(ROOT)):sha(s) for s in sources}
    (out/'sources').mkdir()
    for s in sources:
        target=out/'sources'/s.relative_to(ROOT);target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(s,target)
    run(['gcc','-static','-O2','-Wall','-Wextra','-Werror',str(fixture/'guest.c'),'-o',str(out/'guest')],out/'guest-build.log')
    run(['make','-C','/kernel-work/build','ARCH=arm64','M='+str(host),'modules'],out/'module-build.log')
    run(['make','-C','/kernel-work/build','ARCH=arm64','M='+str(fixture),'modules'],out/'fixture-build.log')
    root=out/'rootfs';rootfs(root)
    (root/'bin/rmmod').symlink_to('busybox')
    for path in [fixture/'gpio_fixture.ko',host/'tt_linux_bridge.ko',out/'guest']:shutil.copy2(path,root/path.name)
    (root/'init').write_text('''#!/bin/sh
export PATH=/bin
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
uname -a
insmod /gpio_fixture.ko || poweroff -f
insmod /tt_linux_bridge.ko || poweroff -f
/guest
result=$?
echo TTB_GUEST_EXIT=$result
cat /proc/interrupts
rmmod tt_linux_bridge
rmmod gpio_fixture
poweroff -f
''');(root/'init').chmod(0o755)
    make_initramfs(root,out/'initramfs.cpio.gz')
    kernel=ROOT/'build/linux-integration-01/kernel-artifacts/Image'
    command=['qemu-system-aarch64','-machine','virt','-cpu','cortex-a57','-smp','2','-m','256','-display','none','-serial','stdio','-monitor','none','-no-reboot','-nic','none','-kernel',str(kernel),'-initrd',str(out/'initramfs.cpio.gz'),'-append','console=ttyAMA0 rdinit=/init panic=1']
    run(command,out/'console.log')
    log=(out/'console.log').read_text()
    expected=['second controller rejected','controller reopened','close released ownership and source','module probed','prepare quiet parent','expired kernel lease rejected','unbounded future lease rejected','stale generation rejected','rejections caused no GPIO assertion','userspace delay rejected inside kernel','valid trigger accepted','real level IRQ released source','trigger preceded deadline','duplicate trigger rejected','cancel idle','new generation reset']
    checks={n:'TTB_CHECK '+n+'\n' in log for n in expected}
    checks.update(completed='TTB_KERNEL_TEST_PASS' in log and 'TTB_GUEST_EXIT=0' in log,
        released_wire='TTB_GPIO_FIXTURE_COUNTS assertions=1 releases=1' in log,
        clean_shutdown='reboot: Power down' in log and 'Oops:' not in log and 'BUG:' not in log,
        unchanged=all(sha(ROOT/n)==v for n,v in manifest.items()))
    report=dict(status='passed' if all(checks.values()) else 'failed',checks=checks,
        source_manifest=manifest,command=command,kernel_sha256=sha(kernel),
        artifact_sha256={str(s.relative_to(out)):sha(s) for s in [root/'gpio_fixture.ko',root/'tt_linux_bridge.ko',root/'guest',out/'initramfs.cpio.gz',out/'console.log']},
        scope='Actual physical-host module executes in real Linux against a virtual GPIO/IRQ platform; no Pi, I2C, MCP, USB or ASIC in this test.')
    (out/'report.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
    if report['status']!='passed':raise SystemExit(1)
if __name__=='__main__':main()
