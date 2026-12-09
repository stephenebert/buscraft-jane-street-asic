#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Retain and verify fresh recovery setup receipts, without exporting binaries.

This checks the portable receipt graph. The separate Linux evidence packet
reruns its wire observer; neither restoration command rebuilds or boots Linux.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.short_pulse_clean_setup_evidence import (
    BUILD_SOURCES, DEPENDENCY_COMMIT, OUTER_PHASES, PHASES,
    encoded, identity, key_values, read, require, safe, sha,
)

SCHEMA = 'stalled-host-clean-setup-evidence-v1'
ARCHIVE_SCHEMA = 'stalled-host-clean-setup-archive-v1'
MAX_TOTAL = 128 * 1024 * 1024
RECOVERY_PHASES = ('docker-context', 'docker-endpoint', 'docker-image', 'docker-volume',
                   'dependency-check-before', 'fixture-build', 'prepare', 'linux-and-uart',
                   'observation-audit-and-controls', 'dependency-check-after')
CONTROL_NAMES = {'truncated_uart_reference', 'invented_adapter_status', 'different_guest_request',
                 'invalid_pin_resolution', 'moved_rearm_schedule', 'invented_userspace_errno',
                 'invented_fixture_guard_success', 'approval_channel_receipt_corrupted',
                 'approval_client_crash_hidden', 'reset_hidden_during_recovery', 'corrupted_uart_edge'}
LIMITS = [
    'Retained local receipts and hashes are not external attestation.',
    'Restoration does not rebuild runtimes, compile a kernel, simulate RTL or boot Linux.',
    'Images, kernel source archives, modules, guests and initramfs binaries are omitted and their bytes are not rechecked.',
    'The simulator suite is a freshly downloaded pinned prebuilt archive, not a simulator source compilation.',
    'Historical dependency observations are not reaudited; recovery wire observations are checked by the separate Linux packet verifier.',
]


def check_runtime_invocation(argv, endpoint, image, dependency_check=False):
    """Bind the Docker image operand separately from the checker's image option."""
    require(argv[:4] == ['docker', '--host', endpoint, 'run'] and
            argv.count('--entrypoint') == 1, 'recovery runtime invocation differs')
    entrypoint = argv.index('--entrypoint')
    require(argv[entrypoint + 1:entrypoint + 4] == ['python3', image, '-B'],
            'recovery Docker image operand differs')
    if dependency_check:
        require(argv.count('--runtime-image') == 1 and
                argv[argv.index('--runtime-image') + 1] == image,
                'dependency checker runtime option differs')


def exporter_identity(root):
    name = 'tools/stalled_host_clean_setup_evidence.py'
    frozen = read(root / 'setup/checkout-receipts.json')['recovery']['tracked_sha256'][name]
    current = sha(root / name)
    return dict(path=name, sha256=current, execution_checkout_sha256=frozen,
                finalized_after_execution=current != frozen,
                scope='Setup receipt verifier source; executed sources and Linux observation packet retain their original identities.')


def check_dependencies(root, checkouts):
    dep = root / 'dependency'
    completion = read(dep / 'completion.json')
    declaration = read(dep / 'declaration.json')
    runtime = read(dep / 'runtime-binding.json')
    lifecycle = read(dep / 'lifecycle.json')
    require(completion['schema'] == 'consolidated-reviewer-completion-v1' and
            completion['status'] == 'passed' and completion['source_commit'] == DEPENDENCY_COMMIT and
            completion['source_tree'] == checkouts['dependency']['tree'], 'dependency completion differs')
    require(all(completion[name] is False for name in ('physical_execution', 'published', 'submitted')),
            'unexpected physical or external action')
    require(declaration['source_commit'] == completion['source_commit'] and
            declaration['source_tree'] == completion['source_tree'] and
            declaration['fresh_runtime'] is True and declaration['no_preexisting_build_inputs'] is True and
            declaration['local_docker_endpoint'].startswith('unix://'), 'fresh local declaration differs')
    require(runtime['linux_image'] == completion['linux_image'] and
            runtime['base_image'] == completion['base_image'] and
            runtime['base_fresh_runtime'] is True and runtime['linux_build_cache_disabled'] is True and
            re.fullmatch(r'sha256:[0-9a-f]{64}', runtime['linux_image']), 'fresh runtime binding differs')
    for name, key in (('base-image', 'base_image'), ('linux-image', 'linux_image')):
        inspected = read(dep / 'identity' / (name + '.json'))['identity']
        require(inspected['Id'] == runtime[key] and inspected['architecture'] == 'arm64' and
                inspected['os'] == 'linux', 'runtime image inspection differs')
    outer = read(dep / 'commands.json')
    require(tuple(c['name'] for c in outer) == OUTER_PHASES and
            all(c['returncode'] == 0 for c in outer), 'dependency phases failed or incomplete')
    commands = {c['name']: c['command'] for c in outer}
    require('--fresh-runtime' in commands['reviewer'] and
            '--no-cache' in commands['linux-runtime-build'] and
            'REVIEWER_IMAGE=' in ' '.join(commands['linux-runtime-build']), 'fresh runtime commands absent')
    status = key_values(dep / 'reviewer/host-status.txt')
    host = key_values(dep / 'reviewer/host-runtime.txt')
    require(status == dict(status='complete', exit_code='0', source_revision=DEPENDENCY_COMMIT) and
            host['fresh_runtime'] == '1' and host['endpoint'].startswith('unix://') and
            host['platform'] == 'linux/arm64', 'fresh reviewer launch differs')
    require((dep / 'reviewer/container-image-id.txt').read_text().strip() == runtime['base_image'],
            'reviewer image differs')
    reviewer_path = dep / 'reviewer/result/report.json'
    reviewer = read(reviewer_path)
    require(sha(reviewer_path) == completion['reviewer_report_sha256'] and reviewer['status'] == 'complete' and
            reviewer['revision'] == DEPENDENCY_COMMIT and reviewer['sources_unchanged'] is True and
            reviewer['commands'] and all(c['exit_code'] == 0 for c in reviewer['commands'].values()),
            'reviewer qualification differs')
    report_path = dep / 'linux-build/linux-release-01/report.json'
    report = read(report_path)
    require(sha(report_path) == completion['linux_report_sha256'] and
            report['schema'] == 'linux-release-reproduction-v1' and report['status'] == 'passed' and
            report['source_commit'] == DEPENDENCY_COMMIT and report['source_tree'] == completion['source_tree'] and
            report['runtime_image'] == runtime['linux_image'] and
            all(report[k] is True for k in ('sources_unchanged', 'fresh_kernel_volume', 'fresh_source_downloads')),
            'fresh Linux qualification differs')
    require(tuple(c['name'] for c in report['phases']) == PHASES and
            all(c['returncode'] == 0 for c in report['phases']), 'Linux phases failed or incomplete')
    for phase in report['phases']:
        safe(phase['log'])
        require(phase['log'].startswith('build/') and
                sha(dep / 'linux-build' / phase['log'][6:]) == phase['log_sha256'], 'Linux phase log differs')
    for name in BUILD_SOURCES:
        require(sha(dep / 'source' / name) == report['source_sha256'][name], 'dependency build source differs: ' + name)
    require('--no-cache --pull' in (dep / 'source/demo/reviewer/run.sh').read_text() and
            "require(not any(Path('/kernel-work').iterdir())" in
            (dep / 'source/experiments/release_integration/run.py').read_text(), 'fresh build guards absent')
    require(sha(dep / 'source/demo/reviewer/runtime-manifest.json') == runtime['base_manifest_sha256'] and
            sha(dep / 'source/experiments/release_integration/Dockerfile') == runtime['extension_dockerfile_sha256'],
            'runtime recipe identity differs')
    inputs_path = dep / 'linux-build/linux-release-inputs.json'
    inputs = read(inputs_path)
    require(sha(inputs_path) == report['prepared_inputs_sha256'] and inputs['status'] == 'prepared' and
            inputs['fresh_source_downloads'] is True and inputs['source_sha256'] == report['source_sha256'] and
            len(inputs['phases']) == 2 and all(p['returncode'] == 0 for p in inputs['phases']),
            'fresh source preparation differs')
    for phase in inputs['phases']:
        safe(phase['log'])
        require(phase['log'].startswith('build/') and
                sha(dep / 'linux-build' / phase['log'][6:]) == phase['log_sha256'], 'source preparation log differs')
    provenance_path = dep / 'linux-build/linux-release-01/provenance/report.json'
    provenance = read(provenance_path)
    accepted = report['reports']['binary_provenance']
    require(provenance == accepted['summary'] and provenance['status'] == accepted['status'] == 'passed' and
            sha(provenance_path) == accepted['sha256'] == report['child_reports']['provenance/report.json'],
            'source-to-binary provenance differs')
    kernel = dep / 'linux-build/linux-integration-01'
    require(read(kernel / 'kernel-download.json')['sha256'] == provenance['kernel_source_sha256'] and
            read(kernel / 'kernel-build-receipt.json')['artifacts'] == provenance['kernel_artifacts'],
            'kernel download/build receipt differs')
    for name in ('extract', 'configure', 'kernel-build'):
        require(read(kernel / (name + '.json'))['returncode'] == 0, 'kernel build command failed')
    for name, digest in report['artifact_sha256'].items():
        safe(name)
        if name.startswith('build/'):
            retained = dep / 'linux-build' / name[6:]
            if retained.is_file():
                require(sha(retained) == digest, 'retained dependency artifact differs: ' + name)
    volume = read(dep / 'identity/kernel-volume.json')['identity']
    require(lifecycle['failure'] is None and lifecycle['kernel_volume_retained'] is True and
            lifecycle['kernel_volume'] == volume['Name'] == (dep / 'kernel-volume-create.log').read_text().strip() and
            volume['Driver'] == volume['Scope'] == 'local' and volume['CreatedAt'] and
            commands['kernel-volume-create'][-3:] == ['volume', 'create', volume['Name']] and
            len(lifecycle['containers']) == 2 and all(c['returncode'] == 0 for c in lifecycle['containers']),
            'new kernel volume or lifecycle differs')
    for stage in ('prepare', 'linux', 'reviewer'):
        before = read(dep / 'identity' / (stage + '-container.json'))['identity']
        after = read(dep / 'identity' / (stage + '-final.json'))['identity']
        image = runtime['base_image' if stage == 'reviewer' else 'linux_image']
        require(before['Id'] == after['Id'] and before['Image'] == after['Image'] == image and
                after['state']['ExitCode'] == 0 and after['state']['OOMKilled'] is False and
                before['host']['NetworkMode'] == ('bridge' if stage == 'prepare' else 'none') and
                before['host']['ReadonlyRootfs'] is True, 'dependency container differs: ' + stage)
        mounts = {m['Destination']: m for m in before['mounts']}
        require(mounts['/work']['RW'] is (stage != 'reviewer'), 'dependency source mount differs')
        if stage == 'linux':
            require(mounts['/kernel-work']['Name'] == volume['Name'], 'dependency kernel mount differs')
    return completion, runtime, volume, provenance


def coherent(root):
    setup, run, dep = root / 'setup', root / 'recovery', root / 'dependency'
    checkouts = read(setup / 'checkout-receipts.json')
    require(checkouts['schema'] == 'stalled-host-clean-checkouts-v1', 'unknown clean checkout schema')
    for role in ('dependency', 'recovery'):
        checkout = checkouts[role]
        require(re.fullmatch('[0-9a-f]{40}', checkout['commit']) and
                re.fullmatch('[0-9a-f]{40}', checkout['tree']), 'invalid checkout identity')
        require(checkout['before_status'] == checkout['after_status'] == '' and
                checkout['full_history'] is True and checkout['remotes'] == [], 'checkout was not clean/local/full')
    require(checkouts['dependency']['commit'] == DEPENDENCY_COMMIT and
            checkouts['recovery']['commit'] != DEPENDENCY_COMMIT, 'incorrect checkout roles')
    require(checkouts['dependency_launch']['exit_code'] == checkouts['recovery_launch']['exit_code'] == 0 and
            '--fresh-runtime' in checkouts['dependency_launch']['command'], 'actual launch failed or was not fresh')
    completion, runtime, volume, provenance = check_dependencies(root, checkouts)
    receipt = read(run / 'receipt.json')
    require(receipt['schema'] == 'stalled-host-linux-reproduction-v1' and receipt['status'] == 'passed' and
            receipt['failure'] is None and receipt['source_commit'] == checkouts['recovery']['commit'] and
            receipt['source_tree'] == checkouts['recovery']['tree'] and
            receipt['runtime_image'] == runtime['linux_image'] and receipt['kernel_volume'] == volume['Name'] and
            receipt['local_docker_endpoint'].startswith('unix://'), 'recovery wrapper identity/verdict differs')
    before, after = read(run / 'source-before.json'), read(run / 'source-after.json')
    require(before == after and before['clean'] is True and before['commit'] == receipt['source_commit'] and
            before['tree'] == receipt['source_tree'] and
            before['tracked_files'] == checkouts['recovery']['tracked_sha256'], 'recovery source changed')
    required_records = {'source-before.json', 'source-after.json', 'commands.json', 'audit.json',
                        'dependency-binding-before.json', 'dependency-binding-after.json',
                        'fixture/fixture-build.json', 'run/freeze.json', 'run/execution.json',
                        'run/guest-build.json', 'run/dependency/fixture-build.json', 'run/dependency/kernel.config'}
    require(required_records.issubset(receipt['records']), 'wrapper omitted required receipt bindings')
    for name, digest in receipt['records'].items():
        safe(name)
        require(sha(run / name) == digest, 'wrapper-bound record differs: ' + name)
    require(sha(run / 'commands.json') == receipt['commands_sha256'], 'wrapper commands differ')
    commands = read(run / 'commands.json')
    require(tuple(c['name'] for c in commands) == RECOVERY_PHASES and
            all(c['exit_code'] == 0 for c in commands), 'recovery phases failed, absent or reordered')
    for command in commands:
        safe(command['log'])
        require((run / command['log']).is_file(), 'recovery command log missing')
        if command['name'] in ('dependency-check-before', 'fixture-build', 'linux-and-uart', 'dependency-check-after'):
            argv = command['command']
            check_runtime_invocation(argv, receipt['local_docker_endpoint'], runtime['linux_image'],
                                     dependency_check=command['name'].startswith('dependency-check-'))
            for option, value in (('--network', 'none'), ('--platform', 'linux/arm64'), ('--entrypoint', 'python3')):
                require(argv.count(option) == 1 and argv[argv.index(option) + 1] == value,
                        'recovery Docker option differs: ' + option)
            mounts = {}
            for i, arg in enumerate(argv):
                if arg == '--mount':
                    fields = dict(field.split('=', 1) if '=' in field else (field, True)
                                  for field in argv[i + 1].split(','))
                    require(fields.get('target') not in mounts, 'duplicate recovery mount destination')
                    mounts[fields.get('target')] = fields
            require(all(mounts[name].get('readonly') is True for name in ('/work', '/artifacts', '/kernel-work')) and
                    'readonly' not in mounts['/out'] and mounts['/kernel-work']['type'] == 'volume' and
                    mounts['/kernel-work']['source'] == volume['Name'] and
                    mounts['/artifacts']['source'] == receipt['artifacts'], 'recovery dependency/source mount differs')
    launch = checkouts['recovery_launch']['command']
    require(isinstance(launch, list) and any(arg.endswith('/stalled_host_linux/reproduce.sh') for arg in launch) and
            launch.count('--dependency-release') == 1 and
            launch[launch.index('--dependency-release') + 1] == receipt['dependency_release'],
            'actual recovery launch differs from bound dependencies')
    for name in ('completion', 'runtime-binding', 'lifecycle', 'declaration'):
        require(sha(run / 'dependency-receipts' / (name + '.json')) == sha(dep / (name + '.json')),
                'wrapper used another dependency receipt: ' + name)
    associations = [read(run / ('dependency-binding-' + stage + '.json')) for stage in ('before', 'after')]
    for association in associations:
        require(association['schema'] == 'race-window-dependency-association-v1' and
                association['status'] == 'passed' and association['stage'] == 'pre-execution' and
                association['runtime_image'] == runtime['linux_image'] and
                association['dependency_source_commit'] == DEPENDENCY_COMMIT and
                association['kernel_build_volume_checked'] is True and
                association['dependency_completion_sha256'] == sha(dep / 'completion.json') and
                association['dependency_release_report_sha256'] == sha(dep / 'linux-build/linux-release-01/report.json') and
                association['dependency_binary_provenance_sha256'] == sha(dep / 'linux-build/linux-release-01/provenance/report.json'),
                'recovery dependency association differs')
        require(association['accepted_binary_identities']['kernel_sha256'] == provenance['kernel_artifacts']['Image'] and
                association['accepted_binary_identities']['regmap_sha256'] == provenance['kernel_artifacts']['regmap-i2c.ko'] and
                association['accepted_binary_identities']['driver_modules'] ==
                read(dep / 'linux-build/linux-integration-01/driver-modules/modules.json') and
                association['source_files'] == provenance['source_files'], 'accepted dependency binaries differ')
    require({k: v for k, v in associations[0].items() if k != 'checked_at_utc'} ==
            {k: v for k, v in associations[1].items() if k != 'checked_at_utc'}, 'dependencies changed during recovery')
    freeze = read(run / 'run/freeze.json')
    require(freeze['schema'] == 'stalled-host-linux-freeze-v1' and freeze['phase'] == 'measured' and
            freeze['source_parent_commit'] == receipt['source_commit'] and freeze['image'] == runtime['linux_image'] and
            freeze['kernel_sha256'] == provenance['kernel_artifacts']['Image'] and
            freeze['kernel_config_sha256'] == provenance['kernel_artifacts']['config'] and freeze['network'] == 'none' and
            [s['id'] for s in freeze['plan']['cases']] == ['healthy', 'lost-third'], 'recovery freeze differs')
    require(freeze['source_manifest'] and all(before['tracked_files'].get(name) == digest
            for name, digest in freeze['source_manifest'].items()), 'frozen source was not committed clean source')
    fixture = read(run / 'fixture/fixture-build.json')
    require(fixture == read(run / 'run/dependency/fixture-build.json') and fixture['exit_code'] == 0 and
            fixture['fixture_sha256'] == freeze['fixture_sha256'] and
            fixture['kernel_image_sha256'] == freeze['kernel_sha256'] and
            fixture['kernel_config_sha256'] == freeze['kernel_config_sha256'] and
            sha(run / 'run/dependency/kernel.config') == freeze['kernel_config_sha256'] and
            fixture['kernel_build_access'] == 'read-only' and
            all(freeze['source_manifest'].get(name) == digest for name, digest in fixture['sources'].items()),
            'rebuilt fixture source/kernel binding differs')
    require(read(run / 'run/guest-build.json')['exit_code'] == 0, 'guest compilation failed')
    execution = read(run / 'run/execution.json')
    require(execution['sources_unchanged'] is True and [c['case'] for c in execution['cases']] ==
            ['healthy', 'lost-third'], 'new Linux boots incomplete')
    for case in execution['cases']:
        require(case == read(run / 'run' / case['case'] / 'execution.json') and case['simulator_passed'] is True and
                case['simulator_exit'] == case['qemu_exit'] == 0 and case['infrastructure_error'] is None,
                'Linux case execution failed')
    audit = read(run / 'audit.json')
    require(audit['schema'] == 'stalled-host-linux-restored-audit-v1' and
            [c['id'] for c in audit['cases']] == ['healthy', 'lost-third'], 'recovery audit cases differ')
    for case in audit['cases']:
        controls = case['controls']
        require(case['audit']['status'] == 'passed' and controls['passed'] is True and
                controls['rejected_count'] == len(controls['tests']) == 11 and
                {t['name'] for t in controls['tests']} == CONTROL_NAMES and
                all(t['rejected'] is True for t in controls['tests']) and controls['executed_simulations'] == 0,
                'recovery observer or its negative controls failed')
    index = read(run / 'linux-evidence-index.json')
    require(index['schema'] == 'stalled-host-linux-evidence-v1' and index['binding'] == dict(
        source_files=len(freeze['source_manifest']), freeze_sha256=sha(run / 'run/freeze.json'),
        kernel_sha256=freeze['kernel_sha256'], cached_runtime=freeze['image']), 'Linux packet binds another execution')
    before_baseline, after_baseline = read(setup / 'baseline-before.json'), read(setup / 'baseline-after.json')
    require(before_baseline == after_baseline and before_baseline['schema'] == 'stalled-host-clean-baseline-v1' and
            re.fullmatch('[0-9a-f]{40}', before_baseline['baseline_commit']) and
            re.fullmatch('[0-9a-f]{64}', before_baseline['baseline_archive_sha256']) and before_baseline['files'] and
            all(re.fullmatch('[0-9a-f]{64}', digest) for digest in before_baseline['files'].values()),
            'earlier evidence or baseline changed')
    return dict(schema='stalled-host-clean-setup-binding-v1', status='verified',
                dependency_commit=DEPENDENCY_COMMIT, recovery_commit=receipt['source_commit'],
                dependency_completion_sha256=sha(dep / 'completion.json'), runtime_image=runtime['linux_image'],
                kernel_volume=volume['Name'], wrapper_receipt_sha256=sha(run / 'receipt.json'),
                freeze_sha256=sha(run / 'run/freeze.json'), linux_archive_sha256=index['archive_sha256'],
                fresh_dependency_phase_count=len(PHASES), linux_cases=2, observer_controls=22,
                limits=LIMITS)


def export(setup, dependency, release, linux_index, summary, archive):
    require(not summary.exists() and not archive.exists(), 'export outputs must be new')
    require(summary.parent.resolve() == archive.parent.resolve() == linux_index.parent.resolve(),
            'setup summary/archive and Linux index must be siblings')
    selected = {}

    def add(base, name, destination):
        safe(name)
        safe(destination)
        path = base / name
        require(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(base.resolve()),
                'missing or unsafe receipt source: ' + str(path))
        selected[destination] = path.read_bytes()

    for name in ('checkout-receipts.json', 'clone-commands.json', 'dependency-launch.log',
                 'recovery-launch.log', 'baseline-before.json', 'baseline-after.json'):
        add(setup, name, 'setup/' + name)
    for name in ('completion.json', 'declaration.json', 'runtime-binding.json', 'commands.json', 'lifecycle.json',
                 'kernel-volume-create.log', 'linux-runtime-build.log', 'prepare-execute.log', 'linux-execute.log',
                 'reviewer/build.log', 'reviewer/host-status.txt', 'reviewer/host-runtime.txt',
                 'reviewer/container-image-id.txt', 'reviewer/result/report.json',
                 'linux-build/linux-release-inputs.json', 'linux-build/linux-release-prepare-0.log',
                 'linux-build/linux-release-prepare-1.log', 'linux-build/linux-release-01/report.json',
                 'linux-build/linux-release-01/provenance/report.json'):
        add(dependency, name, 'dependency/' + name)
    for phase in read(dependency / 'linux-build/linux-release-01/report.json')['phases']:
        safe(phase['log'])
        require(phase['log'].startswith('build/'), 'phase log outside build')
        name = 'linux-build/' + phase['log'][6:]
        add(dependency, name, 'dependency/' + name)
    for name in ('kernel-download.json', 'kernel-build-receipt.json', 'extract.json', 'extract.log',
                 'configure.json', 'configure.log', 'kernel-build.json', 'kernel-build.log', 'kernel.config',
                 'packages.txt', 'upstream/manifest.json', 'driver-modules/modules.json',
                 'driver-modules/old-build.log', 'driver-modules/race_fix-build.log', 'driver-modules/complete_fix-build.log'):
        name = 'linux-build/linux-integration-01/' + name
        add(dependency, name, 'dependency/' + name)
    for name in BUILD_SOURCES:
        add(dependency / 'linux-source', name, 'dependency/source/' + name)
    for source, target in (('kernel-volume.json', 'kernel-volume.json'), ('linux-image.json', 'linux-image.json'),
                           ('reviewer/container-image.json', 'base-image.json'),
                           ('prepare-container.json', 'prepare-container.json'), ('prepare-final.json', 'prepare-final.json'),
                           ('linux-container.json', 'linux-container.json'), ('linux-final.json', 'linux-final.json'),
                           ('reviewer/container-config.json', 'reviewer-container.json'),
                           ('reviewer/container-final.json', 'reviewer-final.json')):
        selected['dependency/identity/' + target] = encoded(identity(dependency / source))
    receipt = read(release / 'receipt.json')
    names = set(receipt['records']) | {'receipt.json', 'commands.json', 'source-before.json', 'source-after.json',
        'dependency-binding-before.json', 'dependency-binding-after.json', 'fixture/fixture-build.json', 'audit.json',
        'run/freeze.json', 'run/execution.json', 'run/guest-build.json', 'run/dependency/fixture-build.json',
        'run/dependency/kernel.config', 'run/healthy/execution.json', 'run/lost-third/execution.json'}
    names |= {'dependency-receipts/' + name + '.json' for name in ('completion', 'runtime-binding', 'lifecycle', 'declaration')}
    names |= {c['log'] for c in read(release / 'commands.json')}
    for name in sorted(names):
        require(Path(name).suffix in ('.json', '.log', '.md', '.txt', '.config') or name.endswith('kernel.config'),
                'non-receipt wrapper file refused: ' + name)
        add(release, name, 'recovery/' + name)
    add(linux_index.parent, linux_index.name, 'recovery/linux-evidence-index.json')
    index = read(linux_index)
    require(safe(index['archive']).name == index['archive'] and
            sha(linux_index.parent / index['archive']) == index['archive_sha256'] and
            (linux_index.parent / index['archive']).stat().st_size == index['archive_bytes'],
            'Linux evidence archive differs')
    for name in ('tools/stalled_host_clean_setup_evidence.py', 'tools/short_pulse_clean_setup_evidence.py'):
        add(ROOT, name, name)
    with tempfile.TemporaryDirectory(prefix='recovery-clean-export-') as directory:
        restored = Path(directory)
        for name, data in selected.items():
            path = restored / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        binding = coherent(restored)
        exporter = exporter_identity(restored)
    inventory = {name: dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest()) for name, data in sorted(selected.items())}
    require(len(inventory) <= 512 and sum(item['bytes'] for item in inventory.values()) <= MAX_TOTAL, 'receipt packet too large')
    manifest = dict(schema=ARCHIVE_SCHEMA, files=inventory)
    archive.parent.mkdir(parents=True, exist_ok=True)
    with archive.open('xb') as stream, tarfile.open(fileobj=stream, mode='w:gz') as tar:
        for name, data in [('manifest.json', encoded(manifest)), *sorted(selected.items())]:
            item = tarfile.TarInfo(name)
            item.size, item.mode, item.mtime = len(data), 0o644, 0
            tar.addfile(item, io.BytesIO(data))
    record = dict(schema=SCHEMA, binding=binding, exporter=exporter,
                  evidence=dict(archive=archive.name, sha256=sha(archive), bytes=archive.stat().st_size, files=len(inventory)),
                  linux_evidence=dict(index=linux_index.name, index_sha256=sha(linux_index),
                                      archive=index['archive'], archive_sha256=index['archive_sha256']))
    with summary.open('xb') as stream:
        stream.write(encoded(record))
    return dict(status='exported', summary=str(summary), archive=str(archive), files=len(inventory))


def verify(summary):
    record = read(summary)
    require(record['schema'] == SCHEMA, 'unknown setup summary schema')
    evidence = record['evidence']
    require(safe(evidence['archive']).name == evidence['archive'], 'setup archive must be sibling file')
    archive = summary.parent / evidence['archive']
    require(sha(archive) == evidence['sha256'] and archive.stat().st_size == evidence['bytes'], 'setup archive bytes differ')
    linked = record['linux_evidence']
    for key in ('index', 'archive'):
        require(safe(linked[key]).name == linked[key] and
                sha(summary.parent / linked[key]) == linked[key + '_sha256'], 'linked Linux ' + key + ' differs')
    with tempfile.TemporaryDirectory(prefix='recovery-clean-restore-') as directory:
        root = Path(directory)
        with tarfile.open(archive, 'r:gz') as tar:
            members = tar.getmembers()
            require(1 < len(members) <= 513 and sum(m.size for m in members) <= MAX_TOTAL + 1048576 and
                    len({m.name for m in members}) == len(members), 'invalid or oversized receipt archive')
            require(all(m.isfile() and 0 <= m.size <= 16777216 for m in members), 'nonregular or oversized archive member')
            for member in members:
                safe(member.name)
            manifest = json.load(tar.extractfile('manifest.json'))
            require(manifest['schema'] == ARCHIVE_SCHEMA, 'unknown receipt archive schema')
            inventory = manifest['files']
            require({m.name for m in members} == set(inventory) | {'manifest.json'} and
                    len(inventory) == evidence['files'], 'receipt archive inventory differs')
            for member in members:
                data = tar.extractfile(member).read()
                if member.name in inventory:
                    require(inventory[member.name] == dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest()),
                            'retained receipt differs: ' + member.name)
                path = root / member.name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
        for name in ('tools/stalled_host_clean_setup_evidence.py', 'tools/short_pulse_clean_setup_evidence.py'):
            require(sha(root / name) == sha(ROOT / name), 'setup verifier differs from archived source')
        index_path = root / 'recovery/linux-evidence-index.json'
        require(sha(index_path) == linked['index_sha256'], 'linked Linux index differs')
        index = read(index_path)
        require(index['archive'] == linked['archive'] and index['archive_sha256'] == linked['archive_sha256'] and
                (summary.parent / linked['archive']).stat().st_size == index['archive_bytes'],
                'Linux packet index and linked archive disagree')
        binding = coherent(root)
        require(binding == record['binding'], 'setup summary binding differs from restored receipts')
        require(exporter_identity(root) == record['exporter'], 'setup exporter source identity differs')
    return dict(schema='stalled-host-clean-setup-restoration-v1', status='passed',
                summary_sha256=sha(summary), archive_sha256=sha(archive), verified_files=len(inventory),
                binding=binding, exporter=record['exporter'], simulation_rerun=False, qemu_boot_rerun=False, omitted_binaries_rechecked=False,
                legacy_observations_reaudited=False, recovery_wire_observations_reaudited=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('export', 'verify'))
    parser.add_argument('--setup-root', type=Path)
    parser.add_argument('--dependency-root', type=Path)
    parser.add_argument('--release-root', type=Path)
    parser.add_argument('--linux-index', type=Path)
    parser.add_argument('--summary', type=Path, required=True)
    parser.add_argument('--archive', type=Path)
    parser.add_argument('--output', type=Path, help='new export or verification receipt')
    args = parser.parse_args()
    if args.output and args.output.exists():
        parser.error('output already exists')
    if args.mode == 'export' and any(getattr(args, name) is None for name in
                                   ('setup_root', 'dependency_root', 'release_root', 'linux_index', 'archive')):
        parser.error('export requires setup, dependency and release roots, Linux index and archive')
    result = (export(args.setup_root, args.dependency_root, args.release_root, args.linux_index, args.summary, args.archive)
              if args.mode == 'export' else verify(args.summary))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open('xb') as stream:
            stream.write(encoded(result))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
