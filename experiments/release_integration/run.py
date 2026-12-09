# SPDX-License-Identifier: Apache-2.0
"""Fresh-input Linux and board release qualification; run in a disposable clone.

The caller owns local Docker image builds and mounts. Preparation downloads
pinned public sources; every execution phase runs with container networking
disabled. This file never contacts hardware or starts a Docker daemon.
"""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'build/linux-integration-01'
SDK = ROOT / 'build/asic-board-loader-sdk-release'
PREP = ROOT / 'build/linux-release-inputs.json'
HERE = ROOT / 'experiments/release_integration'
PYTHON = sys.executable
PHASES = ('kernel-build', 'drivers-build', 'fixture-build', 'guest-build',
    'physical-guest-build', 'linux-matrix', 'linux-audit', 'linux-controls',
    'peer-model-tests', 'physical-profile', 'physical-audit', 'physical-controls',
    'host-bridge', 'host-kernel', 'sdk-contract', 'loader-run', 'loader-audit',
    'loader-controls', 'continuous-run', 'continuous-audit', 'continuous-controls',
    'board-envelope', 'board-audit', 'board-controls', 'binary-provenance')
REPORT_NAMES = {'linux_matrix', 'linux_controls', 'physical_profile', 'physical_controls',
    'host_bridge', 'host_kernel', 'manual_loader', 'manual_controls',
    'continuous_board', 'continuous_controls', 'board_envelope', 'board_controls',
    'binary_provenance'}


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def tracked():
    names = subprocess.check_output(['git', 'ls-files', '-z'], cwd=ROOT).decode().split('\0')
    return {name: sha(ROOT / name) for name in names if name}


def prepare(source_cache=None):
    require(not BASE.exists() and not SDK.exists() and not PREP.exists(),
            'preparation requires fresh, absent Linux and SDK output paths')
    (ROOT / 'build').mkdir(exist_ok=True)
    before = tracked()
    commands = [
        [PYTHON, '-B', '-m', 'experiments.linux_integration.prepare_sources'],
        [PYTHON, '-B', '-m', 'experiments.asic_board_loader.prepare_sdk', '--output', str(SDK)],
    ]
    if source_cache is not None:
        from experiments.release_integration.source_cache import KERNEL_SHA
        require(sha(source_cache / KERNEL_SHA) == KERNEL_SHA, 'cached kernel archive does not match the source pin')
        for command in commands:
            command += ['--source-cache', str(source_cache)]
    phases = []
    for index, command in enumerate(commands):
        print('prepare:', command[3], flush=True)
        log = ROOT / 'build' / ('linux-release-prepare-' + str(index) + '.log')
        with log.open('x') as stream:
            result = subprocess.run(command, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT)
        phases.append(dict(command=command, returncode=result.returncode,
                           log=str(log.relative_to(ROOT)), log_sha256=sha(log)))
        if result.returncode:
            save(ROOT / 'build/linux-release-inputs-failed.json', dict(status='failed', phases=phases))
            raise RuntimeError('input download failed; retained ' + str(log))
    sdk_license = dict(
        url='https://raw.githubusercontent.com/TinyTapeout/tt-micropython-firmware/d485c7a9986336024e35d790568fca33be1c5665/LICENSE',
        sha256='20c17d8b8c48a600800dfd14f95d5cb9ff47066a9641ddeab48dc54aec96e331',
        license='LGPL-2.1', path=str((SDK / 'LICENSE').relative_to(ROOT)))
    if source_cache is None:
        with urllib.request.urlopen(sdk_license['url'], timeout=60) as response:
            data = response.read()
        require(hashlib.sha256(data).hexdigest() == sdk_license['sha256'], 'SDK license digest mismatch')
        (SDK / 'LICENSE').write_bytes(data)
    else:
        from experiments.release_integration.source_cache import acquire
        sdk_license.update(acquire(sdk_license['url'], SDK / 'LICENSE', sdk_license['sha256'], source_cache))
    save(SDK / 'license-source.json', sdk_license)
    require(tracked() == before, 'tracked source changed during preparation')
    inputs = {str(path.relative_to(ROOT)): sha(path)
              for directory in (BASE, SDK) for path in directory.rglob('*') if path.is_file()}
    receipt = dict(schema='linux-release-inputs-v1', status='prepared', phases=phases,
                   fresh_source_downloads=True, source_sha256=before, input_sha256=inputs, sdk_license=sdk_license)
    if source_cache is not None:
        from experiments.release_integration.source_cache import MODE, KERNEL_SHA
        require(json.loads((BASE / 'kernel-download.json').read_text()).get('acquisition') == 'verified-cache',
                'cached mode did not use the required pinned kernel archive')
        receipt.update(schema='linux-release-inputs-v2', fresh_source_downloads=False,
                       source_acquisition=dict(mode=MODE, kernel_archive_sha256=KERNEL_SHA))
    save(PREP, receipt)
    print('Verified pinned source inputs; acquisition recorded in receipt.', flush=True)


class Run:
    def __init__(self, output, runtime_image, allow_verified_source_cache=False):
        self.allow_verified_source_cache = allow_verified_source_cache
        self.output = output
        self.runtime_image = runtime_image
        self.phases = []
        self.reports = {}
        self.source = tracked()
        self.commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
        self.tree = subprocess.check_output(['git', 'rev-parse', 'HEAD^{tree}'], cwd=ROOT, text=True).strip()
        self.started = time.time()
        output.mkdir(parents=True, exist_ok=False)

    def phase(self, name, arguments):
        print('release phase:', name, flush=True)
        command = [str(value) for value in arguments]
        log = self.output / (name + '.log')
        start = time.time()
        with log.open('x') as stream:
            result = subprocess.run(command, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT)
        record = dict(name=name, command=command, returncode=result.returncode,
                      elapsed_seconds=time.time() - start,
                      log=str(log.relative_to(ROOT)), log_sha256=sha(log))
        self.phases.append(record)
        save(self.output / 'execution-progress.json', dict(status='running', phases=self.phases))
        if result.returncode:
            raise RuntimeError('phase failed: ' + name + '; retained ' + str(log))

    def python(self, name, path, *arguments):
        self.phase(name, [PYTHON, '-B', path, *arguments])

    def module(self, name, module, *arguments):
        self.phase(name, [PYTHON, '-B', '-m', module, *arguments])

    def bind_report(self, name, path, copy_path):
        report = json.loads(path.read_text())
        require(report.get('status') in ('pass', 'passed'), 'child report did not pass: ' + str(path))
        destination = self.output / copy_path
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
        self.reports[name] = dict(path=str(path.relative_to(ROOT)), sha256=sha(path),
                                 copy_path=copy_path, status=report['status'], summary=report)

    def execute(self):
        inputs = json.loads(PREP.read_text())
        from experiments.release_integration.source_cache import policy
        require(inputs['status'] == 'prepared', 'prepared input receipt absent')
        policy(inputs['schema'], inputs['fresh_source_downloads'], inputs.get('source_acquisition'))
        require(inputs['fresh_source_downloads'] or self.allow_verified_source_cache,
                'cached source execution requires explicit --allow-verified-source-cache')
        require(inputs['source_sha256'] == self.source, 'release source differs from preparation')
        require(all(sha(ROOT / name) == digest for name, digest in inputs['input_sha256'].items()),
                'prepared input changed')
        require(ROOT == Path('/work'), 'mount the isolated checkout at /work')
        require(not any(Path('/kernel-work').iterdir()), 'kernel volume must be empty')
        require(not os.environ.get('PYTHONOPTIMIZE'), 'auditor assertions require normal Python execution')
        self.python('kernel-build', 'experiments/linux_integration/build_kernel.py')
        self.python('drivers-build', 'experiments/linux_integration/prepare_guest.py',
                    '--output', BASE / 'driver-modules')
        self.phase('fixture-build', ['make', '-C', '/kernel-work/build', 'ARCH=arm64',
                   'M=/work/experiments/linux_integration', 'modules'])
        binaries = self.output / 'binaries'; binaries.mkdir()
        guest = binaries / 'guest'
        physical_guest = binaries / 'physical-guest'
        self.phase('guest-build', ['gcc', '-static', '-O2', '-Wall', '-Wextra', '-Werror',
                   'experiments/linux_integration/guest.c', '-o', guest])
        self.phase('physical-guest-build', ['gcc', '-static', '-O2', '-Wall', '-Wextra', '-Werror',
                   'experiments/linux_integration/guest.c', 'experiments/linux_physical_profile/outputs.c',
                   '-Wl,--wrap=ioctl', '-o', physical_guest])
        fixture = ROOT / 'experiments/linux_integration/kernel_fixture.ko'
        matrix = BASE / 'matrix-01'
        self.python('linux-matrix', 'experiments/linux_integration/run.py', '--output', matrix,
                    '--jobs', '2', '--fixture', fixture, '--guest', guest)
        self.python('linux-audit', 'experiments/linux_integration/audit.py', matrix,
                    '--output', matrix / 'audit.json')
        self.python('linux-controls', 'experiments/linux_integration/test_audit.py', matrix,
                    '--output', matrix / 'audit-controls.json')
        self.module('peer-model-tests', 'unittest', 'experiments.linux_integration.test_peer', '-v')
        physical = ROOT / 'build/linux-physical-profile-release'
        self.python('physical-profile', 'experiments/linux_physical_profile/run.py', '--output', physical,
                    '--fixture', fixture, '--guest', physical_guest)
        self.python('physical-audit', 'experiments/linux_physical_profile/audit.py', physical,
                    '--output', physical / 'audit.json')
        self.python('physical-controls', 'experiments/linux_physical_profile/test_audit.py', physical,
                    '--output', physical / 'audit-controls.json')
        bridge = ROOT / 'build/linux-host-bridge-release'
        self.python('host-bridge', 'experiments/linux_host_bridge/verify.py', '--out', bridge)
        kernel = ROOT / 'build/linux-host-kernel-test-release'
        self.python('host-kernel', 'experiments/linux_host_kernel_test/run.py', '--output', kernel)
        self.module('sdk-contract', 'experiments.asic_board_loader.test_source_contract', SDK,
                    '--output', SDK / 'source-contract.json')
        manual = ROOT / 'build/asic-board-loader-release'
        continuous = ROOT / 'build/continuous-board-release'
        for label, module, directory in (
                ('loader', 'asic_board_loader', manual), ('continuous', 'continuous_board', continuous)):
            self.module(label + '-run', 'experiments.' + module + '.run', '--output', directory,
                        '--sdk-dir', SDK)
            self.module(label + '-audit', 'experiments.' + module + '.audit', directory)
            self.module(label + '-controls', 'experiments.' + module + '.test_audit', directory)
        envelope = ROOT / 'build/board-envelope-release'
        self.python('board-envelope', 'experiments/board_envelope/run.py', '--output', envelope)
        self.python('board-audit', 'experiments/board_envelope/audit_v2.py', envelope,
                    '--output', envelope / 'audit-v2.json')
        self.python('board-controls', 'experiments/board_envelope/test_audit.py', envelope,
                    '--output', envelope / 'audit-controls.json')
        for name, path, copied in (
            ('linux_matrix', matrix / 'audit.json', 'linux/audit.json'),
            ('linux_controls', matrix / 'audit-controls.json', 'linux/audit-controls.json'),
            ('physical_profile', physical / 'audit.json', 'physical-profile/audit.json'),
            ('physical_controls', physical / 'audit-controls.json', 'physical-profile/audit-controls.json'),
            ('host_bridge', bridge / 'report.json', 'host-bridge/report.json'),
            ('host_kernel', kernel / 'report.json', 'host-module/report.json'),
            ('manual_loader', manual / 'audit.json', 'loader/audit.json'),
            ('manual_controls', manual / 'audit-controls.json', 'loader/audit-controls.json'),
            ('continuous_board', continuous / 'audit.json', 'continuous/audit.json'),
            ('continuous_controls', continuous / 'audit-controls.json', 'continuous/audit-controls.json'),
            ('board_envelope', envelope / 'audit-v2.json', 'board-envelope/audit-v2.json'),
            ('board_controls', envelope / 'audit-controls.json', 'board-envelope/audit-controls.json'),
        ):
            self.bind_report(name, path, copied)
        # Independently bind the binaries that actually booted to the fresh
        # kernel and full-driver builds, including archived initramfs contents.
        self.python('binary-provenance', 'experiments/release_integration/verify_inputs.py',
                    '--matrix', matrix, '--physical', physical, '--host-bridge', bridge,
                    '--host-kernel', kernel, '--output', self.output / 'binary-provenance.json')
        self.bind_report('binary_provenance', self.output / 'binary-provenance.json', 'provenance/report.json')
        require(tracked() == self.source, 'tracked sources changed during execution')
        directories = [BASE, SDK, physical, bridge, kernel, manual, continuous, envelope, self.output]
        artifacts = {str(p.relative_to(ROOT)): sha(p) for directory in directories
                     for p in directory.rglob('*') if p.is_file() and p != self.output / 'report.json'}
        # Top-level report is excluded to avoid a circular digest, child report
        # identities are explicitly included even when also named report.json.
        for item in self.reports.values():
            artifacts[item['path']] = item['sha256']
        report = dict(schema='linux-release-reproduction-v1', status='passed',
                    source_commit=self.commit, source_tree=self.tree,
                    runtime_image=self.runtime_image, runtime_identity_supplied_by_caller=True,
                    runtime_build_scope='The outer release runner records fresh/cache image build provenance.',
                    fresh_kernel_volume=True, fresh_source_downloads=True, phases=self.phases,
                    elapsed_seconds=time.time() - self.started,
                    source_sha256=self.source, sources_unchanged=True,
                    prepared_inputs_sha256=sha(PREP), artifact_sha256=artifacts,
                    child_reports={r['copy_path']: r['sha256'] for r in self.reports.values()},
                    reports=self.reports,
                    limits=['Separate digital fixtures; no complete Pi/USB/ASIC or analog simulation.',
                            'Kernel 5.13 QEMU execution is not deployment qualification for an arbitrary Pi kernel.',
                            'Historical Linux defects remain in disposable QEMU guests only.',
                            'Final shuttle identity, pad specifications and assembled-board measurements remain pending.',
                            'Fresh builds do not establish manufactured-silicon behavior or selection odds.'])
        if not inputs['fresh_source_downloads']:
            report.update(schema='linux-release-reproduction-v2', fresh_source_downloads=False,
                          source_acquisition=inputs['source_acquisition'])
            report['limits'].append('Pinned source bytes include verified cache inputs; kernel, modules and guests were rebuilt.')
        return report


def validate_shape(report):
    """Acceptance contract, independent of child report's self-reported pass."""
    from experiments.release_integration.source_cache import policy
    policy(report['schema'], report['fresh_source_downloads'], report.get('source_acquisition'))
    require(report['schema'] in ('linux-release-reproduction-v1', 'linux-release-reproduction-v2') and report['status'] == 'passed',
            'release has no passing completion report')
    require(report['sources_unchanged'] and report['fresh_kernel_volume'],
            'release freshness or source preservation missing')
    phases = report['phases']
    require(tuple(p['name'] for p in phases) == PHASES and all(p['returncode'] == 0 for p in phases),
            'required execution phase absent, duplicated, reordered or failed')
    require(set(report['reports']) == REPORT_NAMES, 'required child reports missing or unexpected')
    children = {name: item['summary'] for name, item in report['reports'].items()}
    require(all(d['status'] in ('pass', 'passed') for d in children.values()), 'failed child report')
    matrix = children['linux_matrix']['cases']
    require(len(matrix) == 9 and {(r['variant'], r['condition']) for r in matrix} ==
            {(v, c) for v in ('old', 'race_fix', 'complete_fix') for c in ('none', 'before', 'late')},
            'full nine-case Linux matrix is required')
    physical = children['physical_profile']['cases']
    require(len(physical) == 3 and {r['variant'] for r in physical} == {'old', 'race_fix', 'complete_fix'} and
            all((r['iodir'], r['olat'], r['iocon']) == (0x7f7f, 0, 8) for r in physical),
            'all three current MCP pin-profile cases are required')
    require(all(children['host_kernel']['checks'].values()) and len(children['host_kernel']['checks']) >= 20,
            'kernel module scenario/cleanup checks missing or failed')
    require(children['host_bridge']['physical_execution'] is False and
            children['host_bridge']['device_tree']['host'] == 'Raspberry Pi 4 Model B', 'Pi DT qualification differs')
    manual = children['manual_loader']
    require(manual['loaded_images'] == [64, 3, 3, 1] and manual['actual_acknowledged_commands'] == 161,
            'manual loader image/command evidence incomplete')
    continuous = children['continuous_board']
    require(continuous['loaded_images'] == 4 and continuous['public_pin_event_count'] == 2 and
            continuous['delayed_host_clock_edges'] >= 1200000 and
            continuous['continuous_intervals_checked'] > 1000, 'continuous clock checks incomplete')
    envelope = children['board_envelope']
    require(envelope['cases_executed'] == len(envelope['cases']) == 252 and
            envelope['positive_cases_accepted'] == 210 and envelope['expected_rejection_cases'] == 42 and
            envelope['rtl_routed_traces_identical'], 'board envelope coverage/acceptance incomplete')
    require(len(children['binary_provenance']['cases']) == 12 and
            children['binary_provenance']['physical_execution'] is False,
            'fresh actual-boot binary provenance missing')
    for name, count in [('linux_controls', 6), ('physical_controls', 5), ('manual_controls', 4),
                        ('continuous_controls', 5), ('board_controls', 8)]:
        controls = children[name]['controls']
        require(len(controls) == count and all(c['rejected'] for c in controls),
                'negative-control coverage differs: ' + name)


def validate_release(directory, *, build_root=None, source_root=ROOT):
    """Read-only validation; paths can relocate without trusting cached inputs.

    Call before a distribution export removes large rebuilt third-party binaries.
    Exported source/observation packets have a separate omissions manifest.
    """
    directory = Path(directory).resolve()
    require(not (directory / 'failure.json').exists(), 'release retains a failed completion')
    source_root = Path(source_root).resolve()
    build_root = Path(build_root).resolve() if build_root is not None else source_root / 'build'
    report = json.loads((directory / 'report.json').read_text())
    validate_shape(report)
    def safe(name, root):
        relative = Path(name)
        require(not relative.is_absolute() and '..' not in relative.parts, 'unsafe recorded relative path')
        path = root / relative
        require(path.is_file(), 'missing bound file: ' + str(path))
        return path
    def artifact(name):
        relative = Path(name)
        require(relative.parts and relative.parts[0] == 'build', 'artifact is outside build')
        return safe(str(Path(*relative.parts[1:])), build_root)
    names = subprocess.check_output(['git', 'ls-files', '-z'], cwd=source_root).decode().split('\0')
    require(set(report['source_sha256']) == {n for n in names if n}, 'tracked source inventory differs')
    require(subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=source_root, text=True).strip() == report['source_commit'] and
            subprocess.check_output(['git', 'rev-parse', 'HEAD^{tree}'], cwd=source_root, text=True).strip() == report['source_tree'],
            'source revision or tree differs')
    for name, digest in report['source_sha256'].items():
        require(sha(safe(name, source_root)) == digest, 'source digest differs: ' + name)
    for name, digest in report['artifact_sha256'].items():
        require(sha(artifact(name)) == digest, 'raw artifact digest differs: ' + name)
    for phase in report['phases']:
        require(report['artifact_sha256'].get(phase['log']) == phase['log_sha256'] and
                sha(artifact(phase['log'])) == phase['log_sha256'], 'phase log binding differs')
    require(len(report['child_reports']) == len(REPORT_NAMES), 'copied child report inventory differs')
    for name, item in report['reports'].items():
        require(report['artifact_sha256'].get(item['path']) == item['sha256'], 'original child report unbound')
        original = artifact(item['path'])
        copied = safe(item['copy_path'], directory)
        require(report['child_reports'].get(item['copy_path']) == item['sha256'] and
                sha(original) == sha(copied) == item['sha256'] and
                json.loads(original.read_text()) == item['summary'], 'child snapshot or summary differs: ' + name)
    require(sha(build_root / 'linux-release-inputs.json') == report['prepared_inputs_sha256'],
            'prepared input receipt changed')
    inputs = json.loads((build_root / 'linux-release-inputs.json').read_text())
    from experiments.release_integration.source_cache import policy
    policy(inputs['schema'], inputs['fresh_source_downloads'], inputs.get('source_acquisition'))
    require(inputs['source_sha256'] == report['source_sha256'], 'prepared source identity differs')
    require(inputs['fresh_source_downloads'] is report['fresh_source_downloads'] and
            inputs.get('source_acquisition') == report.get('source_acquisition'), 'prepared acquisition differs from execution')
    controls_path = directory / 'validation-controls.json'
    controls = json.loads(controls_path.read_text())
    require(sha(controls_path) == report['validation_controls_sha256'] and controls['status'] == 'passed' and
            {c['name'] for c in controls['controls']} ==
            {'failed_phase', 'passed_but_missing_linux_case', 'missing_negative_control', 'altered_raw_file'} and
            all(c['rejected'] for c in controls['controls']), 'release validation negative controls incomplete')
    return report


def validation_controls(report):
    """Corrupt copies only; never change the accepted observations."""
    validate_shape(report)
    controls = []
    for name, mutation in (
        ('failed_phase', lambda r: r['phases'][0].update(returncode=1)),
        ('passed_but_missing_linux_case', lambda r: r['reports']['linux_matrix']['summary']['cases'].pop()),
        ('missing_negative_control', lambda r: r['reports']['linux_controls']['summary']['controls'].pop()),
    ):
        changed = copy.deepcopy(report)
        mutation(changed)
        try:
            validate_shape(changed)
        except RuntimeError as error:
            controls.append(dict(name=name, rejected=True, reason=str(error)))
        else:
            raise RuntimeError('release validation accepted ' + name)
    original = (ROOT / report['reports']['linux_matrix']['path']).parent / 'old-none/wire/observations.json'
    with tempfile.TemporaryDirectory(prefix='release-integrity-control-') as tmp:
        altered = Path(tmp) / 'observation.json'
        shutil.copy2(original, altered)
        original_hash = sha(original)
        require(sha(altered) == original_hash, 'control copy differs before mutation')
        with altered.open('ab') as stream:
            stream.write(b'\n')
        try:
            require(sha(altered) == original_hash, 'raw artifact digest differs')
        except RuntimeError as error:
            controls.append(dict(name='altered_raw_file', rejected=True, reason=str(error)))
        else:
            raise RuntimeError('release validation accepted an altered raw artifact')
    return dict(status='passed', copied_evidence_only=True, controls=controls)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--prepare', action='store_true')
    mode.add_argument('--run', action='store_true')
    p.add_argument('--output', type=Path, default=ROOT / 'build/linux-release-01')
    p.add_argument('--runtime-image')
    p.add_argument('--source-cache', type=Path, help='Preparation only: content-addressed pinned source cache')
    p.add_argument('--allow-verified-source-cache', action='store_true')
    args = p.parse_args()
    if args.prepare:
        require(not args.allow_verified_source_cache, 'execution flag is invalid during preparation')
        prepare(args.source_cache)
        return
    require(args.runtime_image and re.fullmatch(r'sha256:[0-9a-f]{64}', args.runtime_image),
            'an immutable runtime image ID is required')
    output = args.output.resolve()
    require(output.is_relative_to(ROOT / 'build'), 'output must be inside this checkout build directory')
    require(args.source_cache is None, '--source-cache is only valid during preparation')
    runner = Run(output, args.runtime_image, args.allow_verified_source_cache)
    try:
        report = runner.execute()
        controls = output / 'validation-controls.json'
        save(controls, validation_controls(report))
        report['validation_controls_sha256'] = sha(controls)
        report['artifact_sha256'][str(controls.relative_to(ROOT))] = sha(controls)
        save(output / 'report.json', report)
        validate_release(output)
    except Exception as error:
        save(output / 'failure.json', dict(status='failed', error=repr(error), phases=runner.phases,
             source_sha256=runner.source, sources_unchanged=tracked() == runner.source))
        raise
    print(json.dumps(dict(status=report['status'], phases=len(report['phases']),
                         child_reports=len(report['child_reports']))), flush=True)


if __name__ == '__main__':
    main()
