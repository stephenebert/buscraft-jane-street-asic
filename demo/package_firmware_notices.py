#!/usr/bin/env python3
"""Bundle notices for the pinned Pico/STM32 firmware, without rebuilding it.

Reads CMake dependencies and the link map to retain component-specific notices.
Missing upstream notice files are fetched by immutable URL and checked digest.
This is an engineering packaging check, not a legal clearance or a relicensing.
"""

import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import shlex
import subprocess
import tarfile
import urllib.request
import zipfile

from setup_tools import SDK_REV, TINYUSB_REV, TOOLCHAINS

ROOT = Path(__file__).resolve().parents[1]
GCC_REV = 'c9cd41fba9ebd288c4f101e4b99da934bcb96a11'  # GCC 14.3.0 release
DOWNLOADS = {
    'newlib-4.5.0.20241231.tar.gz': (
        'https://sourceware.org/pub/newlib/newlib-4.5.0.20241231.tar.gz',
        '33f12605e0054965996c25c1382b3e463b0af91799001f5bb8c0630f2ec8c852'),
    'GCC-COPYING3': (f'https://raw.githubusercontent.com/gcc-mirror/gcc/{GCC_REV}/COPYING3',
        '8ceb4b9ee5adedde47b31e975c1d90c73ad27b6b165a1dcd80c7c545eb65b903'),
    'GCC-COPYING.RUNTIME': (f'https://raw.githubusercontent.com/gcc-mirror/gcc/{GCC_REV}/COPYING.RUNTIME',
        '9d6b43ce4d8de0c878bf16b54d8e7a10d9bd42b75178153e3af6a815bdc90f74'),
    'GCC-lib1funcs.S': (f'https://raw.githubusercontent.com/gcc-mirror/gcc/{GCC_REV}/libgcc/config/arm/lib1funcs.S',
        '356ccb5aa1fb82e2bbf2f08585e18eb138efcd8a745c12a0e367d935aad29769'),
}
COMMENTS = re.compile(r'/\*.*?\*/|^[ \t]*//[^\n]*(?:\n[ \t]*//[^\n]*)*', re.S | re.M)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def git(*args):
    return subprocess.check_output(['git', *map(str, args)], cwd=ROOT).decode().strip()


def notice_blocks(data):
    return [m.group(0) for m in COMMENTS.finditer(data.decode())
            if re.search(r'copyright|SPDX-License-Identifier|\\license', m.group(0), re.I)]


def fetch(name, cache):
    url, expected = DOWNLOADS[name]
    path = cache / name
    if path.exists():
        data = path.read_bytes()
    else:
        with urllib.request.urlopen(url, timeout=60) as response:
            data = response.read()
        if digest(data) != expected:
            raise ValueError(f'Upstream notice digest mismatch: {url}')
        cache.mkdir(parents=True, exist_ok=True)
        with path.open('xb') as stream:
            stream.write(data)
    if digest(data) != expected:
        raise ValueError(f'Cached notice digest mismatch: {path}')
    return data


def firmware_hashes(build):
    paths = [build / ('protocol_demo_host.' + ext) for ext in ('elf', 'bin', 'uf2')]
    paths += [ROOT / 'demo/target/build' / (name + '.' + ext)
              for name in ('controller', 'faulty', 'peer') for ext in ('elf', 'bin')]
    return {str(p.relative_to(ROOT)): digest(p.read_bytes()) for p in paths}


def sdk_inputs(build, sdk):
    inputs = set()
    dependencies = sorted(build.rglob('*.o.d'))
    if not dependencies:
        raise ValueError('Missing CMake compiler dependencies; cannot collect source notices')
    for dep in dependencies:
        for word in shlex.split(dep.read_text().replace('\\\n', ''))[1:]:
            path = Path(word)
            path = (path if path.is_absolute() else build / path).resolve()
            if path.is_relative_to(sdk) and path.is_file():
                inputs.add(path)
    link_map = build / 'protocol_demo_host.elf.map'
    mapping = link_map.read_text().split('Linker script and memory map', 1)[1]
    for relative in re.findall(re.escape(str(sdk)) + r'/([^\s]+)\.o', mapping):
        inputs.add(sdk / relative)
    # boot-stage assembly is included by generated assembly rather than a .c dependency.
    inputs.add(sdk / 'src/rp2040/boot_stage2/boot2_w25q080.S')
    required = {'src/rp2_common/pico_printf/printf.c',
                'src/rp2_common/pico_stdio_usb/stdio_usb_descriptors.c',
                'lib/tinyusb/src/common/tusb_fifo.c'}
    if not required.issubset({str(p.relative_to(sdk)) for p in inputs}):
        raise ValueError('Missing expected Pico USB/printf build inputs')
    return sorted(inputs), link_map


def historical_coverage(artifact, revision):
    revision = git('rev-parse', '--verify', revision + '^{commit}')
    # The old artifact used these same firmware sources and dependency pins.
    names = git('ls-tree', '-r', '--name-only', revision, 'demo/host', 'demo/target',
                'demo/setup_tools.py').splitlines()
    for name in names:
        old = subprocess.check_output(['git', 'show', f'{revision}:{name}'], cwd=ROOT)
        if old != (ROOT / name).read_bytes():
            raise ValueError(f'Historical firmware source differs: {name}')
    with zipfile.ZipFile(artifact) as package:
        names = [n for n in package.namelist() if n.endswith(('.elf', '.bin', '.uf2'))]
        expected = {f'build/demo-host/protocol_demo_host.{e}' for e in ('elf', 'bin', 'uf2')}
        expected |= {f'demo/target/build/{n}.{e}' for n in ('controller', 'faulty', 'peer')
                     for e in ('elf', 'bin')}
        if len(names) != len(expected) or set(names) != expected:
            raise ValueError('Historical artifact has unexpected or missing firmware members')
        return {'artifact': artifact.name, 'sha256': digest(artifact.read_bytes()),
                'source_revision': revision,
                'firmware': {name: digest(package.read(name)) for name in sorted(names)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'build/firmware-notices')
    parser.add_argument('--build-directory', type=Path, default=ROOT / 'build/demo-host')
    parser.add_argument('--tools-record', type=Path, default=ROOT / 'build/tools/demo-tools.json')
    parser.add_argument('--cache', type=Path, default=ROOT / 'build/tools/firmware-notice-sources')
    parser.add_argument('--artifact', type=Path, help='Also cover a preserved hardware-demo-build ZIP')
    parser.add_argument('--artifact-source', help='Required original source commit with --artifact')
    args = parser.parse_args()
    if bool(args.artifact) != bool(args.artifact_source):
        parser.error('--artifact and --artifact-source must be supplied together')
    output, build = args.output.resolve(), args.build_directory.resolve()
    output.mkdir(parents=True, exist_ok=False)
    manifest = {'status': 'error', 'source_revision': git('rev-parse', 'HEAD'),
                'collector_sha256': digest(Path(__file__).read_bytes()), 'files': {}}

    def save(name, data, source):
        if not data.strip():
            raise ValueError(f'Empty notice: {name}')
        (output / name).write_bytes(data)
        manifest['files'][name] = {'sha256': digest(data), 'source': source}

    try:
        before = firmware_hashes(build)
        record = json.loads(args.tools_record.read_text())
        sdk = Path(record['pico_sdk']).resolve()
        for checkout, revision in ((sdk, SDK_REV), (sdk / 'lib/tinyusb', TINYUSB_REV)):
            if git('-C', checkout, 'rev-parse', 'HEAD') != revision:
                raise ValueError(f'Unexpected dependency revision: {checkout}')
            if git('-C', checkout, 'status', '--porcelain', '--untracked-files=no'):
                raise ValueError(f'Dirty dependency checkout: {checkout}')
        toolchain = Path(record['toolchain_bin']).resolve().parent
        archive = toolchain.with_suffix(toolchain.suffix + '.tar.xz')
        archive_hash = digest(archive.read_bytes())
        if archive_hash != record['arm_archive_sha256'] or archive_hash not in {v[1] for v in TOOLCHAINS.values()}:
            raise ValueError('Arm toolchain archive does not match the pinned digest')
        version = (toolchain / 'arm-none-eabi/include/_newlib_version.h').read_text()
        if '#define _NEWLIB_VERSION "4.5.0"' not in version:
            raise ValueError('Unexpected Newlib version')
        manifest['dependencies'] = {key: record[key] for key in (
            'arm_archive_url', 'arm_archive_sha256', 'compiler',
            'pico_sdk_revision', 'tinyusb_revision')}
        manifest['downloads'] = {n: {'url': u, 'sha256': h} for n, (u, h) in DOWNLOADS.items()}
        manifest['firmware'] = before
        for name in ('LICENSE', 'NOTICE'):
            save('PROJECT-' + name, (ROOT / name).read_bytes(), name)
        for name, relative in (
            ('PICO-SDK-LICENSE.txt', 'LICENSE.TXT'),
            ('TINYUSB-LICENSE.txt', 'lib/tinyusb/LICENSE'),
            ('PICO-PRINTF-LICENSE.txt', 'src/rp2_common/pico_printf/LICENSE')):
            save(name, (sdk / relative).read_bytes(), {'sdk_revision': SDK_REV, 'path': relative})
        inputs, link_map = sdk_inputs(build, sdk)
        excerpts, source_hashes = [], {}
        for path in inputs:
            data = path.read_bytes()
            relative = str(path.relative_to(sdk))
            source_hashes[relative] = digest(data)
            blocks = notice_blocks(data)
            spdx = re.findall(r'SPDX-License-Identifier:\s*([^\r\n*]+)', data.decode())
            if any(tag.strip() not in ('BSD-3-Clause', 'MIT') for tag in spdx):
                raise ValueError(f'Unreviewed source license: {relative}: {spdx}')
            if blocks:
                excerpts.append(relative + '\n' + '\n'.join(blocks))
        save('SDK-SOURCE-NOTICES.txt', ('\n\n'.join(excerpts) + '\n').encode(),
             {'sdk_revision': SDK_REV, 'tinyusb_revision': TINYUSB_REV,
              'selection': 'Compiler dependencies and link-map inputs; may include discarded code.'})
        manifest['sdk_input_sha256'] = source_hashes
        manifest['link_map_sha256'] = digest(link_map.read_bytes())
        newlib = fetch('newlib-4.5.0.20241231.tar.gz', args.cache)
        with tarfile.open(fileobj=io.BytesIO(newlib), mode='r:gz') as package:
            prefix = 'newlib-4.5.0.20241231/'
            save('NEWLIB-COPYING.txt', package.extractfile(prefix + 'COPYING.NEWLIB').read(),
                 {'archive': 'newlib-4.5.0.20241231.tar.gz', 'member': 'COPYING.NEWLIB'})
            relative = 'newlib/libc/machine/arm/strlen-stub.c'
            blocks = notice_blocks(package.extractfile(prefix + relative).read())
            save('NEWLIB-ARM-STRLEN-NOTICE.txt', ('\n'.join(blocks) + '\n').encode(),
                 {'archive': 'newlib-4.5.0.20241231.tar.gz', 'member': relative})
        for name in ('GCC-COPYING3', 'GCC-COPYING.RUNTIME'):
            save(name, fetch(name, args.cache), DOWNLOADS[name][0])
        save('GCC-RUNTIME-NOTICE.txt', ('\n'.join(notice_blocks(fetch('GCC-lib1funcs.S', args.cache))) + '\n').encode(),
             DOWNLOADS['GCC-lib1funcs.S'][0])
        if args.artifact:
            manifest['historical_artifact'] = historical_coverage(args.artifact, args.artifact_source)
        save('README.txt', (
            'Firmware license and attribution materials\n\n'
            'Project code is Apache-2.0. The Pico firmware also includes separately licensed\n'
            'Pico SDK, TinyUSB, pico_printf, Newlib, and GCC runtime components; the complete\n'
            'firmware is not described as Apache-only. Component texts are reproduced here.\n'
            'SDK-SOURCE-NOTICES retains source/header notices, including MicroPython-derived\n'
            'USB descriptors and contributor-specific TinyUSB notices. Its input inventory\n'
            'may include code removed by the linker; it is not a list of live functions.\n'
            'The STM32 images use project startup/code with -nostdlib. The linked Pico map\n'
            'includes Newlib strlen and GCC _dvmd_tls. GCC runtime terms include the Runtime\n'
            'Library Exception; inclusion does not label the independent firmware GPL-only.\n'
            'GCC license texts are from the pinned GCC 14.3.0 release, while the Arm compiler\n'
            'identifies itself as 14.3.1. Newlib texts are from its 4.5.0 source release.\n'
            'manifest.json records exact provenance and firmware hashes. A historical_artifact\n'
            'entry identifies a supplemental bundle for that original, unchanged ZIP.\n'
            'This is an engineering attribution check, not legal clearance.\n').encode(), 'packaging explanation')
        if firmware_hashes(build) != before:
            raise ValueError('Firmware changed while packaging notices')
        manifest['status'] = 'complete'
    except Exception as exc:
        manifest['error'] = str(exc)
        raise
    finally:
        (output / 'manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    print(json.dumps({'status': 'complete', 'output': str(output),
                      'manifest_sha256': digest((output / 'manifest.json').read_bytes()),
                      'firmware_unchanged': True, 'notice_files': len(manifest['files'])}))


if __name__ == '__main__':
    main()
