#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Boot one Linux guest per case against the released RTL and the dual-engine fixture."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
import csv
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from experiments.hx711_linux.audit import audit
from experiments.hx711_linux.run import DEFAULT, HALF_CLOCKS, qmp_command, save, sha
from experiments.hx711_monitor.bridge import compile_bridge, sim_command
from experiments.hx711_monitor.firmware import monitor_program
from experiments.hx711_timing.firmware import channel_target, write_hex
from experiments.linux_integration.prepare_guest import make_initramfs, rootfs
from tools.check_buscraft_build import verify

SOURCE_RECEIPT = ROOT / 'experiments/hx711_linux/source-receipt.json'
RTL = ('src/flex_core.v', 'src/flex_loader.v', 'src/flex_top.v')
CAD = Path('/opt/oss-cad-suite/bin')
POLL_CYCLES = 400_000


def prepare_guest(kernel, module, output):
    """Repack the reviewed GPIO module with the actual application and pinned kernel."""
    expected = json.loads(SOURCE_RECEIPT.read_text())
    ref = expected['cases']['prepared']
    image = kernel / 'Image'
    driver = kernel / 'hx711.upstream.c'
    init = ROOT / 'experiments/hx711_linux/guest_init.sh'
    hashes = {'driver_sha256': sha(driver), 'image_sha256': sha(image), 'fixture_sha256': sha(module)}
    if any(value != ref[key] for key, value in hashes.items()):
        raise ValueError('Unrecognized kernel image, upstream driver or GPIO module')
    if sha(init) != expected['reviewed_sources_sha256']['experiments/hx711_linux/guest_init.sh']:
        raise ValueError('Changed HX711 Linux application')
    fs = output / 'rootfs'
    rootfs(fs)
    shutil.copy2(module, fs / 'gpio_bridge.ko')
    shutil.copy2(init, fs / 'init')
    (fs / 'init').chmod(0o755)
    initrd = output / 'initrd.cpio.gz'
    make_initramfs(fs, initrd)
    cmd = ['qemu-system-aarch64', '-machine', 'virt', '-cpu', 'cortex-a57',
           '-m', '256', '-smp', '2', '-display', 'none', '-monitor', 'none', '-nic', 'none',
           '-no-reboot', '-kernel', str(image), '-initrd', str(initrd),
           '-append', 'console=hvc0 rdinit=/init panic=1']
    dtb = output / 'virt.dtb'
    subprocess.run(cmd + ['-machine', f'dumpdtb={dtb}'], check=True)
    subprocess.run(['fdtput', '-t', 's', str(dtb), '/pl011@9000000', 'status', 'disabled'], check=True)
    hashes.update(initrd_sha256=sha(initrd), guest_init_sha256=sha(init), dtb_sha256=sha(dtb))
    return cmd + ['-dtb', str(dtb)], hashes


@contextmanager
def child(cmd, **kwargs):
    proc = subprocess.Popen(cmd, **kwargs)
    try:
        yield proc
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()


def serve(sim, vm_socket, qmp_socket, out):
    """Exchange each GPIO request with the running DUT, preserving the released timing."""
    conn, _ = vm_socket.accept()
    control, _ = qmp_socket.accept()
    with conn, control, control.makefile('rwb', buffering=0) as qmp, \
         (out / 'gpio.csv').open('w', newline='') as gpio, (out / 'pauses.csv').open('w', newline='') as pauses:
        conn.settimeout(60)
        control.settimeout(30)
        if 'QMP' not in json.loads(qmp.readline()):
            raise RuntimeError('QMP handshake failed')
        qmp_command(qmp, 'qmp_capabilities')
        writer = csv.writer(gpio)
        writer.writerow(['seq', 'request', 'cycles', 'time_ps', 'sck', 'dout', 'reply'])
        paused = csv.writer(pauses)
        paused.writerow(['seq', 'cycles', 'gate_end_time_ps', 'host_wait_seconds'])
        previous = None
        after_fall = previous_busy = False
        seq = 0
        while (request := conn.recv(1).decode('ascii')):
            if request not in ('G', 'H', 'L', 'a', 'b'):
                raise RuntimeError(f'Unexpected UART request {request!r}')
            seq += 1
            poll = request == 'G' and not after_fall
            long_poll = poll and previous_busy
            delay = POLL_CYCLES if long_poll else (HALF_CLOCKS if request in ('H', 'L') else 0)
            if long_poll:
                start = time.monotonic()
                qmp_command(qmp, 'stop')
                if qmp_command(qmp, 'query-status')['running']:
                    raise RuntimeError('QEMU did not stop during model wait')
            op = {'H': 1, 'L': 2}.get(request, 0)
            print(op, delay, file=sim.stdin, flush=True)
            fields = sim.stdout.readline().split()
            if len(fields) != 4 or fields[0] != 'PIN':
                raise RuntimeError(f'Unexpected bridge response {fields}')
            _, now, sck, dout = fields
            reply = dout if request == 'G' else 'K'
            writer.writerow([seq, request, delay, now, sck, dout, reply])
            gpio.flush()
            conn.sendall(reply.encode('ascii'))
            if long_poll:
                qmp_command(qmp, 'cont')
                if not qmp_command(qmp, 'query-status')['running']:
                    raise RuntimeError('QEMU did not resume after model wait')
                paused.writerow([seq, delay, now, round(time.monotonic() - start, 3)])
            if request in ('G', 'H', 'L'):
                after_fall = request == 'L' and previous == 'H'
                previous_busy = poll and dout == '1'
                previous = request


def boot(profile, enabled, output, binary, qcmd, common):
    case = output / f"{profile}-{'on' if enabled else 'off'}"
    case.mkdir()
    samples = dict(DEFAULT)
    if profile == 'stale':
        samples['b32'] = samples['a128']
    sensor = channel_target(**samples, prepared=True)
    observer = monitor_program().words
    write_hex(case / 'firmware.hex', sensor)
    write_hex(case / 'monitor.hex', observer)
    simcmd = list(map(str, sim_command(binary, case, len(sensor), len(observer), enabled, vvp=str(CAD / 'vvp'))))
    with tempfile.TemporaryDirectory() as temp, ExitStack() as stack:
        endpoints = []
        for name in ('pins.sock', 'qmp.sock'):
            listener = stack.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
            listener.settimeout(30)
            listener.bind(str(Path(temp) / name))
            listener.listen(1)
            endpoints.append(listener)
        vmcmd = qcmd + ['-chardev', f'socket,id=pins,path={endpoints[0].getsockname()}',
                        '-serial', 'chardev:pins', '-device', 'virtio-serial-device',
                        '-chardev', f'file,id=console,path={case}/console.log',
                        '-device', 'virtconsole,chardev=console',
                        '-qmp', f'unix:{endpoints[1].getsockname()},server=off']
        manifest = dict(common, profile=profile, monitor_enabled=enabled, firmware_inputs=samples,
                        firmware_words=len(sensor), monitor_words=len(observer),
                        firmware_sha256=sha(case / 'firmware.hex'), monitor_sha256=sha(case / 'monitor.hex'),
                        qemu=vmcmd, simulator=simcmd)
        save(case / 'run.json', manifest)
        simlog = stack.enter_context((case / 'sim.log').open('w'))
        qlog = stack.enter_context((case / 'qemu.log').open('w'))
        sim = stack.enter_context(child(simcmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=simlog, text=True, bufsize=1))
        if (first := sim.stdout.readline().strip()) != 'READY':
            raise RuntimeError(f'Bridge failed to initialize: {first}')
        vm = stack.enter_context(child(vmcmd, stdout=qlog, stderr=subprocess.STDOUT))
        serve(sim, *endpoints, case)
        if vm.wait(timeout=20):
            raise RuntimeError('Linux guest failed')
        print('9 0', file=sim.stdin, flush=True)
        if sim.wait(timeout=10):
            raise RuntimeError('RTL simulator failed')
    result = audit(case)
    save(case / 'audit.json', result)
    if not result['execution_pass']:
        raise RuntimeError(f'Application or sensor bus audit failed in {case}')
    print(f'{case.name}: {result["actual_app_codes"]}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kernel', type=Path, help='Released HX711 Linux kernel directory with Image and hx711.upstream.c')
    parser.add_argument('module', type=Path, help='Matching reviewed gpio_bridge.ko')
    parser.add_argument('output', type=Path, help='New directory')
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir()
    qcmd, guest_hashes = prepare_guest(args.kernel.resolve(), args.module.resolve(), output)
    binding = verify()
    binary = output / 'bridge.vvp'
    compile_bridge(binary, [ROOT / name for name in RTL], iverilog=str(CAD / 'iverilog'))
    sources = [*RTL, 'experiments/hx711_monitor/firmware.py', 'experiments/hx711_monitor/bridge.v',
               'experiments/hx711_monitor/bridge.py', 'experiments/hx711_timing/loader_tasks.vh',
               'experiments/hx711_monitor/linux/run.py', 'experiments/hx711_linux/audit.py']
    common = dict(guest_hashes, implementation='released build-4 RTL, functional simulation',
                  clock_ns=25, half_cycles=HALF_CLOCKS, poll_cycles=POLL_CYCLES,
                  fast_conversion=False, prepared=True, vm_paused_during_conversion_poll=True,
                  runtime_image=os.environ.get('BUSCRAFT_RUNTIME_DIGEST'),
                  qemu_version=subprocess.check_output(['qemu-system-aarch64', '--version'], text=True).splitlines()[0],
                  source_sha256={name: sha(ROOT / name) for name in sources},
                  release_evidence_sha256=binding['archived_hook_build']['evidence_sha256'], compiled_sim_sha256=sha(binary))
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = [pool.submit(boot, profile, enabled, output, binary, qcmd, common)
                for profile in ('nominal', 'stale') for enabled in (False, True)]
        for job in jobs:
            job.result()


if __name__ == '__main__':
    main()
