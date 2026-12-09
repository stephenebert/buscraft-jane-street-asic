#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Verify or restore the published historical 40 MHz packet with independent pins.

Run this wrapper from trusted current source. The captured package implementation
and all historical evidence remain unchanged. This checks the named historical
release; it does not accept arbitrary newly built packets or rerun Linux/CAD.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import package_buscraft40 as packet

RELEASE = 'buscraft-40mhz-review-2026-10-30'
# The published release SHA256SUMS, independently retained with release metadata.
BUNDLE_SHA256 = '9e1479f4ce2cac9552e21d4ab22e4b8d96e62bc4a4928fb88fea41262a215396'
DEPENDENCIES = {
    'dependencies/linux/linux-50bdc4d.tar.gz': packet.KERNEL_ARCHIVE_SHA,
    'dependencies/linux/completion.json': packet.DEPENDENCY_COMPLETION_SHA,
    'dependencies/gpio/freeze.json': packet.GPIO_FREEZE_SHA,
    'dependencies/max31855/scale/iio_generic_buffer': packet.GENERIC_UTILITY_SHA,
    **{'dependencies/max31855/binaries/' + name: value for name, value in packet.MAX31855_BINARIES.items()},
    # Original recovery input identities retained in stalled_host_linux_clean.json
    # and stalled_host_linux.json; they are not supplied by the packet under test.
    'dependencies/recovery/kernel-artifacts/Image': '96a572d72050fbbfd10a01137ded8452013a332aa16bd2772ee1115561831d9a',
    'dependencies/recovery/kernel-artifacts/config': '9e742bb2a75226b36526de8adc78b86a97ebe877c52dadbfb62a1527ee678653',
    'dependencies/recovery/fixture/kernel_fixture.ko': '70690936f32c567e878bedec16c31082cc3c5ec59a4860c13e52ffd6c1ed22de',
    # GPIO inputs retained in clock40_adoption_20261029.json.
    'dependencies/gpio/artifacts/kernel-artifacts/Image': '99249a25aff2e9d82123f73c2c449beff35c0d58738878371751dd3ed6da6747',
    'dependencies/gpio/artifacts/kernel-artifacts/regmap-i2c.ko': 'd493f6fac72d06efa9d8debe4faff973ccc5483f14d2feb9eecd26774481e97b',
    'dependencies/gpio/artifacts/driver-modules/edge_snapshot/pinctrl-mcp23s08.ko': 'aac78976ef6ce99332c951eb31dd5425cc5520a7fb98d35ab3ab7a1f9e281cb1',
    'dependencies/gpio/artifacts/driver-modules/edge_snapshot/pinctrl-mcp23s08_i2c.ko': 'bf7e06e061328178951a95776682ec10bf5e4df555e29e9eb46f028fea4b307e',
    'dependencies/gpio/kernel_fixture.ko': '70690936f32c567e878bedec16c31082cc3c5ec59a4860c13e52ffd6c1ed22de',
}


def check_dependencies(manifest):
    packet.require(manifest.get('linux_runtime_image') == packet.LINUX_IMAGE,
                   'published Linux runtime identity differs')
    files = manifest.get('files', {})
    for name, expected in DEPENDENCIES.items():
        entry = files.get(name, {})
        packet.require(entry.get('type') == 'file' and entry.get('sha256') == expected,
                       'published dependency identity differs: ' + name)
    return dict(DEPENDENCIES)


def check(bundle, physical, output=None):
    bundle, physical = Path(bundle), Path(physical)
    # Validate both whole archives before asking the old verifier to parse data
    # or restore files. Independent dependency pins also prevent self-rehashing.
    packet.require(packet.sha(bundle) == BUNDLE_SHA256, 'published 40 MHz evidence archive digest differs')
    packet.require(packet.sha(physical) == packet.PHYSICAL_SHA, 'qualified physical archive differs')
    dependencies = check_dependencies(packet.bundle_manifest(bundle))
    if output is None:
        report = packet.verify(bundle, physical)
    else:
        report = packet.restore(bundle, physical, Path(output))
    packet.require(report.get('status') == 'passed' and report.get('bundle_sha256') == BUNDLE_SHA256
                   and report.get('physical_sha256') == packet.PHYSICAL_SHA,
                   'delegated verification identity differs')
    return dict(report, trusted_release=RELEASE, independently_pinned_dependencies=dependencies,
                verifier_sha256=packet.sha(Path(__file__)),
                scope='Published historical archive and Linux dependency identity; original full member/physical checks retained. No fresh execution.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('verify', 'restore'):
        sub = commands.add_parser(name)
        sub.add_argument('--bundle', type=Path, required=True)
        sub.add_argument('--physical', type=Path, required=True)
        if name == 'restore':
            sub.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        report = check(args.bundle, args.physical, getattr(args, 'output', None))
    except (OSError, ValueError, KeyError) as error:
        parser.exit(2, str(error) + '\n')
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
