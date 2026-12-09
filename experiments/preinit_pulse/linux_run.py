# SPDX-License-Identifier: Apache-2.0
"""Prepare and run four fresh pre-initialization Linux boots, without a kernel rebuild.

``prepare`` freezes source/program/binary inputs on the host; ``run`` executes
inside the already qualified ARM64 runtime with the frozen source on PYTHONPATH.
The caller supplies read-only artifact and source mounts and retains dependency
provenance. This module never connects to another computer or changes a repo.
"""
import argparse
import bisect
import concurrent.futures
from datetime import datetime, timezone
import difflib
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
HERE = Path('experiments/preinit_pulse')
RTL = ('src/flex_top.v', 'src/flex_loader.v', 'src/flex_core.v')
TEMPO_RTL = ('vendor/tempo/src/tt_um_protocol_emulator.v',
             'vendor/tempo/src/tempo_core.v', 'vendor/tempo/src/tempo_fifo.v')
CASES = [dict(id=implementation+'-'+mode, implementation=implementation,
              output_mode=mode, delay_ps=10_000_000, width_ps=1_800_000_000,
              expected_notifications=int(mode == 'pulse'))
         for implementation in ('flex-v3', 'tempo') for mode in ('pulse', 'none')]


def require(value, message):
    if not value:
        raise ValueError(message)


def read(path):
    return json.loads(Path(path).read_text())


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2)+'\n')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def source_manifest(tempo_source):
    from experiments.short_pulse_linux.run import source_manifest as retained_sources
    sources = {name:ROOT/name for name in retained_sources()}
    for source in (ROOT/HERE).iterdir():
        if source.is_file() and source.suffix in ('.py', '.md', '.json', '.v', '.sh', '.c'):
            sources[str(source.relative_to(ROOT))] = source
    plan = ROOT/'docs/archive/plans/preinit-pulse-plan.md'
    require(plan.is_file(), 'predeclared plan must exist before preparation')
    sources[str(plan.relative_to(ROOT))] = plan
    for name in ('tempo_program.py', 'audit.py'):
        sources['experiments/short_pulse_comparison/'+name] = ROOT/'experiments/short_pulse_comparison'/name
    vendor = Path(tempo_source)
    if not (vendor/'src').is_dir():
        vendor /= 'protocol_emulator'
    lock = read(ROOT/'experiments/robust_trigger/source-lock.json')['files']
    for name in ('src/tt_um_protocol_emulator.v', 'src/tempo_core.v', 'src/tempo_fifo.v',
                 'software/assembler.py', 'LICENSE'):
        require(sha(vendor/name) == lock['protocol_emulator/'+name]['sha256'], 'unpinned Tempo source: '+name)
        sources['vendor/tempo/'+name] = vendor/name
    return sources


def binary_manifest(artifacts, fixture, guest):
    from experiments.short_pulse_linux.run import binary_manifest as retained_binaries
    return retained_binaries(Path(artifacts), Path(fixture), Path(guest))


def verify_guest_receipt(receipt, guest_sha256, runtime_image):
    require(receipt['schema'] == 'preinit-linux-guest-build-v1' and receipt['status'] == 'passed',
            'guest build did not pass')
    require(receipt['runtime_image'] == runtime_image and receipt['guest_sha256'] == guest_sha256,
            'guest build runtime or binary differs')
    original = ROOT/'experiments/short_pulse_linux/guest.c'
    modified = ROOT/HERE/'guest.c'
    before = original.read_text()
    old = '        if (now_ms() - started > 120000) { errno = ETIMEDOUT; die("IRQ observation never settled"); }'
    new = ('        /* Infrastructure wall-time allowance only: slow local co-simulation\n'
           '         * does not change the 1000 queries or their 5 us simulated quantum. */\n'
           '        if (now_ms() - started > 3600000) { errno = ETIMEDOUT; die("IRQ observation never settled"); }')
    require(before.count(old) == 1 and before.replace(old, new) == modified.read_text(),
            'guest differs beyond the declared infrastructure timeout')
    require(receipt['source_sha256'] == sha(modified) and receipt['original_source_sha256'] == sha(original),
            'guest build source identity differs')
    require(all(sha(ROOT/name) == digest for name, digest in receipt['sources'].items()),
            'guest build dependency source differs')
    expected_diff = ''.join(difflib.unified_diff(before.splitlines(keepends=True),
        modified.read_text().splitlines(keepends=True), fromfile=str(original.relative_to(ROOT)),
        tofile=str(modified.relative_to(ROOT))))
    require(receipt['exact_source_diff'] == expected_diff, 'guest source diff differs')


def prepare(output, artifacts, fixture, guest, tempo_source, runtime_image, dependency_binding,
            guest_build_receipt=None):
    from experiments.short_pulse_linux.program import firmware, uart_firmware
    from experiments.preinit_pulse.tempo_program import firmware as tempo_firmware
    output = Path(output).resolve()
    require(not output.exists(), 'refusing existing preparation output')
    require(re.fullmatch(r'sha256:[0-9a-f]{64}', runtime_image), 'immutable runtime image required')
    dependency_binding = Path(dependency_binding).resolve()
    require(read(dependency_binding)['status'] == 'passed', 'dependency qualification did not pass')
    runtime_binding = dependency_binding.parent/'runtime-binding.json'
    require(read(runtime_binding)['linux_image'] == runtime_image, 'requested runtime differs from accepted dependencies')
    guest_binding = dict(mode='caller-supplied guest identified by binary hash; no prior byte identity inferred')
    if guest_build_receipt is not None:
        receipt = read(guest_build_receipt)
        verify_guest_receipt(receipt, sha(guest), runtime_image)
        guest_binding = dict(mode='separately rebuilt guest with infrastructure wall-time guard extended only',
            receipt_sha256=sha(guest_build_receipt), source_sha256=receipt['source_sha256'],
            original_source_sha256=receipt['original_source_sha256'],
            wall_guard_ms=3_600_000, original_wall_guard_ms=120_000,
            simulated_queries=1000, simulated_query_quantum_ps=5_000_000,
            same_binary_for_all_arms=True)
    output.mkdir(parents=True)
    (output/'source').mkdir()
    (output/'programs').mkdir()
    (output/'binaries').mkdir()
    (output/'dependency').mkdir()
    for name in ('completion.json', 'runtime-binding.json', 'lifecycle.json', 'declaration.json'):
        shutil.copy2(dependency_binding.parent/name, output/'dependency'/name)
    if guest_build_receipt is not None:
        shutil.copy2(guest_build_receipt, output/'dependency/guest-build-receipt.json')
    sources = source_manifest(tempo_source)
    hashes = {name:sha(source) for name, source in sorted(sources.items())}
    for name, source in sources.items():
        destination = output/'source'/name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        require(sha(destination) == hashes[name], 'source snapshot differs: '+name)
    for name, source in (('kernel_fixture.ko', fixture), ('guest', guest)):
        shutil.copy2(source, output/'binaries'/name)
    program_hashes = {}
    for spec in CASES:
        mode = spec['output_mode']
        if spec['implementation'] == 'flex-v3':
            pulse = firmware(200, 36_000 if mode == 'pulse' else None, mode)
            program = dict(bits_per_word=16, engines=[dict(engine=0, words=uart_firmware()),
                                                     dict(engine=1, words=list(pulse.words))])
        else:
            program = tempo_firmware(10, 1800, source_root=tempo_source, output_mode=mode)
        program.update(implementation=spec['implementation'], output_mode=mode,
                       delay_ps=spec['delay_ps'], width_ps=spec['width_ps'])
        path = output/'programs'/(spec['id']+'.json')
        save(path, program)
        program_hashes[path.name] = sha(path)
    inputs = binary_manifest(artifacts, fixture, guest)
    freeze = dict(schema='preinit-linux-freeze-v1', execution_authorized=True,
        frozen_at_utc=datetime.now(timezone.utc).isoformat(), cases=CASES,
        source_manifest=hashes, programs=program_hashes, input_binaries=inputs,
        runtime_image=runtime_image, dependency_completion_sha256=sha(dependency_binding),
        dependency_runtime_binding_sha256=sha(runtime_binding),
        dependency_source=str(dependency_binding), controller_quantum_ps=50_000,
        source_parent_commit=subprocess.check_output(['git', '-C', str(ROOT), 'rev-parse', 'HEAD'], text=True).strip(),
        source_identity_note='Git parent is context; exact new and modified executed files are bound by source_manifest.',
        guest_condition='late', kernel_variant='complete_fix', guest_binding=guest_binding,
        dependency_mode='reuse accepted fresh runtime/kernel/modules and fixture; guest separately bound',
        intent='arm pulse and UART before the first actual driver configuration transfer',
        limits=['Complete digital Linux co-simulation, not calibrated real-time Linux or physical hardware.',
                'No driver, kernel, fixture, flex-v3 RTL or prior evidence is modified.',
                'Any guest infrastructure-timeout change is separately disclosed and used identically by both implementations.'])
    save(output/'freeze.json', freeze)
    return freeze


def case_run(output, spec, artifacts, fixture, guest, timeout):
    from experiments.short_pulse_linux import run as retained
    retained.BASE = artifacts
    case = output/spec['id']
    case.mkdir()
    retained.initramfs(case, 'complete_fix', 'late', fixture, guest)
    wire = case/'wire'
    wire.mkdir()
    sock = Path('/tmp')/('preinit-linux-'+str(os.getpid())+'-'+spec['id']+'.sock')
    require(not sock.exists(), 'refusing existing QEMU socket')
    verilog = RTL if spec['implementation'] == 'flex-v3' else TEMPO_RTL
    top = 'tt_um_stephen_ebert_flex' if spec['implementation'] == 'flex-v3' else 'tt_um_protocol_emulator'
    make = case/'Makefile'
    make.write_text('\n'.join([
        'SIM = icarus', 'TOPLEVEL_LANG = verilog', 'TOPLEVEL = tb',
        'COCOTB_TEST_MODULES = experiments.preinit_pulse.linux_bench',
        'VERILOG_SOURCES = '+' '.join(str(ROOT/name) for name in (*verilog, 'experiments/linux_integration/tb.v')),
        'COMPILE_ARGS += -g2012 -DASIC_TOP='+top,
        'include $(shell cocotb-config --makefiles)/Makefile.sim', '']))
    env = dict(os.environ)
    for key in ('COCOTB_TESTCASE', 'TESTCASE', 'COCOTB_TEST_FILTER', 'GATES', 'VERILOG_SOURCES',
                'SIM_BUILD', 'COCOTB_RESULTS_FILE', 'COCOTB_TEST_MODULES', 'MODULE', 'TOPLEVEL', 'SIM'):
        env.pop(key, None)
    env.update(PYTHONPATH=str(ROOT), LINUX_OUTPUT=str(wire), LINUX_BRIDGE_SOCKET=str(sock),
        LINUX_RPC_TIMEOUT=str(timeout), PREINIT_IMPLEMENTATION=spec['implementation'],
        PREINIT_PROGRAM=str(output/'programs'/(spec['id']+'.json')),
        COCOTB_RANDOM_SEED='20261010', SHORT_PULSE_SPEC=json.dumps(dict(id=spec['id'],
            position='relative_to_first_intfa_ack', delay_clocks=200,
            pulse_width_clocks=36_000 if spec['output_mode'] == 'pulse' else None,
            output_mode=spec['output_mode'])))
    simcmd = ['make', '-C', str(case), '-f', str(make), 'sim', 'PYTHON='+sys.executable,
              'COCOTB_RESULTS_FILE='+str(case/'results.xml'), 'SIM_BUILD='+str(case/'sim_build'),
              'CMD=/opt/oss-cad-suite/bin/iverilog', 'ICARUS_BIN_DIR=/opt/reviewer/icarus-bin']
    qcmd = ['qemu-system-aarch64', '-machine', 'virt', '-cpu', 'cortex-a57', '-smp', '2', '-m', '256',
            '-display', 'none', '-serial', 'stdio', '-monitor', 'none', '-no-reboot', '-nic', 'none',
            '-kernel', str(artifacts/'kernel-artifacts/Image'), '-initrd', str(case/'initramfs.cpio.gz'),
            '-append', 'console=ttyAMA0 rdinit=/init panic=1', '-device', 'virtio-serial-device',
            '-chardev', 'socket,id=bridge,path='+str(sock),
            '-device', 'virtserialport,chardev=bridge,name=protocol,nr=1']
    save(case/'commands.json', dict(simulator=simcmd, qemu=qcmd))
    start = time.monotonic()
    qemu = None
    failure = None
    with (case/'simulation.log').open('w') as slog, (case/'console.log').open('w') as qlog:
        sim = subprocess.Popen(simcmd, env=env, stdout=slog, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic()+60
            while not (sock.exists() and (wire/'socket-ready.json').is_file()):
                if sim.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError('pre-armed RTL bridge did not start')
                time.sleep(0.1)
            ready = read(wire/'socket-ready.json')
            require(ready['prearmed'] and ready['armed_ps'] < ready['arm_completed_ps'] <= ready['t_ps'],
                    'socket became ready before public arming')
            qemu = subprocess.Popen(qcmd, stdout=qlog, stderr=subprocess.STDOUT)
            deadline = time.monotonic()+timeout
            while qemu.poll() is None:
                if sim.poll() not in (None, 0):
                    raise RuntimeError('RTL bridge failed while Linux ran')
                if time.monotonic() > deadline:
                    raise RuntimeError('guest exceeded execution timeout')
                time.sleep(0.1)
            sim.wait(timeout=timeout)
        except Exception as error:
            failure = str(error)
        finally:
            for process in (qemu, sim):
                if process is not None and process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
    if sock.exists():
        sock.unlink()
    tests = list(ET.parse(case/'results.xml').iter('testcase')) if (case/'results.xml').exists() else []
    passed = (len(tests) == 2 and {test.get('name') for test in tests} ==
              {'linux_kernel_bridge', 'isolated_uart_reference'} and
              not any(test.find(tag) is not None for test in tests for tag in ('failure', 'error', 'skipped')))
    receipt = dict(schema='preinit-linux-case-execution-v1', **spec, elapsed_seconds=time.monotonic()-start,
        simulator_passed=passed, simulator_exit=sim.returncode,
        qemu_exit=None if qemu is None else qemu.returncode, infrastructure_error=failure,
        kernel_sha256=sha(artifacts/'kernel-artifacts/Image'), initramfs_sha256=sha(case/'initramfs.cpio.gz'),
        fixture_sha256=sha(fixture), guest_sha256=sha(guest))
    save(case/'execution.json', receipt)
    require(not failure and passed and receipt['qemu_exit'] == receipt['simulator_exit'] == 0,
            'incomplete Linux case; all logs retained: '+spec['id'])
    return receipt


def loaded_images(rows, implementation, program):
    """Reconstruct instruction memory from public request/ACK handshakes."""
    memories = [{}, {}]
    pointers = [0, 0]
    word_parts = [{}, {}]
    request = 0
    pending = None
    low = high = selected = None
    address_low = address_high = data_low = None
    starts = []
    registers = [{}, {}]
    for row in rows:
        if not row['rst_n']:
            require(not starts, 'reset after public START')
            request = (row['ui_in'] >> (7 if implementation == 'tempo' else 0)) & 1
            continue
        req = (row['ui_in'] >> (7 if implementation == 'tempo' else 0)) & 1
        fields = row['ui_in'] & (127 if implementation == 'tempo' else 254)
        if pending is not None:
            require(fields == pending[1], 'host fields changed before acknowledgement')
        if req != request:
            require(pending is None, 'overlapping host request')
            pending = (req, fields, row['t_ps'])
            request = req
        ack = (row['uo_out'] >> (4 if implementation == 'tempo' else 0)) & 1
        if pending is None or ack != pending[0]:
            continue
        _, fields, begin = pending
        require(not row['uo_out'] & 128, 'public loader fault')
        if implementation == 'flex-v3':
            engine = (fields >> 3) & 1
            transport = (fields >> 1) & 3
            nibble = fields >> 4
            if transport == 0:
                require(low is high is None, 'incomplete flex byte before next byte')
                low, selected = nibble, engine
            elif transport == 1:
                require(low is not None and high is None and engine == selected, 'unpaired flex high nibble')
                high = nibble
            elif transport == 2:
                require(low is not None and high is not None and engine == selected, 'unpaired flex command')
                value = low | high << 4
                low = high = None
                if nibble == 0:
                    pointers[engine] = value
                elif nibble == 1:
                    word_parts[engine][0] = value
                elif nibble == 2:
                    require(0 in word_parts[engine], 'unpaired flex program word')
                    memories[engine][pointers[engine]] = word_parts[engine].pop(0) | value << 8
                    pointers[engine] += 1
                elif nibble == 3 and value == 2:
                    memories[engine] = {}
                    word_parts[engine] = {}
                    pointers[engine] = 0
                elif nibble == 3 and value == 1:
                    starts.append(dict(engine=engine, request_ps=begin, ack_ps=row['t_ps']))
            else:
                require(transport == 3 and low is high is None, 'bad flex readback')
        else:
            command, nibble = fields >> 4, fields & 15
            if command == 0:
                address_low = nibble
            elif command == 1:
                address_high = nibble
            elif command == 2:
                data_low = nibble
            elif command == 3:
                require(None not in (address_low, address_high, data_low), 'incomplete Tempo write')
                address = address_low | address_high << 4
                value = data_low | nibble << 4
                engine, register = address >> 7, address & 127
                if address == program['arm']['address']:
                    require(value == program['arm']['value'], 'wrong global Tempo arm')
                    starts.append(dict(engine='both', request_ps=begin, ack_ps=row['t_ps']))
                elif register == 2:
                    pointers[engine] = value
                elif register in (3, 4):
                    word_parts[engine][register] = value
                elif register == 5:
                    require(3 in word_parts[engine] and 4 in word_parts[engine], 'incomplete Tempo instruction')
                    memories[engine][pointers[engine]] = word_parts[engine][3] | word_parts[engine][4] << 8 | value << 16
                    pointers[engine] += 1
                    word_parts[engine] = {}
                else:
                    registers[engine][register] = value
                address_low = address_high = data_low = None
            else:
                raise ValueError('unexpected Tempo transport operation')
        pending = None
    require(pending is None, 'unacknowledged public loader request')
    for engine in (0, 1):
        expected = program['engines'][engine]['words']
        require(sorted(memories[engine]) == list(range(len(expected))) and
                [memories[engine][i] for i in range(len(expected))] == expected,
                'actual public loaded image differs from frozen program')
        if implementation == 'tempo':
            require(all(registers[engine].get(address) == value for address, value in
                        program['engines'][engine]['register_writes']), 'Tempo configuration differs')
    require([entry['engine'] for entry in starts] == ([1, 0] if implementation == 'flex-v3' else ['both']),
            'unexpected public arming sequence')
    return dict(starts=starts, words=[len(memory) for memory in memories])


def normalized(obs):
    rows = []
    for original in obs['pin_rows']:
        row = dict(original)
        row.update(uart=(row['uio_in'] >> 3) & 1,
                   external=row['sda'] << 6 | row['scl'] << 4 | row['irq_n'] << 7 | 8)
        rows.append(row)
    return rows


def audit_case(directory, spec, freeze, observations_only=False):
    from experiments.short_pulse_comparison import audit as wire
    from experiments.short_pulse_linux import audit as retained
    from experiments.race_window.audit_console import normalize_console
    directory = Path(directory)
    obs = read(directory/'wire/observations.json')
    isolated = read(directory/'wire/uart-isolated.json')
    execution = read(directory/'execution.json')
    console, normalizations = normalize_console((directory/'console.log').read_text())
    require(execution['simulator_passed'] and execution['simulator_exit'] == execution['qemu_exit'] == 0 and
            execution['infrastructure_error'] is None, 'incomplete execution')
    require(obs['finished'] and obs['failure'] is None and isolated['finished'] and isolated['failure'] is None,
            'incomplete wire observations')
    inputs = freeze['input_binaries']
    if 'receipt_sha256' in freeze.get('guest_binding', {}):
        receipt_path = directory.parent/'dependency/guest-build-receipt.json'
        require(sha(receipt_path) == freeze['guest_binding']['receipt_sha256'], 'guest build receipt changed')
        verify_guest_receipt(read(receipt_path), inputs['guest_sha256'], freeze['runtime_image'])
    for key in ('kernel_sha256', 'fixture_sha256', 'guest_sha256'):
        require(execution[key] == inputs[key], 'execution binary identity differs: '+key)
    if not observations_only:
        require(sha(directory/'initramfs.cpio.gz') == execution['initramfs_sha256'], 'boot archive changed')
        archive = retained.cpio_files(gzip.decompress((directory/'initramfs.cpio.gz').read_bytes()))
        expected = {'kernel_fixture.ko':inputs['fixture_sha256'], 'guest':inputs['guest_sha256'],
                    'regmap-i2c.ko':inputs['regmap_sha256'], **inputs['driver_modules']['complete_fix']}
        for name, digest in expected.items():
            require(sha(directory/'rootfs'/name) == digest and hashlib.sha256(archive[name]).hexdigest() == digest,
                    'wrong actually booted binary: '+name)
        require(b'/guest late' in archive['init'], 'wrong actual guest condition')
    rows, reference_rows = normalized(obs), normalized(isolated)
    retained.validate_rows(rows, obs['end_ps'])
    retained.validate_rows(reference_rows, isolated['end_ps'])
    program_path = directory.parent/'programs'/(spec['id']+'.json')
    require(sha(program_path) == freeze['programs'][program_path.name], 'frozen program changed')
    program = read(program_path)
    require(obs['program'] == isolated['program'] == program, 'observed program identity differs')
    loaded = loaded_images(rows, spec['implementation'], program)
    reference_loaded = loaded_images(reference_rows, spec['implementation'], program)
    require(loaded['starts'][-1]['request_ps'] <= obs['armed_ps'] <= loaded['starts'][-1]['ack_ps'],
            'claimed pre-arm epoch lacks public request/ACK evidence')
    require(reference_loaded['starts'][-1]['request_ps'] <= isolated['armed_ps'] <= reference_loaded['starts'][-1]['ack_ps'],
            'isolated arming epoch lacks public evidence')
    wire.check_host_and_ownership(rows, obs['armed_ps'], obs['end_ps'])
    wire.check_host_and_ownership(reference_rows, isolated['armed_ps'], isolated['end_ps'])
    require(obs['end_ps']-obs['armed_ps'] == isolated['end_ps']-isolated['armed_ps'], 'UART reference duration differs')
    busy_uart = wire.projection(rows, obs['armed_ps'], obs['end_ps'])
    idle_uart = wire.projection(reference_rows, isolated['armed_ps'], isolated['end_ps'])
    require(busy_uart == idle_uart, 'concurrent UART value/OE/edge trace differs from isolated run')
    uart = wire.decode_uart(busy_uart)
    require(all(row['sda'] == row['scl'] == 1 and row['gpa0'] == 0 for row in reference_rows),
            'isolated reference did not remain idle/no-event')
    for row in rows:
        require(row['sda'] == row['uio_in'] >> 6 & 1 and row['scl'] == row['uio_in'] >> 4 & 1 and
                row['gpa0'] == row['uio_in'] >> 1 & 1 and row['irq_n'] == row['uio_in'] >> 7 & 1,
                'public input aliases differ')
        require(row['scl'] == row['controller_drive'] >> 1 & 1 and
                row['sda'] == (row['controller_drive'] & 1) & int(not row['peer_sda_low']) and
                row['irq_n'] == int(not row['peer_irq_low']), 'resolved controller/peer wire differs')
        require(not row['uio_oe'] & ~10, 'undeclared output ownership')
        require(row['uart'] == (row['uio_out'] >> 3 & 1 if row['uio_oe'] & 8 else 1), 'UART public resolution differs')
        require(row['gpa0'] == (row['uio_out'] >> 1 & 1 if row['uio_oe'] & 2 else 0), 'event public resolution differs')
    decoded = retained.frames(rows)
    require(all(pulse['fall']-pulse['rise'] == 5_000_000 for frame in decoded for pulse in frame['pulses']),
            'actual I2C high periods differ from common bus cadence')
    device = retained.device_contract(rows, decoded)
    retained.peer_crosscheck(obs, device)
    rpc = obs['rpc']
    requests, replies = rpc[::2], rpc[1::2]
    require(len(rpc) % 2 == 0 and all(r['direction'] == 'request' for r in requests) and
            all(r['direction'] == 'reply' for r in replies), 'unpaired RPC ledger')
    req, rep = [r['payload'] for r in requests], [r['payload'] for r in replies]
    require([r['id'] for r in req] == [r['id'] for r in rep] == list(range(1, len(req)+1)), 'RPC sequence differs')
    require(all(b['t_ps'] >= a['t_ps'] for a, b in zip(rpc, rpc[1:])), 'nonmonotonic RPC ledger')
    for prefix, expected in (('LI_REQUEST ', req), ('LI_RESPONSE ', rep)):
        require([json.loads(line[len(prefix):]) for line in console.splitlines() if line.startswith(prefix)] == expected,
                'actual Linux console differs from transport ledger')
    require(sum(r['op'] == 'arm' for r in req) == 1 and req[-1]['op'] == 'finish', 'wrong readiness/finish ordering')
    readiness = next(i for i, entry in enumerate(req) if entry['op'] == 'arm')
    require(req[readiness]['condition'] == 'late', 'wrong readiness condition')
    require(obs['metadata']['readiness_rpc_ps'] == requests[readiness]['t_ps'], 'wrong readiness timestamp')
    xfers = [(a, b) for a, b in zip(req, rep) if a['op'] == 'xfer']
    require(len(xfers) == len(obs['transfers']) > 0, 'transport/transfer inventory differs')
    require(obs['armed_ps'] < obs['arm_completed_ps'] <= obs['metadata']['socket_ready_ps'] <=
            requests[0]['t_ps'] <= obs['transfers'][0]['begin_ps'], 'actual first Linux transfer precedes pre-arm')
    frame_index = 0
    configured = {}
    prior_transfers = sum(r['op'] == 'xfer' for r in req[:readiness])
    post_ready = []
    for transfer_index, ((request, reply), transfer) in enumerate(zip(xfers, obs['transfers']), 1):
        require(request['msgs'] == transfer['messages'] and reply['status'] == len(request['msgs']) and
                reply['data'] == transfer['sampled_bytes'] and transfer['armed'], 'I2C request/response differs')
        pointer = None
        for message_index, msg in enumerate(request['msgs']):
            require(frame_index < len(decoded), 'missing public I2C frame')
            frame = decoded[frame_index]
            frame_index += 1
            reading = bool(msg['flags'] & 1)
            payload = reply['data'][message_index] if reading else msg['data']
            require(frame['bytes'] == [msg['addr'] << 1 | int(reading)]+payload,
                    'public I2C bytes differ from actual Linux transfer')
            require(frame['acks'] == ([0]+[0]*(len(payload)-1)+[1] if reading else [0]*(len(payload)+1)),
                    'actual ACK/NACK differs')
            require(frame['end_kind'] == ('stop' if message_index == len(request['msgs'])-1 else 'restart') and
                    transfer['begin_ps'] <= frame['begin'] < frame['end'] <= transfer['end_ps'],
                    'wire frame outside actual transfer')
            if not reading:
                pointer = payload[0]
                if transfer_index <= prior_transfers:
                    for offset, value in enumerate(payload[1:]):
                        configured[pointer+offset] = value
            elif transfer_index > prior_transfers:
                post_ready.append(dict(pointer=pointer, data=payload, frame=frame))
    require(frame_index == len(decoded), 'unrequested I2C traffic')
    require(all(configured.get(register) == value for register, value in
                ((0, 127), (1, 127), (4, 1), (5, 0), (8, 0), (9, 0))), 'actual Linux interrupt/pin setup differs')
    require('PHYSICAL_PROFILE GPIO7=output-low GPIO15=output-low fd=' in console, 'physical-profile ioctl adapter absent')
    first_intf = next((entry for entry in post_ready if entry['pointer'] == 14), None)
    require(first_intf is not None and first_intf['data'] == [0, 0], 'initial INTF snapshot differs')
    anchor = first_intf['frame']['pulses'][8]['fall']
    event_edges = [(b['t_ps'], b['gpa0']) for a, b in zip(rows, rows[1:]) if a['gpa0'] != b['gpa0']]
    if spec['output_mode'] == 'pulse':
        require(len(event_edges) == 2 and [value for _, value in event_edges] == [1, 0], 'missing/additional pulse edge')
        rise, fall = event_edges[0][0], event_edges[1][0]
        require(anchor+spec['delay_ps'] <= rise <= anchor+spec['delay_ps']+2_000_000 and
                fall-rise == spec['width_ps'], 'actual pulse timing differs from declaration')
        require(all(row['uio_oe'] & 2 for row in rows if rise <= row['t_ps'] <= fall), 'pulse edge not actively driven')
    else:
        require(not event_edges and all(row['gpa0'] == 0 for row in rows), 'no-event firmware generated a pulse')
        rise = fall = None
    queries = [(a, b) for a, b in zip(requests, replies) if a['payload']['op'] == 'irq']
    require(len(queries) == 1000 and all(b['t_ps']-a['t_ps'] == 5_000_000 for a, b in queries), '5ms query horizon differs')
    horizon = re.findall(r'^RW_CLOCK_HORIZON queries=(\d+) quantum_clocks=(\d+) unmask_before=(\d+) first_completion=(\d+) unmask_final=(\d+)$', console, re.M)
    require(len(horizon) == 1, 'missing actual kernel completion horizon')
    qn, qc, before, first, final = map(int, horizon[0])
    require(qn == 1000 and qc == 100 and final >= first > before, 'wrong actual kernel completion horizon')
    summary = obs['guest_summary']
    require([json.loads(line[len('LI_SUMMARY '):]) for line in console.splitlines() if line.startswith('LI_SUMMARY ')] ==
            [summary] == [req[-1]['summary']], 'guest summary differs from recorded transport')
    events = re.findall(r'^LI_EVENT id=(\d+) timestamp=(\d+)$', console, re.M)
    require(len(events) == summary['notifications'] and all(int(event[0]) == 1 for event in events), 'actual event notifications differ')
    require(summary['event_ids'] == (2 if events else 0), 'actual GPIO edge mask differs')
    require(summary['probe_ok'] == 1 and summary['protocol_errors'] == 0 and summary['shared_services'] == 1 and
            summary['parent_irqs'] >= 1, 'actual kernel probe/IRQ/transport failed')
    require(summary['post_read_done'] == 1 and 'LI_POST_READ result=0' in console and
            len(xfers) > summary['fixture_xfers'], 'ordinary GPIO read failed or was not independently observed')
    require('LI_COMPLETE' in console and 'reboot: Power down' in console and 'LI_ERROR' not in console,
            'guest did not finish cleanly')
    times = [row['t_ps'] for row in rows]
    for _request, reply in zip(requests, replies):
        row = rows[bisect.bisect_right(times, reply['t_ps'])-1]
        require(reply['payload']['irq'] == int(not row['irq_n']), 'RPC IRQ differs from actual public wire')
    require(device['final']['pending'] == [0, 0] and summary['irq_level'] == 0, 'interrupt did not clear')
    return dict(schema='preinit-linux-case-audit-v1', status='qualified', id=spec['id'],
        expected_notifications=spec['expected_notifications'], actual_notifications=summary['notifications'],
        expectation_outcome='matched' if summary['notifications'] == spec['expected_notifications'] else 'mismatch',
        prearmed_before_all_kernel_transfers=True, public_loader=loaded,
        armed_ps=obs['armed_ps'], first_transfer_ps=obs['transfers'][0]['begin_ps'],
        readiness_rpc_ps=obs['metadata']['readiness_rpc_ps'], configuration_writes=len(device['writes']),
        actual_i2c_frames=len(decoded), actual_transfers=len(xfers), query_count=len(queries),
        anchor_ps=anchor, rise_ps=rise, fall_ps=fall,
        actual_width_ps=None if rise is None else fall-rise,
        actual_delay_ps=None if rise is None else rise-anchor,
        uart=dict(exact_reference_match=True, **uart), post_read_done=True, final_pending_irq=0,
        console_normalizations=normalizations, observations_only=observations_only,
        omitted_boot_binaries_rechecked=not observations_only)


def execute(output, artifacts, timeout=360, jobs=2):
    output, artifacts = Path(output).resolve(), Path(artifacts).resolve()
    freeze = read(output/'freeze.json')
    require(freeze['execution_authorized'] is True and freeze['cases'] == CASES, 'wrong frozen Linux matrix')
    require(all(sha(ROOT/name) == value for name, value in freeze['source_manifest'].items()), 'executed source differs from freeze')
    require(all(sha(output/'programs'/name) == value for name, value in freeze['programs'].items()), 'program changed after freeze')
    fixture, guest = output/'binaries/kernel_fixture.ko', output/'binaries/guest'
    actual_binaries = binary_manifest(artifacts, fixture, guest)
    require({k:v for k, v in actual_binaries.items() if k != 'artifact_directory'} ==
            {k:v for k, v in freeze['input_binaries'].items() if k != 'artifact_directory'}, 'execution binaries differ from freeze')
    receipts, errors = [], []
    def snapshot():
        unchanged = all(sha(ROOT/name) == value for name, value in freeze['source_manifest'].items())
        save(output/'execution-summary.json', dict(schema='preinit-linux-execution-v1',
            receipts=sorted(receipts, key=lambda item:item['id']), errors=errors,
            expected_cases=4, source_unchanged=unchanged,
            status='executed' if len(receipts) == 4 and not errors and unchanged else 'incomplete'))
    snapshot()
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        pending = {pool.submit(case_run, output, spec, artifacts, fixture, guest, timeout):spec for spec in CASES}
        for future in concurrent.futures.as_completed(pending):
            try:
                receipts.append(future.result())
            except Exception as error:
                errors.append(dict(id=pending[future]['id'], error=repr(error)))
            snapshot()
    require(not errors and len(receipts) == 4, 'incomplete Linux matrix; failures retained')
    require(read(output/'execution-summary.json')['source_unchanged'], 'source changed during Linux execution')
    reports, audit_errors = [], []
    for spec in CASES:
        try:
            reports.append(audit_case(output/spec['id'], spec, freeze))
        except Exception as error:
            audit_errors.append(dict(id=spec['id'], error=repr(error)))
    result = dict(schema='preinit-linux-audit-v1', status='qualified' if not audit_errors else 'qualification_failed',
                  cases=reports, failures=audit_errors, expectations_matched=not audit_errors and
                  all(report['expectation_outcome'] == 'matched' for report in reports))
    save(output/'audit.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('prepare', 'run', 'audit'))
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--artifacts', type=Path)
    parser.add_argument('--fixture', type=Path)
    parser.add_argument('--guest', type=Path)
    parser.add_argument('--guest-build-receipt', type=Path)
    parser.add_argument('--tempo-source', type=Path)
    parser.add_argument('--runtime-image')
    parser.add_argument('--dependency-binding', type=Path)
    parser.add_argument('--timeout', type=int, default=360)
    parser.add_argument('--jobs', type=int, choices=(1, 2), default=2)
    parser.add_argument('--observations-only', action='store_true')
    args = parser.parse_args()
    if args.operation == 'prepare':
        require(all(getattr(args, field) is not None for field in
                    ('artifacts', 'fixture', 'guest', 'tempo_source', 'runtime_image', 'dependency_binding')),
                'prepare requires explicit verified dependencies, binary paths, runtime and Tempo source')
        result = prepare(args.output, args.artifacts, args.fixture, args.guest, args.tempo_source,
                         args.runtime_image, args.dependency_binding, args.guest_build_receipt)
    elif args.operation == 'run':
        require(args.artifacts is not None, 'run requires read-only kernel/module artifacts')
        result = execute(args.output, args.artifacts, args.timeout, args.jobs)
    else:
        freeze = read(args.output/'freeze.json')
        result = dict(cases=[audit_case(args.output/spec['id'], spec, freeze, args.observations_only) for spec in freeze['cases']])
    print(json.dumps(result, indent=2))
    if result.get('status') == 'qualification_failed':
        raise SystemExit(1)
    if result.get('expectations_matched') is False:
        raise SystemExit(2)


if __name__ == '__main__':
    main()
