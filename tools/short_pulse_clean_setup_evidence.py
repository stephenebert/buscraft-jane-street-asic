#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Export and verify portable receipts for the two-checkout clean setup.

This verifies retained local build/launch receipts and their association with
the three-case recipe audit. It neither reruns simulations nor verifies bytes
of omitted runtimes, kernels, modules, guests or legacy raw observations.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DEPENDENCY_COMMIT = 'c23ef8aecb6926b8cb5cf50fa44df7f374e9a855'
PHASES = ('kernel-build', 'drivers-build', 'fixture-build', 'guest-build',
          'physical-guest-build', 'linux-matrix', 'linux-audit', 'linux-controls',
          'peer-model-tests', 'physical-profile', 'physical-audit', 'physical-controls',
          'host-bridge', 'host-kernel', 'sdk-contract', 'loader-run', 'loader-audit',
          'loader-controls', 'continuous-run', 'continuous-audit', 'continuous-controls',
          'board-envelope', 'board-audit', 'board-controls', 'binary-provenance')
OUTER_PHASES = ('reviewer', 'linux-runtime-build', 'linux-clone', 'linux-checkout',
                'kernel-volume-create', 'prepare-create', 'prepare-execute',
                'linux-create', 'linux-execute', 'linux-chapter', 'landing')
BUILD_SOURCES = ('demo/submission/run.sh', 'demo/submission/run.py',
                 'demo/reviewer/run.sh', 'demo/reviewer/Dockerfile',
                 'demo/reviewer/runtime-manifest.json', 'demo/reviewer/install-runtime.py',
                 'experiments/release_integration/Dockerfile',
                 'experiments/release_integration/run.py',
                 'experiments/linux_integration/build_kernel.py',
                 'experiments/linux_integration/prepare_sources.py',
                 'experiments/linux_integration/prepare_guest.py',
                 'experiments/linux_integration/kernel.config')
LIMITS = [
    'Retained local receipts and hashes are not external attestation.',
    'No simulation, kernel build or runtime build is rerun by this verifier.',
    'Runtime images, kernel archives, binaries, Git clones and full legacy raw observations are omitted; their bytes are not rechecked.',
    'The simulator suite is a freshly downloaded pinned prebuilt archive, not a simulator source compilation.',
    'The dependency reviewer source is read-only; its disposable Linux clone permits generated build products and checks tracked bytes afterward.',
    'The recipe source and dependency mounts are read-only; only its new output is writable.',
    'The retained recipe audit reports three UART comparisons; this setup verifier does not re-audit public wire observations.',
]


def require(value, message):
    if not value:
        raise ValueError(message)


def read(path):
    return json.loads(Path(path).read_text())


def encoded(value):
    return (json.dumps(value, indent=2) + '\n').encode()


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1048576), b''):
            digest.update(block)
    return digest.hexdigest()


def safe(name):
    path = PurePosixPath(name)
    require(bool(name) and str(path) == name and not path.is_absolute() and
            '..' not in path.parts and path != PurePosixPath('.'), 'unsafe archive path: ' + name)
    return path


def key_values(path):
    return dict(line.split('=', 1) for line in path.read_text().splitlines() if '=' in line)


def identity(path):
    """Allowlist inspect fields; never export container environments or labels."""
    items = read(path)
    require(isinstance(items, list) and len(items) == 1, 'expected one inspected object')
    item = items[0]
    value = {key: item[key] for key in ('Id', 'Created', 'Image', 'Name') if key in item}
    if 'HostConfig' in item:
        value['host'] = {key: item['HostConfig'].get(key) for key in
                         ('NetworkMode', 'ReadonlyRootfs', 'NanoCpus', 'Memory')}
        value['mounts'] = [{key: m[key] for key in ('Type', 'Name', 'Source', 'Destination', 'RW') if key in m}
                           for m in item.get('Mounts', [])]
        value['command'] = {key: item.get('Config', {}).get(key) for key in ('Image', 'Entrypoint', 'Cmd')}
        value['state'] = {key: item.get('State', {}).get(key) for key in ('Status', 'ExitCode', 'OOMKilled', 'Error')}
    elif 'Driver' in item:
        value = {key: item.get(key) for key in ('Name', 'CreatedAt', 'Driver', 'Scope')}
    else:
        value['architecture'] = item.get('Architecture')
        value['os'] = item.get('Os')
    return dict(schema='clean-setup-inspect-identity-v1', original_sha256=sha(path), identity=value)


def outcome(audit):
    require(audit['schema'] == 'short-pulse-reusable-audit-v1' and audit['status'] == 'qualified' and
            not audit['qualification_failures'], 'recipe qualification failed')
    require(audit['hardware_profile'] == 'flex-v3' and audit['engine'] == 1 and
            audit['qualified_cases'] == audit['uart_comparisons'] == 3 and
            audit['predeclared_cases'] == 2 and audit['observed_only_cases'] == 1,
            'recipe coverage differs')
    require(audit['observation_reaudit_only'] is False and audit['omitted_boot_binaries_rechecked'] is True,
            'original full recipe audit required')
    cases = {(c['variant'], c['case_id']): c for c in audit['cases']}
    specs = {('complete_fix', 'required-1500us'): (1500, 10, 'mismatch', 0),
             ('complete_fix', 'required-1800us'): (1800, 10, 'matched', 1),
             ('old', 'observe-late-1800us'): (1800, 1300, 'observed_only', None)}
    require(len(audit['cases']) == len(cases) == 3 and set(cases) == set(specs), 'recipe case identities differ')
    for key, (width, delay, expected, notifications) in specs.items():
        case = cases[key]
        require(case['qualification'] == case['uart']['status'] == 'passed' and
                case['uart']['complete_frames'] > 0 and case['actual_pulse_width_ps'] == width * 1000000 and
                case['delay_us'] == delay and case['expectation_outcome'] == expected,
                'recipe outcome differs: ' + key[1])
        observed = case['observed']['notifications']
        require(type(observed) is int and observed >= 0 and
                (notifications is None or observed == notifications), 'notification outcome differs: ' + key[1])
        require(case['prediction_mode'] == ('observed_only' if key[0] == 'old' else 'predeclared') and
                case['predicted'] == ({} if key[0] == 'old' else {'notifications': 1}), 'prediction mode differs')
        require(case['discrepancies'] == ([dict(field='notifications', predicted=1, observed=0)]
                                        if width == 1500 else []), 'per-case discrepancy differs')
    require(audit['prediction_comparison'] == 'discrepancies' and audit['prediction_discrepancies'] ==
            [dict(case='complete_fix-required-1500us', field='notifications', predicted=1, observed=0)],
            'unmet requirement was hidden or changed')
    return [dict(driver=key[0], case=key[1], outcome=specs[key][2], notifications=cases[key]['observed']['notifications'])
            for key in sorted(specs)]


def coherent(root):
    """Check the receipt graph without depending on original paths or Docker."""
    dep, recipe, setup = root/'dependency', root/'recipe', root/'setup'
    checkouts = read(setup/'checkout-receipts.json')
    require(checkouts['schema'] == 'short-pulse-clean-checkouts-v1', 'unknown checkout receipt')
    for role in ('dependency', 'recipe'):
        checkout = checkouts[role]
        require(re.fullmatch('[0-9a-f]{40}', checkout['commit']) and re.fullmatch('[0-9a-f]{40}', checkout['tree']),
                'invalid checkout identity')
        require(checkout['before_status'] == checkout['after_status'] == '' and
                checkout['full_history'] is True and checkout['remotes'] == [], 'checkout was not clean/local/full')
    require(checkouts['dependency']['commit'] == DEPENDENCY_COMMIT and
            checkouts['recipe']['commit'] != DEPENDENCY_COMMIT, 'two checkout identities differ from contract')
    require(checkouts['dependency_launch']['exit_code'] == 0 and
            '--fresh-runtime' in checkouts['dependency_launch']['command'] and
            checkouts['recipe_launch']['exit_code'] == 2, 'launch verdict differs')
    completion = read(dep/'completion.json'); declaration = read(dep/'declaration.json')
    require(completion['schema'] == 'consolidated-reviewer-completion-v1' and completion['status'] == 'passed' and
            completion['source_commit'] == DEPENDENCY_COMMIT and
            completion['source_tree'] == checkouts['dependency']['tree'], 'dependency completion differs')
    require(completion['physical_execution'] is False and completion['published'] is False and
            completion['submitted'] is False, 'unexpected external/physical action')
    require(declaration['source_commit'] == completion['source_commit'] and
            declaration['source_tree'] == completion['source_tree'] and declaration['fresh_runtime'] is True and
            declaration['no_preexisting_build_inputs'] is True and
            declaration['local_docker_endpoint'].startswith('unix://'), 'fresh local declaration differs')
    runtime = read(dep/'runtime-binding.json')
    require(runtime['linux_image'] == completion['linux_image'] and runtime['base_image'] == completion['base_image'] and
            runtime['base_fresh_runtime'] is True and runtime['linux_build_cache_disabled'] is True,
            'runtime binding differs')
    require(re.fullmatch('sha256:[0-9a-f]{64}', runtime['linux_image']), 'runtime is not immutable')
    for name, key in (('base-image', 'base_image'), ('linux-image', 'linux_image')):
        image = read(dep/'identity'/(name+'.json'))['identity']
        require(image['Id'] == runtime[key] and image['architecture'] == 'arm64' and image['os'] == 'linux',
                'runtime image inspection differs')
    outer = read(dep/'commands.json')
    require(tuple(c['name'] for c in outer) == OUTER_PHASES and all(c['returncode'] == 0 for c in outer),
            'dependency phase failed/missing/reordered')
    commands = {c['name']: c['command'] for c in outer}
    require('--fresh-runtime' in commands['reviewer'] and '--no-cache' in commands['linux-runtime-build'] and
            'REVIEWER_IMAGE=' in ' '.join(commands['linux-runtime-build']), 'fresh runtime commands absent')
    status = key_values(dep/'reviewer/host-status.txt'); host = key_values(dep/'reviewer/host-runtime.txt')
    require(status == dict(status='complete', exit_code='0', source_revision=DEPENDENCY_COMMIT) and
            host['fresh_runtime'] == '1' and host['endpoint'].startswith('unix://') and
            host['platform'] == 'linux/arm64', 'reviewer fresh launch differs')
    require((dep/'reviewer/container-image-id.txt').read_text().strip() == runtime['base_image'], 'base image differs')
    reviewer = read(dep/'reviewer/result/report.json')
    require(sha(dep/'reviewer/result/report.json') == completion['reviewer_report_sha256'] and
            reviewer['status'] == 'complete' and reviewer['revision'] == DEPENDENCY_COMMIT and
            reviewer['sources_unchanged'] is True and reviewer['commands'] and
            all(c['exit_code'] == 0 for c in reviewer['commands'].values()), 'reviewer report differs')
    release_path = dep/'linux-build/linux-release-01/report.json'; release = read(release_path)
    require(sha(release_path) == completion['linux_report_sha256'] and
            release['schema'] == 'linux-release-reproduction-v1' and release['status'] == 'passed' and
            release['source_commit'] == DEPENDENCY_COMMIT and release['source_tree'] == completion['source_tree'] and
            release['runtime_image'] == runtime['linux_image'] and
            all(release[k] is True for k in ('sources_unchanged', 'fresh_kernel_volume', 'fresh_source_downloads')),
            'Linux build report differs')
    require(tuple(c['name'] for c in release['phases']) == PHASES and
            all(c['returncode'] == 0 for c in release['phases']), 'Linux phases incomplete or failed')
    for phase in release['phases']:
        safe(phase['log']); require(phase['log'].startswith('build/'), 'phase log outside build')
        require(sha(dep/'linux-build'/phase['log'][6:]) == phase['log_sha256'], 'Linux phase log changed')
    for name in BUILD_SOURCES:
        require(sha(dep/'source'/name) == release['source_sha256'][name], 'build source differs: ' + name)
    require('--no-cache --pull' in (dep/'source/demo/reviewer/run.sh').read_text() and
            "require(not any(Path('/kernel-work').iterdir())" in
            (dep/'source/experiments/release_integration/run.py').read_text(), 'fresh setup guards absent')
    require(sha(dep/'source/demo/reviewer/runtime-manifest.json') == runtime['base_manifest_sha256'] and
            sha(dep/'source/experiments/release_integration/Dockerfile') == runtime['extension_dockerfile_sha256'],
            'runtime recipe source binding differs')
    for name, digest in release['artifact_sha256'].items():
        safe(name)
        if name.startswith('build/'):
            retained = dep/'linux-build'/name[6:]
            if retained.is_file(): require(sha(retained) == digest, 'retained dependency artifact changed: ' + name)
    prep_path = dep/'linux-build/linux-release-inputs.json'; prep = read(prep_path)
    require(sha(prep_path) == release['prepared_inputs_sha256'] and prep['status'] == 'prepared' and
            prep['fresh_source_downloads'] is True and prep['source_sha256'] == release['source_sha256'] and
            len(prep['phases']) == 2 and all(p['returncode'] == 0 for p in prep['phases']), 'fresh downloads differ')
    for phase in prep['phases']:
        safe(phase['log']); require(phase['log'].startswith('build/'), 'preparation log outside build')
        require(sha(dep/'linux-build'/phase['log'][6:]) == phase['log_sha256'], 'preparation log changed')
    provenance_path = dep/'linux-build/linux-release-01/provenance/report.json'; provenance = read(provenance_path)
    bound = release['reports']['binary_provenance']
    require(provenance == bound['summary'] and provenance['status'] == bound['status'] == 'passed' and
            sha(provenance_path) == bound['sha256'] == release['child_reports']['provenance/report.json'],
            'binary provenance differs')
    kernel = dep/'linux-build/linux-integration-01'
    require(read(kernel/'kernel-download.json')['sha256'] == provenance['kernel_source_sha256'] and
            read(kernel/'kernel-build-receipt.json')['artifacts'] == provenance['kernel_artifacts'],
            'kernel build/download metadata differs')
    for name in ('extract', 'configure', 'kernel-build'):
        require(read(kernel/(name+'.json'))['returncode'] == 0, 'kernel build command failed')
    lifecycle = read(dep/'lifecycle.json'); volume = read(dep/'identity/kernel-volume.json')['identity']
    require(lifecycle['failure'] is None and lifecycle['kernel_volume_retained'] is True and
            lifecycle['kernel_volume'] == volume['Name'] == (dep/'kernel-volume-create.log').read_text().strip() and
            volume['Driver'] == volume['Scope'] == 'local' and volume['CreatedAt'] and
            commands['kernel-volume-create'][-3:] == ['volume', 'create', volume['Name']] and
            len(lifecycle['containers']) == 2 and all(c['returncode'] == 0 for c in lifecycle['containers']),
            'new volume/lifecycle evidence differs')
    for stage in ('prepare', 'linux', 'reviewer'):
        initial = read(dep/'identity'/(stage+'-container.json'))['identity']
        final = read(dep/'identity'/(stage+'-final.json'))['identity']
        image = runtime['base_image' if stage == 'reviewer' else 'linux_image']
        require(initial['Id'] == final['Id'] and initial['Image'] == final['Image'] == image and
                final['state']['ExitCode'] == 0 and final['state']['OOMKilled'] is False and
                initial['host']['NetworkMode'] == ('bridge' if stage == 'prepare' else 'none') and
                initial['host']['ReadonlyRootfs'] is True, 'container execution identity differs: ' + stage)
        mounts = {m['Destination']: m for m in initial['mounts']}
        require(mounts['/work']['RW'] is (stage != 'reviewer'), 'dependency source mount differs')
        if stage == 'linux': require(mounts['/kernel-work']['Name'] == volume['Name'], 'kernel mount differs')
    audit = read(recipe/'audit.json'); outcomes = outcome(audit)
    freeze = read(recipe/'freeze.json'); association = read(recipe/'dependency-binding.json')
    require(audit['runtime_image'] == freeze['runtime_image'] == association['runtime_image'] == runtime['linux_image'] and
            audit['source_parent_commit'] == freeze['source_parent_commit'] == checkouts['recipe']['commit'],
            'recipe uses another runtime/source')
    require(association['status'] == 'passed' and association['stage'] == 'pre-execution' and
            association['dependency_source_commit'] == DEPENDENCY_COMMIT and
            association['dependency_completion_sha256'] == sha(dep/'completion.json') and
            association['dependency_release_report_sha256'] == sha(release_path) and
            association['dependency_binary_provenance_sha256'] == sha(provenance_path) and
            association['kernel_build_volume_checked'] is True, 'recipe dependency association differs')
    accepted = association['accepted_binary_identities']
    require(accepted['kernel_sha256'] == provenance['kernel_artifacts']['Image'] and
            accepted['regmap_sha256'] == provenance['kernel_artifacts']['regmap-i2c.ko'] and
            accepted['driver_modules'] == read(kernel/'driver-modules/modules.json') and
            association['source_files'] == provenance['source_files'], 'accepted binary/source identity differs')
    require(all(freeze['input_binaries'][key] == accepted[key] for key in ('kernel_sha256', 'regmap_sha256')) and
            freeze['input_binaries']['driver_modules'] ==
            {variant: accepted['driver_modules'][variant] for variant in ('old', 'complete_fix')},
            'recipe froze different dependency binaries')
    require(freeze['dependency_binding_sha256'] == sha(recipe/'dependency-binding.json') and
            freeze['build_receipt_sha256'] == sha(recipe/'build-receipt.json') and
            freeze['kernel_volume'] == volume['Name'] and freeze['kernel_volume_access'] == 'read-only' and
            freeze['source_checkout_access'] == 'read-only' and freeze['dedicated_output_mount'] == 'read-write',
            'recipe source/dependency freeze differs')
    manifest = read(recipe/'source-manifest.json')
    require(sha(recipe/'source-manifest.json') == audit['source_manifest_sha256'] and manifest == freeze['source_manifest'] and
            all(checkouts['recipe']['tracked_sha256'].get(name) == digest for name, digest in manifest.items()),
            'executed source was not the clean committed recipe checkout')
    require(audit['recipe_sha256'] == checkouts['recipe']['tracked_sha256'].get(
        'experiments/short_pulse_linux/example_recipe.json'), 'recipe differs from committed three-case example')
    launch = checkouts['recipe_launch']['command']
    for option, value in (('--runtime-image', runtime['linux_image']), ('--kernel-volume', volume['Name'])):
        require(launch.count(option) == 1 and launch[launch.index(option)+1] == value, 'recipe launch input differs')
    require('--prepare-only' not in launch and any(str(arg).endswith('reproduce_recipe.sh') for arg in launch),
            'full recipe launch absent')
    for name in ('recipe', 'plan', 'programs'):
        require(sha(recipe/(name+'.json')) == audit[name+'_sha256'] == freeze[name+'_sha256'], 'recipe declaration differs')
    build = read(recipe/'build-receipt.json')
    require(build['status'] == 'passed' and build['runtime_image'] == runtime['linux_image'] and
            build['source_parent_commit'] == checkouts['recipe']['commit'] and
            all(manifest.get(name) == digest for name, digest in build['sources'].items()) and
            all(c['exit_code'] == 0 for c in build['commands']), 'recipe fixture/guest build differs')
    recipe_commands = read(recipe/'commands.json')
    require([(c['name'], c['exit_code']) for c in recipe_commands] ==
            [('fixture-build', 0), ('guest-build', 0), ('matrix', 0), ('audit', 2), ('controls', 0)],
            'recipe process verdict was changed')
    controls = read(recipe/'controls.json')
    require(controls['status'] == 'passed' and controls['baseline_recipe_sha256'] == audit['recipe_sha256'] and
            controls['negative_controls'] and controls['positive_controls'] and
            controls['rejected_count'] == len(controls['negative_controls']) and
            all(c['rejected'] is True for c in controls['negative_controls']) and
            all(c['passed'] is True for c in controls['positive_controls']), 'recipe controls failed')
    before = read(setup/'baseline-before.json'); after = read(setup/'baseline-after.json')
    require(before and before == after and all(re.fullmatch('[0-9a-f]{64}', digest) for digest in before.values()),
            'baseline preservation receipts differ')
    restored_index = setup/'index-restoration.json'
    if restored_index.exists():
        restored = read(restored_index)
        require(restored['status'] == 'passed' and restored['simulation_rerun'] is False and
                restored['source_commit'] == checkouts['recipe']['commit'] and
                [c['name'] for c in restored['commands']] == ['index', 'spi', 'spi-routed', 'pulse-original', 'pulse-reusable'] and
                all(c['exit_code'] == 0 for c in restored['commands']), 'historical restoration checks differ')
        for command in restored['commands']:
            safe(command['log']); require((setup/command['log']).is_file(), 'restoration log missing')
    return dict(schema='short-pulse-clean-setup-binding-v1', status='verified',
                dependency_commit=DEPENDENCY_COMMIT, recipe_commit=checkouts['recipe']['commit'],
                dependency_completion_sha256=sha(dep/'completion.json'), runtime_image=runtime['linux_image'],
                kernel_volume=volume['Name'], recipe_audit_sha256=sha(recipe/'audit.json'),
                recipe_source_manifest_sha256=sha(recipe/'source-manifest.json'),
                fresh_dependency_phase_count=len(release['phases']), recipe_exit_code=2,
                recipe_outcomes=outcomes, uart_pairs_reported=3, limits=LIMITS)


def export(rehearsal, run, summary, archive):
    require(not summary.exists() and not archive.exists(), 'refusing existing export')
    require(summary.parent.resolve() == archive.parent.resolve(), 'summary and archive must be siblings')
    dep = rehearsal/'dependency-source/build/consolidated-fresh-01'
    selected = {}

    def add(base, name, destination):
        safe(name); safe(destination)
        path = base/name
        require(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(base.resolve()),
                'missing/unsafe source: ' + str(path))
        selected[destination] = path.read_bytes()

    for name in ('checkout-receipts.json', 'clone-commands.json', 'dependency-launch.log',
                 'recipe-launch.log', 'baseline-before.json', 'baseline-after.json'):
        add(rehearsal, name, 'setup/'+name)
    if (rehearsal/'index-restoration.json').is_file():
        add(rehearsal, 'index-restoration.json', 'setup/index-restoration.json')
        for command in read(rehearsal/'index-restoration.json')['commands']:
            add(rehearsal, command['log'], 'setup/'+command['log'])
    for name in ('completion.json', 'declaration.json', 'runtime-binding.json', 'commands.json', 'lifecycle.json',
                 'kernel-volume-create.log', 'linux-runtime-build.log', 'prepare-execute.log', 'linux-execute.log',
                 'reviewer/build.log', 'reviewer/host-status.txt', 'reviewer/host-runtime.txt',
                 'reviewer/container-image-id.txt', 'reviewer/result/report.json',
                 'linux-build/linux-release-inputs.json', 'linux-build/linux-release-prepare-0.log',
                 'linux-build/linux-release-prepare-1.log', 'linux-build/linux-release-01/report.json',
                 'linux-build/linux-release-01/provenance/report.json'):
        add(dep, name, 'dependency/'+name)
    for phase in read(dep/'linux-build/linux-release-01/report.json')['phases']:
        safe(phase['log']); require(phase['log'].startswith('build/'), 'phase log outside build')
        name = 'linux-build/'+phase['log'][6:]; add(dep, name, 'dependency/'+name)
    for name in ('kernel-download.json', 'kernel-build-receipt.json', 'extract.json', 'extract.log',
                 'configure.json', 'configure.log', 'kernel-build.json', 'kernel-build.log',
                 'kernel.config', 'packages.txt', 'upstream/manifest.json', 'driver-modules/modules.json',
                 'driver-modules/old-build.log', 'driver-modules/race_fix-build.log', 'driver-modules/complete_fix-build.log'):
        relative = 'linux-build/linux-integration-01/'+name; add(dep, relative, 'dependency/'+relative)
    for name in BUILD_SOURCES:
        add(dep/'linux-source', name, 'dependency/source/'+name)
    for source, target in (('kernel-volume.json', 'kernel-volume.json'), ('linux-image.json', 'linux-image.json'),
                           ('reviewer/container-image.json', 'base-image.json'),
                           ('prepare-container.json', 'prepare-container.json'), ('prepare-final.json', 'prepare-final.json'),
                           ('linux-container.json', 'linux-container.json'), ('linux-final.json', 'linux-final.json'),
                           ('reviewer/container-config.json', 'reviewer-container.json'),
                           ('reviewer/container-final.json', 'reviewer-final.json')):
        selected['dependency/identity/'+target] = encoded(identity(dep/source))
    for name in ('audit.json', 'controls.json', 'freeze.json', 'commands.json', 'build-receipt.json',
                 'dependency-binding.json', 'recipe.json', 'plan.json', 'programs.json',
                 'fixture-build.log', 'guest-build.log', 'matrix.log', 'audit.log', 'controls.log'):
        add(run, name, 'recipe/'+name)
    add(run, 'matrix/source-manifest.json', 'recipe/source-manifest.json')
    selected['exporter.py'] = Path(__file__).read_bytes()
    with tempfile.TemporaryDirectory(prefix='pulse-clean-setup-') as directory:
        root = Path(directory)
        for name, data in selected.items():
            path = root/name; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(data)
        binding = coherent(root)
    inventory = {name: dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
                 for name, data in sorted(selected.items())}
    manifest = dict(schema='short-pulse-clean-setup-archive-v1', files=inventory)
    archive.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, 'w:gz') as tar:
        for name, data in [('manifest.json', encoded(manifest)), *sorted(selected.items())]:
            info = tarfile.TarInfo(name); info.size = len(data); info.mode = 0o644; info.mtime = 0
            tar.addfile(info, io.BytesIO(data))
    record = dict(schema='short-pulse-clean-setup-evidence-v1', binding=binding,
                  evidence=dict(archive=archive.name, bytes=archive.stat().st_size,
                                sha256=sha(archive), files=len(inventory)))
    summary.write_bytes(encoded(record))
    return dict(status='exported', summary=str(summary), archive=str(archive), files=len(inventory))


def verify(summary):
    record = read(summary)
    require(record['schema'] == 'short-pulse-clean-setup-evidence-v1', 'unknown summary schema')
    name = record['evidence']['archive']; require(safe(name).name == name, 'archive must be sibling file')
    archive = summary.parent/name
    require(sha(archive) == record['evidence']['sha256'] and archive.stat().st_size == record['evidence']['bytes'],
            'archive bytes differ')
    with tempfile.TemporaryDirectory(prefix='pulse-clean-restored-') as directory:
        root = Path(directory)
        with tarfile.open(archive, 'r:gz') as tar:
            members = tar.getmembers()
            require(len(members) <= 256 and sum(m.size for m in members) <= 134217728, 'archive exceeds receipt bounds')
            require(len({m.name for m in members}) == len(members), 'duplicate archive member')
            require(all(m.isfile() and m.size <= 16777216 for m in members), 'unsafe/oversized member')
            for member in members: safe(member.name)
            manifest = json.load(tar.extractfile('manifest.json'))
            require(manifest['schema'] == 'short-pulse-clean-setup-archive-v1', 'unknown archive schema')
            inventory = manifest['files']
            require({m.name for m in members} == set(inventory) | {'manifest.json'} and
                    len(inventory) == record['evidence']['files'], 'archive inventory differs')
            for member in members:
                data = tar.extractfile(member).read()
                if member.name in inventory:
                    wanted = inventory[member.name]
                    require(len(data) == wanted['bytes'] and hashlib.sha256(data).hexdigest() == wanted['sha256'],
                            'retained file differs: ' + member.name)
                path = root/member.name; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(data)
        require(sha(root/'exporter.py') == sha(Path(__file__)), 'verifier differs from archived version')
        binding = coherent(root)
        require(binding == record['binding'], 'summary binding differs from restored receipts')
    return dict(schema='short-pulse-clean-setup-restoration-v1', status='passed',
                summary_sha256=sha(summary), archive_sha256=sha(archive), verified_files=len(inventory),
                binding=binding, simulation_rerun=False, omitted_binaries_rechecked=False,
                legacy_observations_reaudited=False, recipe_wire_observations_reaudited=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('export', 'verify'))
    parser.add_argument('--rehearsal-root', type=Path)
    parser.add_argument('--recipe-run', type=Path)
    parser.add_argument('--summary', type=Path, default=ROOT/'results/short_pulse_clean_setup.json')
    parser.add_argument('--archive', type=Path, default=ROOT/'results/short_pulse_clean_setup_evidence.tar.gz')
    parser.add_argument('--output', type=Path, help='new export/verification receipt')
    args = parser.parse_args()
    if args.output and args.output.exists(): parser.error('output exists')
    if args.mode == 'export' and (args.rehearsal_root is None or args.recipe_run is None):
        parser.error('export requires --rehearsal-root and --recipe-run')
    result = (export(args.rehearsal_root, args.recipe_run, args.summary, args.archive)
              if args.mode == 'export' else verify(args.summary))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True); args.output.write_bytes(encoded(result))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
