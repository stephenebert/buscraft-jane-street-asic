# SPDX-License-Identifier: Apache-2.0
"""Bind fresh full-kernel executions to their freshly built source artifacts.

This supplements functional observers. It inspects the actual boot archives
and build products before a distribution package may omit external binaries.
"""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.linux_integration.provenance import cpio_files, VARIANTS, COMMON
from experiments.linux_integration.prepare_sources import KERNEL_SHA, KERNEL_REV


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def read(path): return json.loads(path.read_text())


def check(matrix, physical, bridge, host_kernel, output):
    base = ROOT / 'build/linux-integration-01'
    kernel = base / 'kernel-artifacts'
    builds = read(base / 'kernel-build-receipt.json')
    for name, digest in builds['artifacts'].items():
        require(sha(kernel / name) == digest, 'fresh kernel product differs: ' + name)
    archive = base / 'linux-50bdc4d.tar.gz'
    require(sha(archive) == KERNEL_SHA, 'full upstream kernel archive differs')
    download = read(base / 'kernel-download.json')
    require(download['sha256'] == KERNEL_SHA and download['url'].endswith(KERNEL_REV),
            'kernel download receipt differs')
    upstream = read(base / 'upstream/manifest.json')
    require(len(upstream) == 9, 'expected nine complete upstream driver source files')
    modules = read(base / 'driver-modules/modules.json')
    for variant, (revision, core_hash) in VARIANTS.items():
        expected = dict(COMMON, **{'pinctrl-mcp23s08.c': core_hash})
        for name, digest in expected.items():
            rows = [x for x in upstream if x['variant'] == variant and x['file'] == name]
            require(len(rows) == 1 and rows[0]['revision'] == revision and rows[0]['sha256'] == digest,
                    'full upstream source identity differs: ' + variant + '/' + name)
            require(sha(base / 'upstream' / variant / name) == digest, 'upstream source modified')
        require(set(modules[variant]) == {'pinctrl-mcp23s08.ko', 'pinctrl-mcp23s08_i2c.ko'},
                'driver binary inventory differs')
        for name, digest in modules[variant].items():
            require(sha(base / 'driver-modules' / variant / name) == digest, 'driver binary modified')
    require(len({modules[v]['pinctrl-mcp23s08.ko'] for v in VARIANTS}) == 3,
            'three distinct driver variants required')
    require(len({modules[v]['pinctrl-mcp23s08_i2c.ko'] for v in VARIANTS}) == 1,
            'common I2C transport differs')
    fixture_hash = sha(ROOT / 'experiments/linux_integration/kernel_fixture.ko')
    cases = []
    for directory, conditions, guest_name in ((matrix, ('none', 'before', 'late'), 'guest'),
                                             (physical, ('late',), 'physical-guest')):
        execution = read(directory / 'execution-summary.json')
        expected_cases = {(v, c) for v in VARIANTS for c in conditions}
        require(execution['status'] == 'executed' and execution['sources_unchanged'], 'suite incomplete')
        require({(r['variant'], r['condition']) for r in execution['cases']} == expected_cases and
                len(execution['cases']) == len(expected_cases), 'case set differs')
        guest_hash = sha(output.parent / 'binaries' / guest_name)
        for row in execution['cases']:
            case = directory / (row['variant'] + '-' + row['condition'])
            require(row == read(case / 'execution.json'), 'suite/case receipt mismatch')
            require(row['fixture_sha256'] == fixture_hash and row['guest_sha256'] == guest_hash,
                    'executed fixture or guest differs from fresh compilation')
            require(row['kernel_sha256'] == builds['artifacts']['Image'], 'executed kernel differs')
            require(sha(case / 'initramfs.cpio.gz') == row['initramfs_sha256'], 'boot archive differs')
            packed = cpio_files(gzip.decompress((case / 'initramfs.cpio.gz').read_bytes()))
            expected = dict(modules[row['variant']], **{
                'regmap-i2c.ko': builds['artifacts']['regmap-i2c.ko'],
                'kernel_fixture.ko': fixture_hash, 'guest': guest_hash})
            for name, digest in expected.items():
                require(hashlib.sha256(packed[name]).hexdigest() == digest and
                        sha(case / 'rootfs' / name) == digest, 'actual booted member differs: ' + name)
            require(packed['init'] == (case / 'rootfs/init').read_bytes(), 'boot init script differs')
            command = read(case / 'commands.json')['qemu']
            require(command[command.index('-kernel') + 1] == str(kernel / 'Image') and
                    command[command.index('-initrd') + 1] == str(case / 'initramfs.cpio.gz') and
                    command[command.index('-nic') + 1] == 'none', 'unexpected kernel/initrd/network command')
            cases.append(dict(case=str(case.relative_to(ROOT)), binaries=expected,
                              initramfs_sha256=row['initramfs_sha256']))
    # Verify that the module checked against the real Pi DT is exactly the
    # separately compiled module executed on the virtual GPIO IRQ platform.
    bridge_report = read(bridge / 'report.json')
    host_report = read(host_kernel / 'report.json')
    bridge_module = bridge / 'module/tt_linux_bridge.ko'
    host_module = host_kernel / 'rootfs/tt_linux_bridge.ko'
    require(sha(bridge_module) == bridge_report['module_sha256'], 'Pi API/DT module changed')
    require(sha(host_module) == host_report['artifact_sha256']['rootfs/tt_linux_bridge.ko'],
            'kernel-tested host module changed')
    require(sha(bridge_module) == sha(host_module), 'host module differs between compile and execution checks')
    host_archive = host_kernel / 'initramfs.cpio.gz'
    require(sha(host_archive) == host_report['artifact_sha256']['initramfs.cpio.gz'],
            'host module boot archive changed')
    packed = cpio_files(gzip.decompress(host_archive.read_bytes()))
    require(hashlib.sha256(packed['tt_linux_bridge.ko']).hexdigest() == sha(host_module),
            'wrong host module in actual boot archive')
    require(host_report['kernel_sha256'] == builds['artifacts']['Image'], 'host kernel differs')
    # Keep the exact old/intermediate driver's blocked instruction explanation
    # tied to this freshly linked module rather than an earlier cached binary.
    command = ['objdump', '-dr', str(base / 'driver-modules/race_fix/pinctrl-mcp23s08.ko')]
    disassembly = subprocess.check_output(command, text=True)
    target = output.with_name('race-fix-disassembly.txt'); target.write_text(disassembly)
    match = re.search(r'^([0-9a-f]+) <mcp23s08_get>:\n(.*?)(?=^[0-9a-f]+ <|\Z)', disassembly, re.M | re.S)
    require(match is not None, 'actual module lacks mcp23s08_get')
    relocations = re.findall(r'^\s*([0-9a-f]+): R_AARCH64_CALL26\s+mutex_lock\s*$', match[2], re.M)
    require(len(relocations) == 1, 'mutex_lock relocation absent or ambiguous')
    offset = int(relocations[0], 16) + 4 - int(match[1], 16)
    require(offset == 0x28, 'blocked +0x28 stack no longer maps to mutex_lock return')
    licenses = output.parent / 'licenses'; licenses.mkdir()
    with tarfile.open(archive, 'r:gz') as package:
        prefix = package.getmembers()[0].name.split('/')[0]
        for name in ('COPYING', 'LICENSES/preferred/GPL-2.0'):
            content = package.extractfile(prefix + '/' + name).read()
            (licenses / Path(name).name).write_bytes(content)
        for name in ('pinctrl-mcp23s08.c', *COMMON):
            content = package.extractfile(prefix + '/drivers/pinctrl/' + name).read()
            require(content == (base / 'upstream/old' / name).read_bytes(), 'base archive driver differs')
    return dict(schema='fresh-linux-binary-provenance-v1', status='passed',
                kernel_source_sha256=KERNEL_SHA, kernel_revision=KERNEL_REV,
                kernel_artifacts=builds['artifacts'], source_files=upstream, cases=cases,
                identical_pi_checked_and_kernel_executed_module=sha(host_module),
                mutex_return_offset=hex(offset), disassembly_sha256=sha(target),
                license_sha256={p.name: sha(p) for p in licenses.iterdir()},
                scope='Fresh compile provenance and actual boot-archive inspection before external binaries are omitted from distribution.',
                physical_execution=False)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('matrix', 'physical', 'host-bridge', 'host-kernel', 'output'):
        p.add_argument('--' + name, type=Path, required=True)
    args = p.parse_args()
    require(not args.output.exists(), 'refusing to overwrite provenance report')
    report = check(args.matrix.resolve(), args.physical.resolve(), args.host_bridge.resolve(),
                   args.host_kernel.resolve(), args.output.resolve())
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')
    print(json.dumps(dict(status=report['status'], cases=len(report['cases']))))


if __name__ == '__main__':
    main()
