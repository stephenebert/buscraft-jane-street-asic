#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compile only; run inside the preserved local ARM64 Linux container."""
import argparse
import ctypes as C
import hashlib
import json
import re
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.linux_host_bridge import host
HERE = Path(__file__).resolve().parent
KERNEL = Path('/kernel-work/linux')
BUILD = Path('/kernel-work/build')


def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()


def run(output):
    if sys.flags.optimize:
        raise RuntimeError('Python optimization is forbidden: bridge evidence requires assertions')
    output.mkdir(parents=True, exist_ok=False)
    commands = []
    def command(args, name):
        p = subprocess.run([str(a) for a in args], text=True, capture_output=True, cwd=ROOT)
        (output / (name + '.stdout')).write_text(p.stdout)
        (output / (name + '.stderr')).write_text(p.stderr)
        commands.append(dict(args=[str(a) for a in args], returncode=p.returncode))
        if p.returncode: raise RuntimeError(name + ': ' + p.stderr)
        return p.stdout
    module = output / 'module'
    module.mkdir()
    for name in ('tt_linux_bridge.c', 'bridge_protocol.h', 'Makefile'):
        shutil.copy2(HERE / name, module / name)
    command(['make', '-C', KERNEL, 'O='+str(BUILD), 'M='+str(module), 'modules'], 'module-build')
    command(['gcc', '-Wall', '-Wextra', '-Werror', '-o', output / 'abi', HERE / 'abi.c'], 'abi-build')
    abi = json.loads(command([output / 'abi'], 'abi-run'))
    expected = dict(status=C.sizeof(host.Status), trigger=C.sizeof(host.Trigger),
                    chip_info=C.sizeof(host.ChipInfo), handle_request=C.sizeof(host.HandleRequest),
                    event_request=C.sizeof(host.EventRequest), event_data=C.sizeof(host.EventData),
                    prepare=host.ioc(2, 'T', 0x51, C.sizeof(host.Status)),
                    trigger_ioctl=host.ioc(1, 'T', 0x52, C.sizeof(host.Trigger)),
                    chip_ioctl=host.ioc(2, '\xb4', 1, C.sizeof(host.ChipInfo)),
                    handle_ioctl=host.ioc(3, '\xb4', 3, C.sizeof(host.HandleRequest)),
                    event_ioctl=host.ioc(3, '\xb4', 4, C.sizeof(host.EventRequest)))
    if abi != expected: raise RuntimeError('C/Python GPIO or bridge ABI mismatch')
    raw = command(['cpp', '-nostdinc', '-undef', '-D__DTS__', '-x', 'assembler-with-cpp',
              '-I', KERNEL / 'scripts/dtc/include-prefixes', '-I', KERNEL / 'include',
              '-I', KERNEL / 'arch/arm/boot/dts', KERNEL / 'arch/arm/boot/dts/bcm2711-rpi-4-b.dts'], 'cpp')
    base = output / 'pi4-base.dts'; base.write_text(raw)
    command(['dtc', '-@', '-I', 'dts', '-O', 'dtb', '-o', output / 'pi4-base.dtb', base], 'base-dtb')
    command(['dtc', '-@', '-I', 'dts', '-O', 'dtb', '-o', output / 'fixture.dtbo', HERE / 'tt-linux-bridge-overlay.dts'], 'overlay')
    command(['fdtoverlay', '-i', output / 'pi4-base.dtb', '-o', output / 'merged.dtb', output / 'fixture.dtbo'], 'apply-overlay')
    command(['dtc', '-I', 'dtb', '-O', 'dts', '-o', output / 'merged.dts', output / 'merged.dtb'], 'merged-dts')
    def get(node, prop, kind='i'):
        return command(['fdtget', '-t', kind, output / 'merged.dtb', node, prop], 'fdt-' + str(len(commands))).strip()
    controller = get('/__symbols__', 'i2c1', 's')
    gpio = get('/__symbols__', 'gpio', 's')
    pinmux = get('/__symbols__', 'i2c1_gpio2', 's')
    bridgepin = get('/__symbols__', 'tt_bridge_pins', 's')
    phandle = int(get(gpio, 'phandle'))
    observations = dict(
        host=get('/', 'model', 's'), controller=controller,
        controller_compatible=get(controller, 'compatible', 's'),
        clock_frequency=int(get(controller, 'clock-frequency')),
        pinmux=get(pinmux, 'brcm,pins'), pinmux_function=get(pinmux, 'brcm,function'),
        controller_pinctrl=get(controller, 'pinctrl-0'), pinmux_phandle=get(pinmux, 'phandle'),
        mcp_compatible=get(controller + '/gpio@20', 'compatible', 's'),
        mcp_address=get(controller + '/gpio@20', 'reg'),
        mcp_irq=get(controller + '/gpio@20', 'interrupts'),
        mcp_irq_parent=get(controller + '/gpio@20', 'interrupt-parent'),
        bridge_irq=get('/tt_linux_bridge', 'interrupts'),
        bridge_irq_parent=get('/tt_linux_bridge', 'interrupt-parent'),
        bridge_parent_gpio=get('/tt_linux_bridge', 'parent-gpios'),
        bridge_other_gpio=get('/tt_linux_bridge', 'other-gpios'),
        bridge_pinmux=get('/tt_linux_bridge', 'pinctrl-0'),
        bridge_pinmux_phandle=get(bridgepin, 'phandle'),
        bridge_pins=get(bridgepin, 'brcm,pins'), bridge_functions=get(bridgepin, 'brcm,function'),
        bridge_pulls=get(bridgepin, 'brcm,pull'))
    assert observations['host'] == 'Raspberry Pi 4 Model B'
    assert 'brcm,bcm2835-i2c' in observations['controller_compatible']
    assert observations['clock_frequency'] == 83333
    assert observations['pinmux'] == '2 3' and observations['pinmux_function'] == '4'
    assert observations['controller_pinctrl'] == observations['pinmux_phandle']
    assert observations['mcp_compatible'] == 'microchip,mcp23017' and observations['mcp_address'] == '32'
    assert observations['mcp_irq'] == observations['bridge_irq'] == '17 8'
    assert observations['mcp_irq_parent'] == observations['bridge_irq_parent'] == str(phandle)
    assert observations['bridge_parent_gpio'] == f'{phandle} 17 1'
    assert observations['bridge_other_gpio'] == f'{phandle} 27 1'
    assert observations['bridge_pinmux'] == observations['bridge_pinmux_phandle']
    assert observations['bridge_pins'] == '17 27' and observations['bridge_functions'] == observations['bridge_pulls'] == '0'
    command([sys.executable, '-m', 'unittest', 'discover', '-s', 'experiments/linux_host_bridge',
             '-p', 'test_host.py', '-v'], 'host-tests')
    command([sys.executable, '-m', 'unittest', 'discover', '-s', 'test',
             '-p', 'test_linux_host_clock_profile.py', '-v'], 'clock-profile-tests')
    names = ('.gitignore', 'Makefile', 'README.md', 'abi.c', 'bridge_protocol.h', 'host.py',
             'program.json', 'source-audit.json', 'test_host.py', 'tt-linux-bridge-overlay.dts',
             'tt_linux_bridge.c', 'verify.py')
    source_hashes = {str((HERE / name).relative_to(ROOT)): sha(HERE / name) for name in names}
    for name in ('demo/asic-bringup/clock_profiles.py', 'demo/asic-bringup/hardware_identity.py',
                 'test/test_linux_host_clock_profile.py'):
        source_hashes[name] = sha(ROOT / name)
    includes = sorted(set(re.findall(r'^# \d+ "(/kernel-work/[^"<>]+)"', raw, re.M)))
    report = dict(status='pass', scope='module API build, real Pi4 DT overlay application, C/Python ABI and host transcript controls',
                  kernel_revision='50bdc4d44110acb5f45670227b16b9fbbaf08527',
                  physical_execution=False, target_pi_kernel_binary_qualified=False,
                  host_profiles_tested={'legacy-v1':[0], 'flex-v2':[0,1], 'flex-v3':[0,1]},
                  controller_clock_profiles_transcript_tested=list(host.clock_profiles.NAMES),
                  kernel_config_sha256=sha(BUILD / '.config'), abi=abi, device_tree=observations,
                  module_sha256=sha(module / 'tt_linux_bridge.ko'), commands=commands,
                  sources=source_hashes, kernel_dt_sources={p:sha(Path(p)) for p in includes},
                  artifacts={p.name:sha(p) for p in output.glob('*') if p.is_file()})
    (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


if __name__ == '__main__':
    p = argparse.ArgumentParser(); p.add_argument('--out', type=Path, required=True)
    a = p.parse_args(); result = run(a.out.resolve()); print(json.dumps({k:result[k] for k in ('status','scope','physical_execution')}))
