#!/usr/bin/env python3
"""Package an accepted fresh-runtime reviewer run and matching physical evidence.

Read committed source, refuse replacements, verify every archived byte and clone
full local history. No publication, remote compute or experiment execution.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
ENV = dict(os.environ, GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
           GIT_NO_REPLACE_OBJECTS='1')
DEMOS = {'trigger_repair', 'witness_reduction', 'mcp23017_autonomous',
         'mcp23017', 'eeprom', 'spi', 'uart', 'recipe_preflight', 'repair_routed'}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def git(*args, cwd=ROOT):
    return subprocess.check_output(['git', '-c', 'core.hooksPath=/dev/null',
                                   *args], cwd=cwd, env=ENV, stderr=subprocess.STDOUT)


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def save(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + '\n')


def load(path):
    return json.loads(path.read_text())


def safe(name):
    p = PurePosixPath(name)
    require(name and str(p) == name and not p.is_absolute() and '..' not in p.parts
            and '\\' not in name and '\0' not in name,
            'Unsafe member: ' + name)
    return p


def inventory(base):
    result = {}
    for p in sorted(base.rglob('*')):
        require(not p.is_symlink(), 'Symlink excluded: ' + str(p))
        if p.is_dir():
            continue
        require(p.is_file(), 'Nonregular evidence: ' + str(p))
        name = p.relative_to(base).as_posix()
        safe(name)
        result[name] = dict(sha256=sha(p), bytes=p.stat().st_size,
                            mode=p.stat().st_mode & 0o777)
    return result


def checked(base, name, digest=None):
    relative = safe(name)
    path = base / str(relative)
    require(all(not (base / str(PurePosixPath(*relative.parts[:i]))).is_symlink()
                for i in range(1, len(relative.parts) + 1)), 'Symlink evidence: ' + name)
    require(path.is_file() and path.resolve().is_relative_to(base.resolve()),
            'Missing or escaping evidence: ' + name)
    if digest is not None:
        require(sha(path) == digest, 'Evidence digest mismatch: ' + name)
    return path


def verify_map(base, mapping, required=()):
    require(isinstance(mapping, dict) and bool(mapping), 'Empty artifact map: ' + str(base))
    require(set(required) <= set(mapping), 'Required source/notice artifacts missing: ' + str(base))
    for name, digest in mapping.items():
        checked(base, name, digest)


def verify_sources(mapping, source_hashes, snapshot=None):
    require(isinstance(mapping, dict) and bool(mapping), 'Missing child source identity')
    for name, digest in mapping.items():
        require(source_hashes.get(name) == digest, 'Child source differs from release: ' + name)
        if snapshot is not None:
            checked(snapshot, name, digest)


def handler_members(prefix='native/'):
    return {prefix + variant + '/' + name
            for variant in ('old', 'race_fix', 'complete_fix')
            for name in ('source.c', 'handler.inc', 'shim.c', 'LICENSE.GPL-2.0',
                         'NOTICE.txt', 'compile.log', 'handler')}


def independent_chapter(kind, directory):
    if kind == 'recipe_preflight':
        from experiments.recipe_preflight.reviewer_audit import audit_release
        return audit_release(directory)
    if kind == 'repair_routed':
        from experiments.repair_routed.audit import audit
        return audit(directory)
    raise ValueError('Unknown chapter: ' + kind)


def independent_walkthrough(directory, mcp):
    from demo.judge_walkthrough.build_page import audit
    return audit(directory, mcp)


def validate_added_children(result, demos, source_hashes):
    for key, folder, schema in (
        ('recipe_preflight', 'recipe-preflight', 'recipe-preflight-reviewer-v1'),
        ('repair_routed', 'repair-routed', 'repair-routed-independent-audit-v1')):
        directory = result / folder
        child = load(checked(directory, 'report.json'))
        require(child == demos[key] and child['schema'] == schema and child['status'] == 'passed',
                'Release child report differs: ' + key)
        verify_sources(child['source_sha256'], source_hashes, directory / 'source')
        required = {'index.html', 'source-manifest.json'}
        excluded = {'report.json'}
        if key == 'recipe_preflight':
            require((child['qualified_recipes'], child['adaptation_recipes'], child['negative_controls_rejected'],
                     child['external_candidate_qualified'], child['simulated_cases']) == (5, 4, 2, True, 960),
                    'Recipe matrix changed')
            required |= {'audit.json', 'viewer.json', 'requests.json', 'launches.json',
                         'runtime-binding.json', 'container-config.json', 'image.json', 'runtime.json',
                         'controls/original_short_read.hex', 'controls/wrong_pointer.hex'}
        else:
            require((child['cases_executed'], child['repaired_routed_passed'], child['negative_control_rejected'],
                     child['rtl_routed_traces_identical']) == (480, 120, 24, True), 'Routed repair matrix changed')
            binding = child['physical_binding']
            require(binding['sdf_annotated'] is False and binding['clock_period_ns'] == 50 and
                    binding['physical_audit_status'] == 'passed', 'Routed replay scope changed')
            for name, digest in binding['physical_sha256'].items():
                require(source_hashes.get('experiments/repair_routed/physical_inputs/' + name) == digest,
                        'Routed circuit/model differs from committed source: ' + name)
                checked(directory, 'physical/' + name, digest)
            required |= {'physical-binding.json', 'physical/netlist.v', 'physical/LICENSE-IHP',
                         'repaired-firmware.json', 'original_control-firmware.json'}
            excluded |= {variant + '-' + implementation + '/simulation.vvp'
                         for variant in ('repaired', 'original_control') for implementation in ('rtl', 'routed')}
            if (directory / 'independent-audit.json').exists():
                require(load(checked(directory, 'independent-audit.json')) == child,
                        'Optional routed re-audit differs from release report')
                excluded.add('independent-audit.json')
        verify_map(directory, child['artifact_sha256'], required)
        require(set(inventory(directory)) - excluded == set(child['artifact_sha256']),
                'Release child inventory differs: ' + key)
        require(independent_chapter(key, directory) == child,
                'New chapter differs from fresh independent audit: ' + key)


def validate_walkthrough(result, summary, source_hashes):
    directory = result / 'walkthrough'
    receipt = load(checked(directory, 'receipt.json'))
    require(receipt == summary and receipt['schema'] == 'judge-walkthrough-receipt-v1' and
            receipt['status'] == 'generated_from_validated_evidence' and
            (receipt['duration_seconds'], receipt['cases'], receipt['acceptance_checks']) == (108, 17, 469),
            'Walkthrough receipt or coverage changed')
    verify_sources(receipt['source_sha256'], source_hashes)
    verify_sources(receipt['experiment_source_sha256'], source_hashes)
    require(source_hashes.get('demo/mcp23017-effect/build_page.py') == receipt['validator_sha256'],
            'Walkthrough validator differs from release source')
    checked(result, 'mcp23017/report.json', receipt['report_sha256'])
    checked(result, 'mcp23017-audit/audit.json', receipt['audit_sha256'])
    require(receipt['experiment_source_sha256'] == load(result / 'mcp23017/report.json')['input_sha256'],
            'Walkthrough experiment source binding differs')
    verify_map(directory, receipt['artifact_sha256'], ('index.html', 'evidence.json', 'captions.vtt'))
    require(set(inventory(directory)) - {'receipt.json'} == set(receipt['artifact_sha256']),
            'Walkthrough artifact inventory differs')
    require(independent_walkthrough(directory, result / 'mcp23017') == receipt,
            'Walkthrough differs from independently reconstructed evidence')


def validate_children(result, demos, source_hashes):
    """Check saved audit bindings without running simulators or rewriting evidence."""
    for key, folder, schema in (
        ('trigger_repair', 'trigger-repair', 'release-trigger-repair-v1'),
        ('witness_reduction', 'witness-reduction', 'release-witness-reduction-v1')):
        directory, summary = result / folder, demos[key]
        child = load(checked(directory, 'report.json'))
        require(child == summary and child['schema'] == schema and child['status'] == 'passed',
                'Release child report differs: ' + key)
        verify_sources(child['source_sha256'], source_hashes)
        required = {'index.html'}
        if key == 'trigger_repair':
            required |= handler_members('native/native/')
            required |= {stage + '/audit.json' for stage in ('qualification', 'lifetime', 'native')}
            require((child['qualification_cases'], child['lifetime_cases'], child['native_cases'],
                     child['firmware_words']) == (112, 24, 84, 64), 'Repair coverage changed')
        else:
            require(set(child['algorithms']) == {'ordinary', 'event_priority'}, 'Reducer coverage changed')
            for name, audit in child['algorithms'].items():
                require(audit['status'] == 'accepted' and audit['one_minimal'] is True
                        and audit['initial_size']['clocked_bits'] == 81
                        and audit['final_size']['clocked_bits'] == 45,
                        'Reduction result changed: ' + name)
        verify_map(directory, child['artifact_sha256'], required)
        require(set(inventory(directory)) - {'report.json'} == set(child['artifact_sha256']),
                'Release child inventory differs: ' + key)

    validate_added_children(result, demos, source_hashes)

    directory, summary = result / 'mcp23017-autonomous', demos['mcp23017_autonomous']
    audit = load(checked(directory, 'audit.json', summary['audit_sha256']))
    require(audit['passed'] is True and audit['pin_and_native_gate_passed'] is True
            and audit['cases'] == summary['cases'] == 36
            and audit['artifacts'] == summary['artifact_sha256'], 'Autonomous audit differs')
    verify_sources(summary['source_sha256'], source_hashes, directory / 'source')
    require(load(checked(directory, 'source-manifest.json')) == summary['source_sha256'],
            'Autonomous source manifests differ')
    verify_map(directory, summary['artifact_sha256'], handler_members())
    checked(directory, 'index.html', summary['viewer_sha256'])

    for key in ('eeprom', 'mcp23017', 'spi', 'uart'):
        directory, summary = result / key, demos[key]
        child = load(checked(directory, 'report.json', summary['report_sha256']))
        require(child['status'] == ('complete' if key in ('spi', 'uart') else 'passed'),
                'Legacy child did not pass: ' + key)
        verify_map(directory, child['artifacts'])
        if key in ('spi', 'uart'):
            require(child['source_hashes'] == child['source_hashes_after_run'], 'Child source changed: ' + key)
            verify_sources(child['source_hashes'], source_hashes)
            verify_map(directory, child['child_reports'])
            continue
        verify_map(directory, summary['audit']['supplemental_sha256'], ('index.html', 'firmware.json'))
        if key == 'eeprom':
            verify_sources(child['source_sha256'], source_hashes)
            required = {'drivers/LICENSE.Apache-2.0', 'drivers/ATTRIBUTION.txt',
                        'drivers/at24_driver_shim.c', 'drivers/manifest.json'}
            required |= {'drivers/' + variant + '/' + name for variant in ('old', 'fixed')
                         for name in ('eeprom_at2x.c', 'at24_driver_extracted.inc', 'at24-driver')}
            verify_map(directory, child['artifacts'], required)
            for name in ('native-source-audit.json', 'trace-audit.json'):
                receipt = load(checked(directory, name, summary['audit']['supplemental_sha256'][name]))
                require(receipt['report_sha256'] == summary['report_sha256'], 'EEPROM audit report binding differs')
        else:
            verify_sources(child['input_sha256'], source_hashes, directory / 'source')
            require(child['artifacts'] == summary['audit']['original_artifact_manifest'],
                    'Interrupt-effect artifact maps differ')
            required = {'native/' + name for name in ('manifest.json', 'LICENSE.GPL-2.0',
                'ATTRIBUTION.txt', 'shim.c', 'launcher.py', 'native_debugfs',
                'declarations.inc', 'regmap.inc', 'debugfs.inc', 'driver.inc')}
            upstream = load(checked(result, 'runtime-manifest.json'))['mcp23017_sources']['files']
            required |= {'native/upstream/' + name for name in upstream if name != 'LICENSE.GPL-2.0'}
            verify_map(directory, child['artifacts'], required)
            audit_directory = result / 'mcp23017-audit'
            checked(audit_directory, 'audit.json', summary['audit']['audit_sha256'])
            verify_map(audit_directory, summary['audit']['mutation_artifact_sha256'])


def validate_run(run, commit, source_hashes):
    require((run/'source-revision.txt').read_text().strip() == commit, 'Run revision mismatch')
    status = dict(line.split('=', 1) for line in (run/'host-status.txt').read_text().splitlines())
    require(status == dict(status='complete', exit_code='0', source_revision=commit),
            'Wrapper did not complete successfully')
    require('fresh_runtime=1' in (run/'host-runtime.txt').read_text().splitlines(),
            'Run must use --fresh-runtime')
    require(load(run/'result/source-manifest.json') == source_hashes,
            'Reviewer source inventory differs from committed source')
    report = load(run/'result/report.json')
    require(report['schema'] == 'protocol-reviewer-v7' and report['status'] == 'complete'
            and report['revision'] == commit and report['sources_unchanged'] is True,
            'Incomplete exact-source reviewer report')
    require(set(report['demos']) == DEMOS, 'Nine expected demonstrations required')
    verify_map(run/'result', report['artifacts'], ('index.html', 'source-manifest.json',
        'runtime-manifest.json', 'current-physical-binding.json', 'current-physical-evidence.json'))
    require(sha(run/'result/runtime-manifest.json') == source_hashes['demo/reviewer/runtime-manifest.json'],
            'Runtime manifest differs from committed source')
    validate_children(run/'result', report['demos'], source_hashes)
    validate_walkthrough(run/'result', report['walkthrough'], source_hashes)
    binding = load(run/'result/current-physical-binding.json')
    require(binding['schema'] == 'release-physical-input-binding-v1'
            and binding['status'] == 'matched' and binding['current_revision'] == commit,
            'Current physical binding missing')
    historical = load(checked(run/'result', 'current-physical-evidence.json', binding['record_sha256']))
    require(binding['record_sha256'] == source_hashes['results/hosted_ci_retry_20261001.json'],
            'Physical evidence differs from committed record')
    physical = historical['physical_audit']['results']
    require(physical['status'] == 'passed' and binding['physical_flow_rerun'] is False
            and binding['tested_commit'] == physical['tested_commit']
            and binding['run_url'] == physical['run_url'], 'Historical physical identity mismatch')
    require(binding['inputs'] and binding['inputs'] == [dict(path=row['path'], sha256=row['tested_sha256'],
            matches_tested_input=True) for row in physical['inputs']], 'Physical input inventory mismatch')
    for row in binding['inputs']:
        require(source_hashes[row['path']] == row['sha256'] and row['matches_tested_input'] is True,
                'Physical input mismatch')
    require(report['current_physical_binding'] == binding, 'Physical report mismatch')
    image = load(run/'container-image.json')[0]
    config = load(run/'container-config.json')[0]
    require(image['Id'] == config['Image'] == report['environment']['image_id'], 'Executed image mismatch')
    for name in ('container-image.json', 'container-config.json'):
        require((run/name).read_bytes() == checked(run/'result', name).read_bytes(),
                'Outer and audited runtime receipts differ: ' + name)
    require(config['HostConfig']['NetworkMode'] == 'none'
            and config['HostConfig']['ReadonlyRootfs'] is True, 'Container isolation missing')
    return report, image['Id']


def readme(commit, branch, image, supplement):
    return f'''# Protocol emulator ASIC: verified private release

Exact source: `{commit}`. The accepted run rebuilt pinned dependencies with
Docker build caching disabled, then executed all nine demonstrations from a
clean full-history checkout in a read-only, network-disabled Linux ARM64 container.
Runtime image: `{image}`. This handoff is local and private.

Start with [the 108-second MCP23017 walkthrough](reviewer/result/walkthrough/index.html).
It explains a concrete problem: identical reply bytes can have different interrupt
effects. The host compares models and holds the transaction; firmware applies the
chosen wire behavior. Authentic isolated driver functions demonstrate the old
failure and upstream correction. A capable ordinary callback matches those outcomes.

[The recipe checker](reviewer/result/recipe-preflight/index.html) checks newly
configured triggers and exact external instruction files through 960 fresh RTL
histories. Five compiled recipes and one corrected external image qualify; the
known short-read defect and deliberate stale-register control are rejected.
[The current 64-word routed replay](reviewer/result/repair-routed/index.html)
executes both corrected and original programs on behavioral RTL and the existing
audited routed circuit. All 120 repaired routed histories pass; all 240 paired
RTL/routed traces match, including the retained original defect. This is functional
cell-model simulation without SDF delay annotation.

The corrected 64-word MCP trigger also passes 112 qualification, 24 lifetime and
84 native-handler cases. The known-failure reducer checks both search orders and
retains its limitations. See [all nine demonstrations](reviewer/result/index.html),
[the complete report](reviewer/result/report.json) and [wrapper completion](reviewer/host-status.txt)
for exact counts and provenance. The walkthrough presents existing recorded
results; it is not a tenth experiment or a physical video.

## Reproduce

Git, Bash and local Docker are prerequisites. The tested route is Apple-silicon
macOS with a Linux ARM64 runtime. Fresh setup requires internet access to the
pinned public dependencies; execution then runs offline. No cached simulator
image, old build directory or GitHub checkout is needed.

```sh
git clone --branch {branch} source.bundle reviewer-source
cd reviewer-source
git checkout --detach {commit}
./demo/reviewer/run.sh --fresh-runtime
```

`source/` is a byte-exact reading mirror of committed files. It lacks Git history;
run the command from the bundle clone. The bundle contains the historical
experiment declarations needed for replay. [Setup documentation](source/demo/reviewer/README.md)
and [acceptance contract](source/docs/archive/reviews/final-release-review.md) describe scope.

## Physical evidence and limits

[Current input binding](reviewer/result/current-physical-binding.json) checks all
recorded October hosted-flow inputs against this release. The matching physical
evidence companion is `physical/{supplement}`; it retains its own tested source
identity, routed views, prior functional replay, notices and limitations.
The physical flow was not rerun. The new 64-word firmware is now functionally
replayed on the matching routed netlist with preserved cell models. No SDF timing,
analog behavior, boards or manufactured silicon were measured.

This consolidates a practical application and reproducible digital evidence.
The reducer uses established techniques on a known fault; it does not establish
a novel algorithm, general superiority, unique capability or selection odds.

## Integrity and attribution

`MANIFEST.json` records every other file's SHA-256, size and mode. The external
packaging receipt identifies this ZIP and verifies every archived byte, CRC,
Git bundle, restored commit and source inventory. Native executable evidence
retains full upstream source, unchanged excerpts, shims and applicable licenses.
Preserve [LICENSE](LICENSE), [NOTICE](NOTICE), nested notices and
[the third-party inventory](source/docs/third-party-materials.md).
Toolchain binaries, Docker images, PDK caches and unrelated working files are
not distributed. Publication and competition submission remain separate steps.
'''


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--reviewer-run', type=Path, required=True)
    ap.add_argument('--physical-supplement', type=Path, required=True)
    ap.add_argument('--output', type=Path, required=True)
    args = ap.parse_args()
    run, physical, output = (p.resolve() for p in
                            (args.reviewer_run, args.physical_supplement, args.output))
    require(not output.exists(), 'Output already exists; preserved unchanged')
    require(not git('status', '--porcelain', '--untracked-files=all').strip(), 'Source checkout must be clean')
    commit = git('rev-parse', 'HEAD').decode().strip()
    branch = git('symbolic-ref', '--short', 'HEAD').decode().strip()
    source = {}
    for row in git('ls-tree', '-r', '-z', commit).split(b'\0'):
        if not row:
            continue
        metadata, name = row.split(b'\t', 1)
        mode, kind, oid = metadata.decode().split()
        name = name.decode()
        safe(name)
        require(kind == 'blob' and mode in ('100644', '100755'), 'Unsupported source entry')
        data = git('cat-file', 'blob', oid)
        source[name] = (data, int(mode[-3:], 8))
    hashes = {name: hashlib.sha256(data).hexdigest() for name, (data, _) in source.items()}
    report, image = validate_run(run, commit, hashes)
    supplement = load(ROOT/'results/presilicon_supplement_package.json')['archive']
    require(sha(physical) == supplement['sha256'] and physical.stat().st_size == supplement['bytes'],
            'Physical companion differs from its historical record')
    # Inventory first, before creating output; never recursively copy source/.git.
    run_files = {}
    for child in sorted(run.iterdir()):
        if child.name == 'source':
            continue
        require(not child.is_symlink(), 'Run symlink excluded')
        if child.is_dir():
            for name, info in inventory(child).items():
                run_files[child.name+'/'+name] = info
        else:
            require(child.is_file(), 'Nonregular run entry')
            run_files[child.name] = dict(sha256=sha(child), bytes=child.stat().st_size,
                                       mode=child.stat().st_mode & 0o777)
    output.mkdir(parents=True, exist_ok=False)
    stage = output/'release'
    stage.mkdir()
    for name, (data, mode) in source.items():
        p = stage/'source'/name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        p.chmod(mode)
    save(stage/'SOURCE.json', dict(commit=commit, tree=git('rev-parse', 'HEAD^{tree}').decode().strip(), files=hashes))
    for name in ('LICENSE', 'NOTICE'):
        shutil.copyfile(stage/'source'/name, stage/name)
    git('bundle', 'create', str(stage/'source.bundle'), 'refs/heads/'+branch)
    (output/'bundle-verify.txt').write_bytes(git('bundle', 'verify', str(stage/'source.bundle')))
    for name, info in run_files.items():
        p = stage/'reviewer'/name
        p.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(run/name, p)
        p.chmod(info['mode'])
        require(sha(p) == info['sha256'], 'Run evidence changed during packaging')
    (stage/'physical').mkdir()
    shutil.copyfile(physical, stage/'physical'/physical.name)
    require(sha(stage/'physical'/physical.name) == supplement['sha256'], 'Physical copy mismatch')
    (stage/'README.md').write_text(readme(commit, branch, image, physical.name))
    manifest = inventory(stage)
    save(stage/'MANIFEST.json', dict(schema='final-release-files-v1', source_commit=commit, files=manifest))
    archive_path = output/f'protocol-emulator-final-release-{commit[:12]}.zip'
    with zipfile.ZipFile(archive_path, 'x', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in sorted(stage.rglob('*')):
            if p.is_file():
                z.write(p, p.relative_to(stage).as_posix())
    expected = inventory(stage)
    with zipfile.ZipFile(archive_path) as z:
        require(len(z.namelist()) == len(set(z.namelist())) == len(expected), 'ZIP member count mismatch')
        require(z.testzip() is None, 'ZIP CRC failure')
        for name, info in expected.items():
            safe(name)
            data = z.read(name)
            require(hashlib.sha256(data).hexdigest() == info['sha256'] and len(data) == info['bytes'],
                    'ZIP bytes mismatch: '+name)
            require((z.getinfo(name).external_attr >> 16) & 0o777 == info['mode'], 'ZIP mode mismatch')
    clone = output/'bundle-checkout'
    (output/'bundle-clone.log').write_bytes(git('clone', '--branch', branch, str(stage/'source.bundle'), str(clone)))
    git('config', 'core.hooksPath', '/dev/null', cwd=clone)
    git('remote', 'remove', 'origin', cwd=clone)
    require(git('rev-parse', 'HEAD', cwd=clone).decode().strip() == commit, 'Bundle checkout revision differs')
    require(not git('status', '--porcelain', '--untracked-files=all', cwd=clone).strip(), 'Bundle clone dirty')
    for name, digest in hashes.items():
        require(sha(clone/name) == digest, 'Bundle checkout bytes mismatch: '+name)
    for historical in ('c8b3645', '4c62b91'):
        git('merge-base', '--is-ancestor', historical, 'HEAD', cwd=clone)
    receipt = dict(schema='final-release-package-v2', status='passed', source_commit=commit,
                   source_tree=git('rev-parse', 'HEAD^{tree}').decode().strip(), source_files=len(source),
                   source_bundle_sha256=sha(stage/'source.bundle'), reviewer_report_sha256=sha(run/'result/report.json'),
                   runtime_manifest_sha256=sha(run/'result/runtime-manifest.json'), runtime_image=image,
                   fresh_runtime=True, demonstrations=sorted(report['demos']),
                   walkthrough_receipt_sha256=sha(run/'result/walkthrough/receipt.json'),
                   reviewer_files=len(run_files), physical_companion_sha256=supplement['sha256'],
                   archive=dict(file=archive_path.name, sha256=sha(archive_path), bytes=archive_path.stat().st_size,
                                members=len(expected), every_byte_and_mode_verified=True, crc_passed=True),
                   restored_bundle_clean=True, restored_sources_verified=len(hashes),
                   published=False, submitted=False, physical_flow_rerun=False)
    save(output/'report.json', receipt)
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    main()
