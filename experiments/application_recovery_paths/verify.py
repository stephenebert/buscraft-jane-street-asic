#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Audit all executed recovery cases, including the real stale-payload control."""
import argparse
import gzip
import hashlib
import json
import re
from pathlib import Path
import xml.etree.ElementTree as ET

from experiments.application_recovery_paths.audit import audit, controls


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


PLAN_SHA256 = 'bffff10f5c2f3ff3890c63f09891ce7619939bc4f13b2a4906dc8e9e14884730'
CASE_IDS = ['healthy', 'lost-address', 'lost-first-data', 'lost-final-data', 'stale-payload-control']
RTL_SHA256 = {
    'src/flex_top.v': '6906ac6fb0fbe0c8b65195696c17b34e1466e9298a302970d2ad0766a8258c46',
    'src/flex_core.v': '8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4',
    'src/flex_loader.v': '0b34b801d3210a68643392accc79639e2faf9344462176c67f2308faefbd8325',
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def boot_files(data):
    """Read the boot archive without extracting or executing any contents."""
    files, offset = {}, 0
    while offset + 110 <= len(data):
        header = data[offset:offset+110]
        require(header[:6] == b'070701', 'unsupported initramfs format')
        fields = [int(header[6+i*8:14+i*8], 16) for i in range(13)]
        size, namesize = fields[6], fields[11]
        offset += 110
        require(namesize > 0 and data[offset+namesize-1:offset+namesize] == b'\0', 'invalid boot member name')
        name = data[offset:offset+namesize-1].decode().removeprefix('./')
        offset = (offset+namesize+3) & ~3
        if name == 'TRAILER!!!':
            return files
        content = data[offset:offset+size]
        require(len(content) == size and name not in files, 'truncated/duplicate boot member')
        files[name] = content
        offset = (offset+size+3) & ~3
    raise ValueError('initramfs has no trailer')


def verify(directory, kernel_image=None, observations_only=False):
    directory = Path(directory)
    freeze = json.loads((directory / 'freeze.json').read_text())
    execution = json.loads((directory / 'execution.json').read_text())
    plan_path = Path(__file__).with_name('plan.json')
    require(sha(plan_path) == PLAN_SHA256, 'Verifier plan differs')
    plan = json.loads(plan_path.read_text())
    require(freeze['plan'] == plan, 'Frozen plan differs')
    expected = plan['cases']
    require([case['id'] for case in expected] == CASE_IDS and
            sum(bool(case.get('guest_replays_old_payload')) for case in expected) == 1,
            'Expected four positive cases and one stale-payload control')
    for name, digest in RTL_SHA256.items():
        require(freeze['source_manifest'].get(name) == digest, 'Frozen RTL differs')
    require(freeze['source_manifest'].get('experiments/application_recovery_paths/plan.json') == PLAN_SHA256,
            'Frozen source plan differs')
    for name in ('audit.py', 'guest.c', 'bench.py'):
        require(freeze['source_manifest'].get('experiments/application_recovery_paths/' + name) ==
                sha(Path(__file__).with_name(name)), 'Measured source version differs: ' + name)
    fixture = directory / 'binaries/kernel_fixture.ko'
    fixture_receipt = json.loads((directory / 'dependency/fixture-build.json').read_text())
    require(fixture_receipt['exit_code'] == 0 and
            freeze['fixture_sha256'] == fixture_receipt['fixture_sha256'],
            'Fixture binary identity differs')
    require(fixture_receipt['kernel_image_sha256'] == freeze['kernel_sha256'] and
            sha(directory / 'dependency/kernel.config') == freeze['kernel_config_sha256'] ==
            fixture_receipt['kernel_config_sha256'], 'Kernel identity/config differs')
    require(all(freeze['source_manifest'].get(name) == digest for name, digest in
                fixture_receipt['sources'].items()), 'Fixture source identity differs')
    require(re.fullmatch(r'[0-9a-f]{64}', freeze['fixture_sha256']) and
            re.fullmatch(r'[0-9a-f]{64}', freeze['kernel_sha256']), 'Invalid recorded binary identity')
    if not observations_only:
        require(sha(fixture) == freeze['fixture_sha256'], 'Fixture binary bytes differ')
        require(kernel_image is not None, 'Kernel bytes required for full local verification')
        require(sha(kernel_image) == freeze['kernel_sha256'], 'Kernel bytes differ')
    guest_hashes = {}
    for binary, receipt_name, control in (('guest', 'guest-build.json', False),
                                        ('guest-stale', 'guest-control-build.json', True)):
        built = json.loads((directory / receipt_name).read_text())
        require(built['exit_code'] == 0 and re.fullmatch(r'[0-9a-f]{64}', built['guest_sha256']),
                'Guest build/identity failed: ' + binary)
        expected_command = ['gcc', '-static', '-O2', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                            '/work/experiments/application_recovery_paths/guest.c']
        if control:
            expected_command.append('-DREPLAY_OLD_PAYLOAD')
        expected_command += ['-o', '/out/binaries/' + binary]
        require(built['command'] == expected_command, 'Guest build source/control differs')
        if not observations_only:
            require(sha(directory / 'binaries' / binary) == built['guest_sha256'],
                    'Guest binary bytes differ: ' + binary)
        guest_hashes[binary] = built['guest_sha256']
    require(guest_hashes['guest'] != guest_hashes['guest-stale'],
            'Negative-control guest must be a distinct executable')
    if not execution['sources_unchanged'] or [c['case'] for c in execution['cases']] != [c['id'] for c in expected]:
        raise ValueError('incomplete execution or changed source')
    for name, digest in freeze['source_manifest'].items():
        if sha(directory / 'source' / name) != digest:
            raise ValueError('frozen source changed: ' + name)
    reports = []
    for spec, receipt in zip(expected, execution['cases']):
        case = directory / spec['id']
        require(receipt == json.loads((case / 'execution.json').read_text()), 'Case execution receipt differs')
        tests = list(ET.parse(case / 'results.xml').iter('testcase'))
        require(len(tests) == 2 and {test.get('name') for test in tests} ==
                {'linux_kernel_bridge', 'isolated_uart_reference'} and
                not any(test.find(tag) is not None for test in tests for tag in ('failure', 'error', 'skipped')),
                'Simulator test coverage failed')
        require(re.fullmatch(r'[0-9a-f]{64}', receipt['initramfs_sha256']), 'Invalid boot archive identity')
        command = json.loads((case / 'commands.json').read_text())['qemu']
        for flag, value in (('-kernel', '/artifacts/kernel-artifacts/Image'),
                            ('-initrd', '/out/' + spec['id'] + '/initramfs.cpio.gz')):
            require(command.count(flag) == 1 and command[command.index(flag)+1] == value,
                    'Declared QEMU boot input differs')
        require(command[0] == 'qemu-system-aarch64', 'Unexpected Linux runner')
        if not observations_only:
            require(sha(case / 'initramfs.cpio.gz') == receipt['initramfs_sha256'], 'Boot archive bytes differ')
            boot = boot_files(gzip.decompress((case / 'initramfs.cpio.gz').read_bytes()))
            binary = 'guest-stale' if spec.get('guest_replays_old_payload') else 'guest'
            require(boot['guest'] == (directory / 'binaries' / binary).read_bytes(), 'Booted guest differs')
            require(boot['kernel_fixture.ko'] == fixture.read_bytes(), 'Booted fixture differs')
            require(b'/guest\n' in boot['init'] and b'insmod /kernel_fixture.ko' in boot['init'], 'Boot init differs')
        if not receipt['simulator_passed'] or receipt['simulator_exit'] or receipt['qemu_exit'] or receipt['infrastructure_error']:
            raise ValueError('failed execution: ' + spec['id'])
        observations = case / 'wire/observations.json'
        reference = case / 'wire/isolated.json'
        console = case / 'console.log'
        report = audit(observations, reference, console, spec)
        (case / 'audit.json').write_text(json.dumps(report, indent=2) + '\n')
        if spec.get('guest_replays_old_payload'):
            accepted = (report['status'] == 'failed' and report['failures'] == ['retry payload is not fresh']
                        and report.get('retry_fresh') is False and report.get('guest_results') == [
                            {'phase': 'initial', 'return': 1, 'errno': 0},
                            {'phase': 'retry', 'return': 1, 'errno': 0}])
            control = {'kind': 'actual guest boot', 'expected_rejection': accepted,
                       'failure': report['failures']}
        else:
            control = controls(observations, reference, console, spec) if report['status'] == 'passed' else None
            accepted = report['status'] == 'passed' and control['passed'] and control['rejected_count'] == 11
        (case / 'controls.json').write_text(json.dumps(control, indent=2) + '\n')
        reports.append({'id': spec['id'], 'accepted': accepted, 'audit_status': report['status'],
            'audit_failures': report['failures'], 'guest_results': report.get('guest_results'),
            'frames': report.get('frames'), 'uart': report.get('uart'),
            'release_latency_ps': report.get('release_latency_ps'),
            'same_descriptor': report.get('same_descriptor'),
            'fixture_controls': report.get('fixture_controls'), 'controls': control,
            'files': {str(p.relative_to(directory)): sha(p) for p in
                      (observations, reference, console, case / 'audit.json', case / 'controls.json', case / 'execution.json')}})
    return {'schema': 'application-recovery-paths-result-v1',
            'status': 'passed' if all(case['accepted'] for case in reports) else 'failed',
            'freeze_sha256': sha(directory / 'freeze.json'),
            'kernel_bytes_checked': not observations_only,
            'guest_and_module_bytes_checked': not observations_only,
            'boot_archives_checked': 0 if observations_only else len(expected),
            'verification_scope': 'Archived observations only; omitted executables/kernel/boot bytes not checked' if observations_only else 'Full local input byte checks plus independent observation audit',
            'execution_sha256': sha(directory / 'execution.json'),
            'source_parent_commit': freeze['source_parent_commit'],
            'source_manifest': freeze['source_manifest'],
            'runtime_image': freeze['image'], 'kernel_sha256': freeze['kernel_sha256'],
            'fixture_sha256': freeze['fixture_sha256'],
            'guest_sha256': guest_hashes['guest'],
            'negative_control_guest_sha256': guest_hashes['guest-stale'],
            'positive_boots': sum(not s.get('guest_replays_old_payload', False) for s in expected),
            'negative_control_boots': sum(s.get('guest_replays_old_payload', False) for s in expected),
            'cases': reports, 'limits': freeze['plan']['limits']}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('directory', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--kernel-image', type=Path)
    parser.add_argument('--observations-only', action='store_true', help='Archive replay only; omitted kernel, guest, module and boot bytes are not checked')
    args = parser.parse_args()
    report = verify(args.directory, args.kernel_image, args.observations_only)
    args.output.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'status': report['status'], 'cases': [(c['id'], c['accepted']) for c in report['cases']]}))
    raise SystemExit(0 if report['status'] == 'passed' else 1)


if __name__ == '__main__':
    main()
