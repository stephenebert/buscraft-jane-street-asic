"""Build an isolated real Linux kernel; retain phase logs and source identity."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path('/work')
HERE = ROOT / 'experiments/linux_integration'
OUT = ROOT / 'build/linux-integration-01'
WORK = Path('/kernel-work')
SOURCE = WORK / 'linux'
BUILD = WORK / 'build'


def execute(name, command, cwd=None):
    log = OUT / (name + '.log')
    if log.exists():
        raise RuntimeError('refusing to replace phase log: ' + str(log))
    print(name, flush=True)
    start = time.time()
    with log.open('w') as stream:
        result = subprocess.run(command, cwd=cwd, stdout=stream,
                                stderr=subprocess.STDOUT)
    record = dict(command=command, cwd=str(cwd), returncode=result.returncode,
                  seconds=time.time()-start)
    (OUT/(name+'.json')).write_text(json.dumps(record, indent=2)+'\n')
    if result.returncode:
        print(log.read_text()[-10000:])
        raise RuntimeError('failed phase: '+name)


def main():
    SOURCE.mkdir(exist_ok=False)
    BUILD.mkdir(exist_ok=False)
    execute('extract', ['tar', '-xzf', str(OUT/'linux-50bdc4d.tar.gz'),
                       '--strip-components=1', '-C', str(SOURCE)])
    config = HERE/'kernel.config'
    os.environ['KCONFIG_ALLCONFIG'] = str(config)
    execute('configure', ['make', 'ARCH=arm64', 'O='+str(BUILD), 'allnoconfig'], SOURCE)
    del os.environ['KCONFIG_ALLCONFIG']
    (OUT/'kernel.config').write_bytes((BUILD/'.config').read_bytes())
    actual = (BUILD/'.config').read_text()
    required = ['CONFIG_SERIAL_AMBA_PL011_CONSOLE=y', 'CONFIG_BLK_DEV_INITRD=y',
                'CONFIG_I2C=y', 'CONFIG_PINCTRL_MCP23S08=m', 'CONFIG_GPIO_CDEV=y',
                'CONFIG_VIRTIO_CONSOLE=y', 'CONFIG_VIRTIO_MMIO=y',
                'CONFIG_REGMAP_I2C=m', 'CONFIG_DEVTMPFS=y']
    missing = [x for x in required if x+'\n' not in actual]
    if missing:
        raise RuntimeError('Missing required kernel features: '+repr(missing))
    execute('kernel-build', ['make', 'ARCH=arm64', 'O='+str(BUILD), '-j6',
                            'Image', 'modules'], SOURCE)
    artifacts = OUT/'kernel-artifacts'
    artifacts.mkdir()
    shutil.copy2(BUILD/'arch/arm64/boot/Image', artifacts/'Image')
    shutil.copy2(BUILD/'.config', artifacts/'config')
    shutil.copy2(BUILD/'System.map', artifacts/'System.map')
    shutil.copy2(BUILD/'drivers/base/regmap/regmap-i2c.ko', artifacts/'regmap-i2c.ko')
    shutil.copy2('/opt/linux-integration/packages.txt', OUT/'packages.txt')
    versions = {}
    for name, cmd in [('compiler', ['gcc', '--version']),
                      ('qemu', ['qemu-system-aarch64', '--version']),
                      ('kernel', ['make', '-s', 'ARCH=arm64', 'O='+str(BUILD), 'kernelrelease'])]:
        versions[name] = subprocess.check_output(cmd, cwd=SOURCE, text=True)
    versions['artifacts'] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                             for p in artifacts.iterdir()}
    (OUT/'kernel-build-receipt.json').write_text(json.dumps(versions,indent=2)+'\n')
    print(json.dumps(versions, indent=2), flush=True)


if __name__ == '__main__':
    main()
