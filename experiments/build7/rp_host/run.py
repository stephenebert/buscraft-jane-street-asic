# SPDX-License-Identifier: Apache-2.0
"""Boot an unmodified Pico image and couple its GPIO to Icarus over local FIFOs."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import tarfile
import time
from urllib.request import urlopen

from examples.build7.bridge.firmware import programs
from examples.build7.bridge.run import REQUESTS
from ..blind.run import ROOT, RTL, RAM, CELLS, NET, require, check_inputs, extract_models, digest, save

HERE = Path(__file__).resolve().parent
DEPS = {
    'rp.tgz': (
        'https://registry.npmjs.org/rp2040js/-/rp2040js-1.4.3.tgz',
        'b6c27eb1f67a94339d8363c770dffb9869f538efbf504d9a476d5a7dd8c1bae7'),
    'bootrom.ts': (
        'https://raw.githubusercontent.com/wokwi/rp2040js/'
        'a4068f7b65aafd313a9bf41c1256252f7a0df0c6/demo/bootrom.ts',
        '99f8a1f813ce3aa9415884de3fb6c5b962d3c6fa0394b05413ad3c7b3c39ec62'),
    'pico.uf2': (
        'https://micropython.org/resources/firmware/RPI_PICO-20230426-v1.20.0.uf2',
        'd9d97d8b495da476006125e73dc203a428ce7b6be27a5a76eda1dd85b2efe99d'),
}


def runtime(folder, fetch):
    folder.mkdir(exist_ok=True)
    for name, (url, expected) in DEPS.items():
        dest = folder / name
        if fetch and not dest.exists():
            with urlopen(url, timeout=60) as stream:
                data = stream.read()
            require(digest(data) == expected, 'unexpected download ' + name)
            dest.write_bytes(data)
        require(digest(dest.read_bytes()) == expected, 'runtime hash ' + name)
    with tarfile.open(folder / 'rp.tgz') as bundle:
        for member in bundle:
            dest = folder / member.name
            require(not dest.exists() and dest.resolve().is_relative_to(folder / 'package')
                    and member.isfile(), 'invalid or previously extracted dependency')
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(bundle.extractfile(member).read())


def host_files():
    payload = tuple(tuple(p) for p in programs(stale_once=True))
    files = {'main.py': (HERE / 'pico_main.py').read_bytes(),
             'images.py': ('programs = ' + repr(payload) + '\n').encode()}
    for name in ('flex_host', 'routing_host', 'diagnostic_host', 'hardware_identity'):
        key = name + '.py'
        files[key] = (ROOT / 'demo/asic-bringup' / key).read_bytes()
    return files


def make_flash():
    from littlefs import LittleFS
    # The Pico v1.20 port expects LittleFS disk format 2.0.
    fs = LittleFS(block_size=4096, block_count=352, prog_size=256, disk_version=0x00020000)
    for name, data in host_files().items():
        with fs.open(name, 'wb') as out:
            out.write(data)
    return bytes(fs.context.buffer)


def simulate(root, mode, image):
    unit = root / mode
    unit.mkdir()
    sources = [root / name for name in RAM]
    if mode == 'gates':
        sources += [root / name for name in (*CELLS, NET)]
    else:
        sources += [ROOT / 'src' / name for name in RTL]
    subprocess.run(['iverilog', '-g2012', '-DFUNCTIONAL', '-s', 'pico_tb', '-I', ROOT/'src',
                    '-o', unit/'pico.vvp', *sources, HERE/'pico_tb.sv'], check=True)
    for case in ('drop', 'normal'):
        dest = unit / case
        dest.mkdir()
        (dest / 'littlefs.img').write_bytes(image)
        (dest / 'requests.hex').write_text(''.join(f'{v:02x}\n' for v in REQUESTS))
        pipes = [dest / n for n in ('request.fifo', 'response.fifo')]
        for fifo in pipes:
            os.mkfifo(fifo, 0o600)
        args = ['node', HERE / 'emulator.cjs', root/'runtime']
        if case == 'drop':
            args.append('--drop-ack')
        with (dest/'bench.log').open('w') as bench, (dest/'pico.log').open('w') as serial:
            chip = subprocess.Popen(['vvp', unit/'pico.vvp'], stdout=bench,
                                    stderr=subprocess.STDOUT, cwd=dest)
            pico = subprocess.Popen(args, stdout=serial, stderr=subprocess.STDOUT, cwd=dest)
            try:
                deadline = time.monotonic() + 1800
                while pico.poll() is None or chip.poll() is None:
                    require(pico.poll() in (0, None) and chip.poll() in (0, None)
                            and time.monotonic() < deadline, f'failed run, see {dest}')
                    time.sleep(0.1)
                require(pico.returncode == chip.returncode == 0, f'failed run, see {dest}')
            finally:
                for proc in (chip, pico):
                    if proc.poll() is None:
                        proc.kill()
                    proc.wait()
                for fifo in pipes:
                    fifo.unlink()
        require('PASS outputs released' in (dest/'bench.log').read_text(), 'final drive')
        print(mode, case, 'complete', flush=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--out', required=True, type=Path)
    cli.add_argument('--physical', required=True, type=Path)
    cli.add_argument('--fetch', action='store_true', help='download pinned public runtime files')
    cli.add_argument('--cache', type=Path, help='directory containing all three pinned downloads')
    args = cli.parse_args()
    require(bool(args.fetch) != bool(args.cache), 'choose --fetch or --cache')
    check_inputs()
    root = args.out.resolve()
    root.mkdir(parents=True, exist_ok=False)
    extract_models(args.physical, root, True)
    deps = root/'runtime'
    if args.cache:
        deps.mkdir()
        for key in DEPS:
            (deps/key).write_bytes((args.cache/key).read_bytes())
    runtime(deps, args.fetch)
    image = make_flash()
    save(root/'identity.json', {'littlefs_sha256': digest(image),
         'node': subprocess.check_output(['node', '--version'], text=True).strip(),
         'icarus': subprocess.check_output(['iverilog', '-V'],
                     stderr=subprocess.DEVNULL, text=True).splitlines()[0]})
    with ThreadPoolExecutor(2) as pool:
        jobs = [pool.submit(simulate, root, mode, image) for mode in ('rtl', 'gates')]
        for job in jobs:
            job.result()


if __name__ == '__main__':
    main()
