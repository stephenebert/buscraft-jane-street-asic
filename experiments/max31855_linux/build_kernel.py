#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a separate, pinned Linux kernel with SPI and IIO enabled."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

REVISION = '50bdc4d44110acb5f45670227b16b9fbbaf08527'
ARCHIVE_SHA = 'ed4d93d76fcab65e489069efb987bd0dc375d8a6b6a721a9d4c7e8039389c52c'
ROOT = Path(__file__).resolve().parents[2]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--work', type=Path, required=True)
    p.add_argument('--finish-utility', action='store_true', help='retain and finish a completed kernel build after a utility-build failure')
    args = p.parse_args()
    out, work = args.output.resolve(), args.work.resolve()
    archive = out/'linux-source.tar.gz'
    assert sha(archive) == ARCHIVE_SHA, 'Linux source archive differs'
    source, build = work/'linux', work/'build'
    if not args.finish_utility:
        source.mkdir(exist_ok=False)
        build.mkdir(exist_ok=False)

    def run(name, cmd, **kwargs):
        path = out/(name+'.log')
        attempt = 2
        while path.exists():
            path = out/(name+'-'+str(attempt)+'.log')
            attempt += 1
        with path.open('x') as log:
            subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT,
                           check=True, **kwargs)

    if not args.finish_utility:
        run('extract', ['tar', '-xzf', str(archive), '--strip-components=1', '-C', str(source)])
    config = (ROOT/'experiments/linux_integration/kernel.config').read_text()
    config += '\nCONFIG_SPI=y\nCONFIG_SPI_MASTER=y\nCONFIG_IIO=y\nCONFIG_MAXIM_THERMOCOUPLE=y\nCONFIG_IIO_SYSFS_TRIGGER=y\n'
    (out/'requested.config').write_text(config)
    env = dict(os.environ, KCONFIG_ALLCONFIG=str(out/'requested.config'))
    if not args.finish_utility:
        run('configure', ['make', 'ARCH=arm64', 'O='+str(build), 'allnoconfig'], cwd=source, env=env)
    actual = (build/'.config').read_text()
    for setting in ['SPI', 'IIO', 'IIO_BUFFER', 'IIO_TRIGGERED_BUFFER', 'IIO_SYSFS_TRIGGER', 'MAXIM_THERMOCOUPLE']:
        assert 'CONFIG_'+setting+'=y\n' in actual, setting+' missing'
    if not args.finish_utility:
        run('kernel-build', ['make', 'ARCH=arm64', 'O='+str(build), '-j6', 'Image', 'modules'], cwd=source)
    binaries = out/'binaries'
    binaries.mkdir(exist_ok=args.finish_utility)
    for src, name in [(build/'arch/arm64/boot/Image', 'Image'), (build/'.config', 'config'), (build/'System.map', 'System.map')]:
        shutil.copy2(src, binaries/name)
    # Compile the unmodified upstream example with the matching UAPI headers.
    upstream = source/'tools/iio'
    # Match tools/iio/Makefile: expose only its IIO UAPI headers, avoiding raw
    # in-tree kernel headers shadowing libc's installed Linux headers.
    headers = out/'include/linux/iio'
    headers.mkdir(parents=True, exist_ok=True)
    for name in ['buffer.h', 'events.h', 'types.h']:
        shutil.copy2(source/'include/uapi/linux/iio'/name, headers/name)
    run('utility-build-fixed' if args.finish_utility else 'utility-build', ['gcc', '-static', '-O2', '-Wall', '-D_GNU_SOURCE',
                         '-I'+str(out/'include'), str(upstream/'iio_generic_buffer.c'),
                         str(upstream/'iio_utils.c'), '-o', str(binaries/'iio_generic_buffer')])
    names = ['drivers/iio/temperature/maxim_thermocouple.c', 'tools/iio/iio_generic_buffer.c',
             'tools/iio/iio_utils.c', 'tools/iio/iio_utils.h', 'tools/iio/Makefile',
             'drivers/iio/trigger/iio-trig-sysfs.c', 'drivers/iio/trigger/Kconfig',
             'drivers/iio/temperature/Kconfig', 'COPYING']
    for name in names:
        dest = out/'upstream'/name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source/name, dest)
    receipt = dict(revision=REVISION, archive_sha256=sha(archive),
                   config_sha256=sha(binaries/'config'),
                   binaries={x.name: sha(x) for x in binaries.iterdir()},
                   sources={name: sha(source/name) for name in names},
                   gcc=subprocess.check_output(['gcc', '--version'], text=True),
                   qemu=subprocess.check_output(['/usr/bin/qemu-system-aarch64', '--version'], text=True))
    if (out/'kernel-build.json').exists():
        (out/'kernel-build-previous.json').write_bytes((out/'kernel-build.json').read_bytes())
    (out/'kernel-build.json').write_text(json.dumps(receipt, indent=2)+'\n')
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    main()
