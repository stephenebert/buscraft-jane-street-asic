"""Build unchanged complete MCP drivers and a small bootable guest image."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

ROOT = Path('/work')
OUT = ROOT/'build/linux-integration-01'
HERE = ROOT/'experiments/linux_integration'
WORK = Path('/kernel-work')
BUILD = WORK/'build'


def make_initramfs(directory, output):
    paths = sorted(p.relative_to(directory).as_posix() for p in directory.rglob('*'))
    result = subprocess.run(['cpio', '-o', '-H', 'newc', '--reproducible'],
                            input=('\n'.join(paths)+'\n').encode(), cwd=directory,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
    output.write_bytes(gzip.compress(result.stdout, mtime=0))


def rootfs(directory):
    directory.mkdir()
    for name in ['bin', 'sbin', 'proc', 'sys', 'dev', 'dev/pts', 'tmp']:
        (directory/name).mkdir(exist_ok=True)
    shutil.copy2('/usr/bin/busybox', directory/'bin/busybox')
    for name in ['sh', 'mount', 'mkdir', 'sleep', 'cat', 'echo', 'uname', 'poweroff',
                 'insmod', 'ls', 'dmesg', 'sync']:
        (directory/'bin'/name).symlink_to('busybox')


def prepare(output, smoke=False):
    output.mkdir(parents=True, exist_ok=False)
    if smoke:
        directory=output/'rootfs'
        rootfs(directory)
        init='''#!/bin/sh
export PATH=/bin
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
echo LINUX_BOOT_SMOKE_BEGIN
uname -a
cat /proc/version
echo LINUX_BOOT_SMOKE_PASS
poweroff -f
'''
        (directory/'init').write_text(init)
        (directory/'init').chmod(0o755)
        make_initramfs(directory, output/'initramfs.cpio.gz')
        return
    manifest=json.loads((OUT/'upstream/manifest.json').read_text())
    modules={}
    for variant in ['old','race_fix','complete_fix']:
        source=OUT/'upstream'/variant
        work=WORK/('module-'+variant)
        work.mkdir(exist_ok=False)
        for item in manifest:
            if item['variant'] != variant:
                continue
            src=source/item['file']
            assert hashlib.sha256(src.read_bytes()).hexdigest()==item['sha256']
            shutil.copy2(src, work/src.name)
        (work/'Kbuild').write_text('obj-m += pinctrl-mcp23s08.o\nobj-m += pinctrl-mcp23s08_i2c.o\n')
        command=['make','-C',str(BUILD),'ARCH=arm64','M='+str(work),'-j4','modules']
        with (output/(variant+'-build.log')).open('w') as log:
            subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,check=True)
        dest=output/variant
        dest.mkdir()
        for src in sorted(work.glob('*.ko')):
            shutil.copy2(src,dest/src.name)
        modules[variant]={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in dest.iterdir()}
    (output/'modules.json').write_text(json.dumps(modules,indent=2)+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--smoke',action='store_true')
    args=parser.parse_args()
    prepare(args.output,args.smoke)
