#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Associate sweep dependencies with accepted consolidated build provenance.

This checks supplied source/binary identities against an earlier completed
build, not by recompiling them or by attesting the machine that made receipts.
It can run before a new sweep or as an explicitly post-execution association.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil

ROOT = Path(__file__).resolve().parents[1]
KERNEL_REV = '50bdc4d44110acb5f45670227b16b9fbbaf08527'
KERNEL_ARCHIVE_SHA = 'ed4d93d76fcab65e489069efb987bd0dc375d8a6b6a721a9d4c7e8039389c52c'
VARIANTS = {
    'old': (KERNEL_REV, '2169d84cd90e4c9278962098188886a198b220aad6e74e9ae0cd970e2124c6e3'),
    'race_fix': ('897120d41e7afd9da435cb00041a142aeeb53c07', 'd393d4293f8b560662884cf8058f6c7354568167c5476947799a2082bd881bfa'),
    'complete_fix': ('884af72c90016cfccd5717439c86b48702cbf184', 'a97d31530c474c17ee28d983740322c5c357e5a58be8bd2ed3bf30574004b884'),
}
COMMON = {
    'pinctrl-mcp23s08.h': '77fafe1e402c3fa7a4168404fca547eb7fa7290f311c13480155c5229ca0b343',
    'pinctrl-mcp23s08_i2c.c': 'f1f1dc842a5ad62b1afe24cf110de72bce361947173af2761b103efceebc13ea',
}
MODULES = {'pinctrl-mcp23s08.ko', 'pinctrl-mcp23s08_i2c.ko'}
CHECKER_SOURCES = ('tools/check_race_window_dependencies.py',
    'experiments/release_integration/run.py', 'experiments/release_integration/source_cache.py')


def require(value, message):
    if not value:
        raise ValueError(message)


def sha(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def checker_source_manifest():
    return {name: sha(ROOT / name) for name in CHECKER_SOURCES}


def freeze_checker_sources(destination, expected):
    """Keep executable validators together, checking the already used identities."""
    require(checker_source_manifest() == expected, 'dependency checker sources changed after verification')
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    for name in CHECKER_SOURCES:
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, target)
        require(sha(target) == expected[name], 'copied dependency checker source differs: ' + name)
    return expected


def validate_completion_report(completion, report, runtime_image):
    recovery = completion.get('schema') == 'linux-dependency-recovery-completion-v1'
    require(completion.get('schema') in ('consolidated-reviewer-completion-v1', 'linux-dependency-recovery-completion-v1') and
            completion.get('status') == 'passed', 'dependency release did not complete successfully')
    import sys
    sys.path.insert(0, str(ROOT))
    from experiments.release_integration.source_cache import policy
    policy(report.get('schema'), report.get('fresh_source_downloads'), report.get('source_acquisition'))
    if not recovery:
        require(completion.get('fresh_source_downloads', True) is True and
                completion.get('source_acquisition') is None,
                'original completion has inconsistent source acquisition claims')
    if recovery:
        from experiments.release_integration.run import validate_shape
        validate_shape(report)
        require(report['schema'] == 'linux-release-reproduction-v2' and
                completion.get('fresh_source_downloads') is False and
                completion.get('source_acquisition') == report.get('source_acquisition') and
                completion.get('scope') == 'Linux dependency qualification only; previous reviewer run retained separately',
                'recovery scope or source acquisition differs')
    require(report['schema'] == ('linux-release-reproduction-v2' if recovery else 'linux-release-reproduction-v1') and report['status'] == 'passed'
            and report['sources_unchanged'], 'Linux dependency build is not qualified')
    require(report['source_commit'] == completion['source_commit'] and
            report['source_tree'] == completion['source_tree'] and
            report['runtime_image'] == runtime_image, 'dependency build identity disagrees with completion')


def verify(binding, artifacts, runtime_image, matrix=None, kernel_build=None):
    binding, artifacts = Path(binding).resolve(), Path(artifacts).resolve()
    completion = read(binding)
    require(completion.get('schema') in ('consolidated-reviewer-completion-v1', 'linux-dependency-recovery-completion-v1') and
            completion.get('status') == 'passed', 'dependency release did not complete successfully')
    require(re.fullmatch(r'sha256:[0-9a-f]{64}', runtime_image) is not None,
            'runtime requires an immutable Docker image ID')
    require(completion['linux_image'] == runtime_image, 'runtime differs from accepted dependency build')
    release_report = binding.parent/'linux-build/linux-release-01/report.json'
    require(sha(release_report) == completion['linux_report_sha256'],
            'Linux build report differs from completed release binding')
    report = read(release_report)
    validate_completion_report(completion, report, runtime_image)
    item = report['reports']['binary_provenance']
    require(item['status'] == 'passed' and item['copy_path'] == 'provenance/report.json',
            'missing accepted binary provenance')
    provenance_path = release_report.parent/item['copy_path']
    require(sha(provenance_path) == item['sha256'] == report['child_reports'][item['copy_path']],
            'binary provenance differs from accepted Linux report')
    provenance = read(provenance_path)
    require(provenance == item['summary'] and provenance['schema'] == 'fresh-linux-binary-provenance-v1'
            and provenance['status'] == 'passed', 'invalid source-to-binary provenance')
    require(provenance['kernel_revision'] == KERNEL_REV and
            provenance['kernel_source_sha256'] == KERNEL_ARCHIVE_SHA, 'wrong upstream kernel identity')
    expected_sources = {(variant, name): (revision, digest)
                        for variant, (revision, core_sha) in VARIANTS.items()
                        for name, digest in {'pinctrl-mcp23s08.c': core_sha, **COMMON}.items()}
    sources = provenance['source_files']
    require(len(sources) == len(expected_sources) and
            {(s['variant'], s['file']) for s in sources} == set(expected_sources),
            'upstream source inventory missing, repeated or unexpected')
    for source in sources:
        revision, digest = expected_sources[source['variant'], source['file']]
        expected_url = f"https://raw.githubusercontent.com/torvalds/linux/{revision}/drivers/pinctrl/{source['file']}"
        require((source['revision'], source['sha256'], source['url']) == (revision, digest, expected_url),
                'wrong upstream driver source: '+source['variant']+'/'+source['file'])
        require(sha(artifacts/'upstream'/source['variant']/source['file']) == digest,
                'supplied upstream source bytes differ: '+source['variant']+'/'+source['file'])
    download = read(artifacts/'kernel-download.json')
    require(download['sha256'] == KERNEL_ARCHIVE_SHA and
            download['url'] == 'https://codeload.github.com/torvalds/linux/tar.gz/'+KERNEL_REV,
            'supplied kernel download metadata differs')
    archive = artifacts/'linux-50bdc4d.tar.gz'
    require(sha(archive) == KERNEL_ARCHIVE_SHA, 'supplied kernel archive differs')
    required_cases = {'build/linux-integration-01/matrix-01/'+v+'-'+c
                      for v in VARIANTS for c in ('none', 'before', 'late')}
    recorded = {c['case']: c for c in provenance['cases']}
    require(len(recorded) == len(provenance['cases']) and required_cases.issubset(recorded),
            'accepted provenance lacks three-driver boot binding')
    kernel_hashes = provenance['kernel_artifacts']
    for name in ('Image', 'config', 'System.map', 'regmap-i2c.ko'):
        require(sha(artifacts/'kernel-artifacts'/name) == kernel_hashes[name],
                'supplied kernel artifact differs from accepted build: '+name)
    drivers = {}
    for variant in VARIANTS:
        names = {p.name for p in (artifacts/'driver-modules'/variant).glob('*.ko')}
        require(names == MODULES, 'driver module inventory differs for '+variant)
        expected = recorded['build/linux-integration-01/matrix-01/'+variant+'-none']['binaries']
        for condition in ('before', 'late'):
            same = recorded['build/linux-integration-01/matrix-01/'+variant+'-'+condition]['binaries']
            require(all(same[k] == expected[k] for k in MODULES | {'regmap-i2c.ko'}),
                    'accepted build associates conflicting binaries with '+variant)
        require(expected['regmap-i2c.ko'] == kernel_hashes['regmap-i2c.ko'], 'regmap binding differs')
        drivers[variant] = {name: sha(artifacts/'driver-modules'/variant/name) for name in sorted(MODULES)}
        require(all(drivers[variant][name] == expected[name] for name in MODULES),
                'supplied driver binary differs from accepted '+variant+' build')
    checked = dict(kernel_sha256=kernel_hashes['Image'], regmap_sha256=kernel_hashes['regmap-i2c.ko'],
                   driver_modules=drivers)
    if kernel_build is not None:
        kernel_build = Path(kernel_build)
        for name, relative in {'Image':'arch/arm64/boot/Image', 'config':'.config',
                               'System.map':'System.map', 'regmap-i2c.ko':'drivers/base/regmap/regmap-i2c.ko'}.items():
            require(sha(kernel_build/relative) == kernel_hashes[name],
                    'kernel build volume differs from accepted dependencies: '+name)
    association = None
    if matrix is not None:
        matrix = Path(matrix).resolve()
        inputs, freeze = read(matrix/'input-binaries.json'), read(matrix/'plan-freeze.json')
        require(all(inputs[k] == value for k, value in checked.items()),
                'executed matrix used dependencies other than the accepted build')
        require(freeze['runtime_image'] == runtime_image, 'executed matrix runtime differs')
        require('input_binaries' in freeze and all(freeze['input_binaries'][k] == value for k, value in checked.items()),
                'executed dependency association disagrees with original freeze')
        association = dict(input_binaries_sha256=sha(matrix/'input-binaries.json'),
                           original_freeze_sha256=sha(matrix/'plan-freeze.json'),
                           stage='post-execution provenance association; original freeze and DUT evidence unchanged')
    return dict(schema='race-window-dependency-association-v1', status='passed',
                checked_at_utc=datetime.now(timezone.utc).isoformat(),
                stage='post-execution' if matrix is not None else 'pre-execution',
                checker_sha256=sha(Path(__file__)), checker_source_sha256=checker_source_manifest(),
                dependency_completion_sha256=sha(binding),
                dependency_release_report_sha256=sha(release_report),
                dependency_binary_provenance_sha256=sha(provenance_path),
                dependency_source_commit=completion['source_commit'], runtime_image=runtime_image,
                dependency_completion_schema=completion['schema'],
                source_acquisition=report.get('source_acquisition', {'mode': 'fresh-downloads'}),
                kernel_revision=KERNEL_REV, kernel_source_sha256=KERNEL_ARCHIVE_SHA,
                source_files=sources, accepted_binary_identities=checked,
                kernel_build_volume_checked=kernel_build is not None, matrix_association=association,
                limits='Checks association with accepted local build provenance and supplied bytes. No new compile proof or external attestation; a post-execution association is not a retroactive freeze.')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--dependency-binding', type=Path, required=True, help='accepted consolidated completion.json')
    parser.add_argument('--artifacts', type=Path, required=True)
    parser.add_argument('--runtime-image', required=True)
    parser.add_argument('--matrix', type=Path, help='associate a saved run without modifying its freeze')
    parser.add_argument('--kernel-build', type=Path, help='read-only kernel build volume path inside runtime')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    require(not args.output.exists(), 'refusing existing dependency report')
    result = verify(args.dependency_binding, args.artifacts, args.runtime_image, args.matrix, args.kernel_build)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(dict(status=result['status'], stage=result['stage'], report=str(args.output))))


if __name__ == '__main__':
    main()
