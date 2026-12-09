#!/usr/bin/env python3
"""Fetch pinned public build tools into ignored build/tools, without installing globally."""

import argparse
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[1]
SDK_REV = '079c6f39023649b154152db30f1d781e884879bc'
TINYUSB_REV = '86ad6e56c1700e85f1c5678607a762cfe3aa2f47'
TOOLCHAINS = {
    ('Darwin', 'arm64'): ('darwin-arm64', '30f4d08b219190a37cded6aa796f4549504902c53cfc3c7e044a8490b6eba1f7'),
    ('Linux', 'x86_64'): ('x86_64', '8f6903f8ceb084d9227b9ef991490413014d991874a1e34074443c2a72b14dbd'),
}


def run(*args):
    return subprocess.check_output([str(a) for a in args], text=True).strip()


def sha256(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(chunk)
    return result.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, default=ROOT / 'build/tools')
    parser.add_argument('--sdk-directory', type=Path)
    args = parser.parse_args()
    key = (platform.system(), platform.machine())
    if key not in TOOLCHAINS:
        raise SystemExit('Use an independently installed Arm GNU 14.3 toolchain on this host: ' + str(key))
    host, expected = TOOLCHAINS[key]
    destination = args.directory.resolve()
    destination.mkdir(parents=True, exist_ok=True)
    name = 'arm-gnu-toolchain-14.3.rel1-' + host + '-arm-none-eabi'
    archive = destination / (name + '.tar.xz')
    url = 'https://developer.arm.com/-/media/Files/downloads/gnu/14.3.rel1/binrel/' + archive.name
    if not archive.exists():
        partial = archive.with_suffix(archive.suffix + '.part')
        subprocess.run(['curl', '-fsSL', '--retry', '2', url, '-o', str(partial)], check=True)
        if sha256(partial) != expected:
            raise SystemExit('Downloaded ARM archive failed its pinned SHA256 check.')
        partial.replace(archive)
    if sha256(archive) != expected:
        raise SystemExit('Cached ARM archive failed its pinned SHA256 check: ' + str(archive))
    toolchain = destination / name
    if not (toolchain / 'bin/arm-none-eabi-gcc').exists():
        with tarfile.open(archive) as package:
            for member in package.getmembers():
                components = Path(member.name).parts
                if not components or components[0] != name or '..' in components:
                    raise SystemExit('Unexpected path in pinned ARM archive: ' + member.name)
        subprocess.run(['tar', '-xJf', str(archive), '-C', str(destination)], check=True)
    sdk = (args.sdk_directory or destination / 'pico-sdk-demo').resolve()
    if not sdk.exists():
        subprocess.run(['git', 'clone', '--no-checkout', 'https://github.com/raspberrypi/pico-sdk.git', str(sdk)], check=True)
        subprocess.run(['git', '-C', str(sdk), 'checkout', '--detach', SDK_REV], check=True)
    if run('git', '-C', sdk, 'rev-parse', 'HEAD') != SDK_REV:
        raise SystemExit('SDK revision differs from the pinned revision; existing checkout left untouched.')
    if run('git', '-C', sdk, 'status', '--porcelain', '--untracked-files=no'):
        raise SystemExit('SDK has tracked changes; existing checkout left untouched.')
    subprocess.run(['git', '-C', str(sdk), 'submodule', 'update', '--init', 'lib/tinyusb'], check=True)
    if run('git', '-C', sdk / 'lib/tinyusb', 'rev-parse', 'HEAD') != TINYUSB_REV:
        raise SystemExit('Unexpected TinyUSB revision.')
    record = {
        'arm_archive_url': url, 'arm_archive_sha256': expected,
        'compiler': run(toolchain / 'bin/arm-none-eabi-gcc', '--version').splitlines()[0],
        'toolchain_bin': str(toolchain / 'bin'), 'pico_sdk': str(sdk),
        'pico_sdk_revision': SDK_REV, 'tinyusb_revision': TINYUSB_REV,
    }
    (destination / 'demo-tools.json').write_text(json.dumps(record, indent=2) + '\n')
    print(json.dumps(record, indent=2))


if __name__ == '__main__':
    main()
