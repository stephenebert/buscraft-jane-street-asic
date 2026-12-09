#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Package the exact promoted flex-v2 source, fresh reviewer run and retained layout.

No simulation or physical flow is started. Existing raw observations are checked
again, then every exported byte/mode and a restored Git checkout are verified.
Hashes establish integrity and provenance within this packet, not authenticity.
"""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.package_final_release import checked, git, inventory, load, require, safe, save, sha, verify_map
from tools.check_flex_migration_evidence import verify as verify_migration

CHAPTERS = {'architecture', 'host', 'isa', 'timing', 'recipe-engine0', 'recipe-engine1'}
PHYSICAL_SUMMARY = 'results/flexibility_prototype.json'
PHYSICAL_MANIFEST = 'results/flexibility_evidence/manifest.json'
SUMMARY_SHA = 'db5def93da07c81ffc4acb5afb8d17ec801bbb4e3597604e97a4f2ad8c896123'
MANIFEST_SHA = 'd51507f26c15390210ec30518bf549d382f92f80fbb566eed292e0710de7aee7'


def source_snapshot(root=ROOT):
    require(not git('status', '--porcelain', '--untracked-files=all', cwd=root).strip(),
            'Commit all source changes before packaging; source checkout is dirty')
    commit = git('rev-parse', 'HEAD', cwd=root).decode().strip()
    tree = git('rev-parse', 'HEAD^{tree}', cwd=root).decode().strip()
    source = {}
    for record in git('ls-tree', '-rz', 'HEAD', cwd=root).split(b'\0'):
        if not record:
            continue
        description, raw_name = record.split(b'\t', 1)
        mode, kind, oid = description.decode().split()
        name = raw_name.decode(); safe(name)
        require(kind == 'blob' and mode in ('100644', '100755'), 'Unsupported source entry: ' + name)
        data = git('cat-file', 'blob', oid, cwd=root)
        expected = hashlib.sha256(data).hexdigest()
        checked(root, name, expected)
        source[name] = dict(sha256=expected, bytes=len(data), mode=int(mode[-3:], 8))
    require(bool(source), 'Empty source tree')
    return commit, tree, source


def source_hashes(source):
    return {name: row['sha256'] for name, row in source.items()}


def bind_sources(mapping, hashes):
    require(isinstance(mapping, dict) and mapping, 'Missing child source map')
    for name, digest in mapping.items():
        relative = name.removeprefix('/work/')
        safe(relative)
        require(hashes.get(relative) == digest, 'Child source differs from final release: ' + name)


def check_snapshots(directory, report, hashes):
    bind_sources(report['source_hashes'], hashes)
    require(set(report['source_snapshots']) == set(report['source_hashes']), 'Source snapshot inventory differs')
    prefix = '/work/build/reviewer-output/result/' + directory.name + '/'
    for name, snapshot in report['source_snapshots'].items():
        require(snapshot.startswith(prefix), 'Source snapshot outside child evidence')
        checked(directory, snapshot[len(prefix):], report['source_hashes'][name])
    require(report['inputs_unchanged'] is True, 'Child inputs changed')


def xml_passed(path, name):
    cases = list(ET.parse(path).iter('testcase'))
    require(len(cases) == 1 and cases[0].get('name') == name and
            not any(cases[0].find(tag) is not None for tag in ('failure', 'error', 'skipped')),
            'Incomplete or failed cocotb test: ' + str(path))


def audit_architecture(directory, report, hashes):
    from experiments.flexibility.run import trace, decode_uart
    check_snapshots(directory, report, hashes)
    require(report['compiled_from_snapshots'] is True and report['kind'] == 'rtl-digital', 'Wrong architecture run')
    log = checked(directory, 'simulation.log').read_text()
    cases = re.findall(r'^PASS (.+)$', log, re.M)
    result = re.search(r'^RESULT cases=(\d+) assertions=(\d+)$', log, re.M)
    require(result is not None and cases == report['cases'] and len(cases) == report['directed_cases'] == 32 and
            int(result.group(1)) == 32 and int(result.group(2)) == report['public_port_assertions'] == 11610,
            'Architecture public-port observations differ')
    verify_map(directory, report['program_hashes'])
    for name, digest in report['generator_source_hashes'].items():
        prefix = '/work/build/reviewer-output/result/architecture/'
        require(name.startswith(prefix), 'Generator source path differs')
        checked(directory, name[len(prefix):], digest)
    alone, peer = [trace(checked(directory, name)) for name in ('uart_alone.csv', 'uart_peer_activity.csv')]
    require(len(alone) == len(peer) == report['peer_comparison_cycles'] == 16000 and
            [(p >> 4, e >> 4) for p, e in alone] == [(p >> 4, e >> 4) for p, e in peer],
            'Peer UART public-pin traces differ')
    decoded, starts = decode_uart(peer, report['uart_period_core_clocks'])
    require(decoded.decode() == report['decoded_uart'] == 'IRQ READY\r\n' and starts == report['uart_start_cycles'],
            'UART decode differs from retained waveform')


def audit_host_or_isa(directory, report, hashes):
    check_snapshots(directory, report, hashes)
    require(report['executed_from_snapshots'] is True, 'Adapter/ISA did not execute from snapshots')
    checked(directory, directory.name + '.vvp', report['executable_sha256'])
    names = {'unchanged', 'lost_engine_selection', 'swapped_snapshot_nibbles'} if directory.name == 'host' else {'unchanged', 'lost_jpin_target_bit6'}
    require({row['name'] for row in report['runs']} == names and len(report['runs']) == len(names), 'Adapter/ISA control matrix differs')
    for run in report['runs']:
        result = load(checked(directory, run['name'] + '/result.json', run['result_sha256']))
        module = 'host.py' if directory.name == 'host' else 'isa.py'
        key = 'adapter_sha256' if directory.name == 'host' else 'isa_sha256'
        checked(directory, run['name'] + '/' + module, run[key])
        if run['name'] == 'unchanged':
            require(run['returncode'] == 0 and result['status'] == 'pass' and result['cases'] == report['positive_cases'],
                    'Positive adapter/ISA observations differ')
        else:
            require(run['returncode'] != 0 and run['rejected'] is True and result['status'] == 'fail' and
                    result['active_case'] == run['expected_failed_case'], 'Deliberate adapter/ISA defect was not rejected')


def audit_timing(directory, report, hashes):
    from tools.check_program_timing import digest, validate_bundle
    bind_sources(report['source_sha256'], hashes)
    expected_names = {'%s-engine%d-%s' % (protocol, engine, placement)
                      for protocol in ('spi_echo', 'uart_rx') for engine in (0, 1)
                      for placement in ('original-code', 'high-code')}
    require(report['sources_unchanged'] is True and report['hardware_profile'] == 'flex-v2' and
            report['engines'] == [0, 1] and set(report['timing']) == expected_names, 'Timing coverage differs')
    for folder, key in [('isa', 'isa'), ('lost-jpin-bit-control', 'lost_jpin_bit_control')]:
        row = report[key]; place = directory / folder
        verify_map(place, row['artifacts'], ('cases.json', 'metrics.json', 'results.xml', 'simulation.log'))
        predicted, observed = load(place / 'cases.json'), load(place / 'metrics.json')
        require(len(predicted) == len(observed['cases']) == row['cases'] == row['observed_cases'] == 18,
                'Extended ISA case coverage differs')
        equal = all(actual['id'] == expected['id'] and actual['observations'] == expected['expected'] and
                    actual['received'] == expected['received'] for actual, expected in zip(observed['cases'], predicted))
        if key == 'isa':
            xml_passed(place / 'results.xml', 'extended_timing_semantics')
            require(equal and row['passed'] is True and row['returncode'] == 0 and observed['mismatches'] == [],
                    'Extended ISA observations differ')
        else:
            require(not equal and row['rejected'] is True and row['passed'] is False and
                    len(observed['mismatches']) == row['mismatch_count'] > 0, 'Lost address-bit control not detected')
    total = 0
    for name, entry in report['timing'].items():
        place = directory / name / 'replay'; row = entry['replay']
        verify_map(place, row['artifacts'], ('cases.json', 'rtl-metrics.json', 'results.xml', 'simulation.log'))
        bundle, observed = load(place / 'cases.json'), load(place / 'rtl-metrics.json')
        validate_bundle(bundle)
        protocol, engine, placement = name.split('-', 2)
        require(bundle['protocol'] == protocol and bundle['contract']['protocol'] == protocol and
                bundle['contract']['hardware_profile'] == 'flex-v2' and
                bundle['contract']['engine'] == int(engine[-1]), 'Timing circuit or engine differs from chapter name')
        require((bundle['contract']['program'][0] == 0x3040) == (placement == 'high-code'),
                'Timing program placement differs from matrix')
        require(load(directory / name / 'bundle.json') == bundle and digest(bundle) == row['bundle_sha256'], 'Timing prediction bundle differs')
        bind_sources(row['source_sha256'], hashes)
        require(row['passed'] is True and row['returncode'] == 0 and row['sources_unchanged'] is True and
                entry['contract_satisfied'] is True and observed['status'] == 'passed' and observed['mismatches'] == [],
                'Timing replay failed')
        actual = {case['id']: case for case in observed['cases']}
        require(Counter(actual.keys()) == Counter(case['id'] for case in bundle['cases']) and len(actual) == len(observed['cases']) == row['cases'],
                'Timing case identity differs')
        require(all(all(actual[case['id']].get(key) == value for key, value in case['expected'].items()) for case in bundle['cases']),
                'Timing public-pin observations differ from predictions')
        testname = 'uart_timing_witnesses_replay' if bundle['protocol'] == 'uart_rx' else 'spi_timing_witnesses_replay'
        xml_passed(place / 'results.xml', testname)
        total += row['cases']
    require(total == 256, 'Timing replay coverage differs')


def validate_review(run, commit, hashes):
    require(checked(run, 'source-revision.txt').read_text().strip() == commit, 'Run revision differs from release')
    status = dict(line.split('=', 1) for line in checked(run, 'host-status.txt').read_text().splitlines())
    require(status == dict(status='complete', exit_code='0', source_revision=commit), 'Reviewer wrapper incomplete')
    runtime = dict(line.split('=', 1) for line in checked(run, 'host-runtime.txt').read_text().splitlines())
    require(runtime['endpoint'].startswith('unix://') and runtime['platform'] == 'linux/arm64' and
            runtime['fresh_runtime'] in ('0', '1'), 'Unexpected runtime provenance')
    result = run / 'result'; report = load(checked(result, 'report.json'))
    require(load(checked(result, 'source-manifest.json')) == hashes, 'Reviewer source inventory differs from exact release')
    require(report['schema'] == 'flex-reviewer-v1' and report['status'] == 'complete' and report['revision'] == commit and
            report['hardware_profile'] == 'flex-v2' and report['sources_unchanged'] is True,
            'Reviewer did not complete on the exact release')
    require(set(report['chapters']) == CHAPTERS and set(report['commands']) == CHAPTERS, 'Reviewer chapter matrix incomplete')
    verify_map(result, report['artifacts'], ('index.html', 'source-manifest.json', 'runtime-manifest.json', 'physical-binding.json', 'submission-binding.json'))
    require(load(result / 'submission-binding.json') == report['submission_binding'] and
            report['submission_binding']['status'] == 'passed', 'Promoted submission binding differs')
    require(sha(result / 'runtime-manifest.json') == hashes['demo/reviewer/runtime-manifest.json'], 'Runtime recipe changed')
    for name in sorted(CHAPTERS):
        directory = result / name
        child = load(checked(directory, 'report.json', report['chapters'][name]['report_sha256']))
        require(child['status'] == report['chapters'][name]['status'] and child['status'] in ('pass', 'passed'), 'Chapter incomplete: ' + name)
        if name.startswith('recipe-'):
            from experiments.recipe_preflight.reviewer_audit import audit_release
            require(audit_release(directory) == child and child['hardware_profile'] == 'flex-v2' and child['engine'] == int(name[-1]),
                    'Fresh recipe public-port audit differs')
            bind_sources(child['source_sha256'], hashes)
        elif name == 'architecture':
            audit_architecture(directory, child, hashes)
        elif name in ('host', 'isa'):
            audit_host_or_isa(directory, child, hashes)
        else:
            audit_timing(directory, child, hashes)
    image, config, final = [load(checked(run, name))[0] for name in ('container-image.json', 'container-config.json', 'container-final.json')]
    require(image['Id'] == config['Image'] == final['Image'] == report['environment']['image_id'], 'Runtime image mismatch')
    require(final['State']['ExitCode'] == 0 and final['State']['OOMKilled'] is False and final['Id'] == config['Id'], 'Reviewer container failed')
    require(config['HostConfig']['NetworkMode'] == 'none' and config['HostConfig']['ReadonlyRootfs'] is True, 'Isolation missing')
    require(any(m['Destination'] == '/work' and m['RW'] is False for m in config['Mounts']), 'Read-only source mount missing')
    for name in ('container-image.json', 'container-config.json'):
        require((run / name).read_bytes() == checked(result, name).read_bytes(), 'Inner/outer runtime receipts differ')
    require(load(result / 'physical-binding.json') == report['physical_binding'] and report['physical_binding']['rerun'] is False and
            report['physical_binding']['summary_sha256'] == SUMMARY_SHA and report['physical_binding']['manifest_sha256'] == MANIFEST_SHA,
            'Retained physical binding differs')
    return dict(status='passed', chapters=sorted(CHAPTERS), runtime_image=image['Id'],
                fresh_runtime=runtime['fresh_runtime'] == '1', source_commit=commit,
                reviewer_report_sha256=sha(result / 'report.json'), raw_observations_reaudited=True)


def physical_inventory(root, physical_run):
    summary = load(checked(root, PHYSICAL_SUMMARY, SUMMARY_SHA))
    manifest = load(checked(root, PHYSICAL_MANIFEST, MANIFEST_SHA))
    require(len(manifest['files']) == 59, 'Retained physical inventory differs')
    for item in manifest['files']:
        checked(root, item['copy'], item['sha256'])
    qualification = load(root / 'results/flexibility_evidence/flexibility-physical-05/qualification/result.json')
    physical = summary['physical']
    require(physical['full_flow_complete'] is True and physical['official_precheck_complete'] is True and
            qualification['status'] == 'physical_and_official_precheck_passed', 'Incomplete physical qualification')
    expected = {
        'final/gds/tt_um_stephen_ebert_flex.gds': physical['gds_sha256'],
        'final/lef/tt_um_stephen_ebert_flex.lef': physical['lef_sha256'],
        'final/nl/tt_um_stephen_ebert_flex.nl.v': physical['final_export_netlist_sha256'],
        'final/metrics.json': qualification['final_metrics_sha256'],
        '57-openroad-stapostpnr/state_out.json': physical['post_route_state_sha256'],
    }
    for name, digest in expected.items():
        checked(physical_run, name, digest)
    return expected


def validate_source_and_evidence(root):
    from tools.check_flex_submission import verify as verify_submission
    return dict(submission=verify_submission(root), migration=verify_migration(root))


def validate_release_checks(directory, commit, tree, hashes):
    report = load(checked(directory, 'report.json'))
    require(report['schema'] == 'flex-release-checks-v1' and report['status'] == 'passed' and
            report['source_commit'] == commit and report['source_tree'] == tree, 'Release-check source or status differs')
    require(report['source_sha256'] == hashes, 'Release-check source inventory differs from complete release')
    require(report['sources_unchanged'] is True, 'Release-check source changed during execution')
    require(set(report['artifacts']) == set(inventory(directory)) - {'report.json'}, 'Release-check inventory differs')
    verify_map(directory, report['artifacts'])
    rows = report['checks']; names = [row['name'] for row in rows]
    require(len(names) == len(set(names)) and {'official-rtl', 'official-gates', 'promoted-source-binding', 'runtime-preflight'} <= set(names),
            'Required release checks are missing or duplicated')
    for row in rows:
        require(row['returncode'] == 0 and isinstance(row['command'], list) and row['command'], 'Release check failed')
        checked(directory, row['log'], row['log_sha256'])
        require(report['artifacts'].get(row['log']) == row['log_sha256'], 'Release-check log binding differs')
    byname = {row['name']: row for row in rows}
    environment = report['environment']
    image = load(checked(directory, 'image-inspect.json'))[0]
    require(image['Id'] == environment['image_id'] and image['Os'] == 'linux' and image['Architecture'] == 'arm64' and
            environment['execution_network'] == 'none' and environment['source_readonly'] is True and
            environment['endpoint'].startswith('unix://'), 'Release-check runtime binding differs')
    runtime = load(directory / byname['runtime-preflight']['log'])
    require(runtime['runtime_manifest_sha256'] == environment['runtime_manifest_sha256'] == hashes['demo/reviewer/runtime-manifest.json'],
            'Release-check installed runtime recipe differs')
    physical = load(checked(directory, 'physical-binding.json'))
    preflight = load(ROOT / 'results/flexibility_evidence/flexibility-physical-05/preflight.json')
    models = {name.removeprefix('/assets/pdk/'): digest for name, digest in preflight['resolved_file_sha256'].items() if '/verilog/' in name}
    routed = load(ROOT / 'results/flexibility_evidence/flexibility-routed-05/report.json')
    for name, digest in routed['source_hashes'].items():
        if '/pdk/' in name and '/verilog/' in name:
            models[name.split('/pdk/', 1)[1]] = digest
    require(physical == report['physical_binding'] and physical['cell_model_sha256'] == models and
            physical['netlist_sha256'] == load(ROOT / PHYSICAL_SUMMARY)['physical']['final_export_netlist_sha256'],
            'Release-check gate netlist or functional cell models differ from qualification')
    binding = load(directory / byname['promoted-source-binding']['log'])
    require(binding['schema'] == 'flex-submission-binding-v1' and binding['status'] == 'passed' and
            binding['hardware_profile'] == 'flex-v2' and binding['top_module'] == 'tt_um_stephen_ebert_flex' and
            binding['source_config_sha256'] == hashes['src/config.json'] and binding['metadata_sha256'] == hashes['info.yaml'] and
            binding['physical_manifest_sha256'] == MANIFEST_SHA and binding['physical_flow_rerun'] is False,
            'Release-check submission binding differs')
    bind_sources(binding['rtl_sha256'], hashes)
    expected_tests = {'both_engines_reach_upper_half_and_final_word', 'stopped_clock_reset_invalidates_both_programs',
                      'peer_loading_pause_and_fault_do_not_change_running_trace'}
    for kind in ('rtl', 'gates'):
        row = byname['official-' + kind]
        require(row['results_xml'] == kind + '/results.xml' and report['artifacts'].get(row['results_xml']) == row['results_xml_sha256'],
                'Release-check XML binding differs')
        cases = list(ET.parse(checked(directory, row['results_xml'], row['results_xml_sha256'])).iter('testcase'))
        require(len(cases) == 3 and {case.get('name') for case in cases} == expected_tests and
                [case.get('name') for case in cases] == row['tests'] and
                all(case.get('classname') == 'test_flex_submission' for case in cases) and
                not any(case.find(tag) is not None for case in cases for tag in ('failure', 'error', 'skipped')),
                'Release-check raw XML does not pass all three submission tests')
        needed = {'make', '-f', '/work/test/Makefile', 'PROJECT_ROOT=/work',
                  'SIM_BUILD=/checks/' + kind + '/sim_build', 'COCOTB_RESULTS_FILE=/checks/' + kind + '/results.xml',
                  'CMD=/opt/oss-cad-suite/bin/iverilog', 'ICARUS_BIN_DIR=/opt/reviewer/icarus-bin'}
        if kind == 'gates':
            needed |= {'GATES=yes', 'NETLIST=/physical/final/nl/tt_um_stephen_ebert_flex.nl.v', 'PDK_ROOT=/pdk'}
        require(set(row['command']) == needed and len(row['command']) == len(needed), 'Release-check compile command differs')
    return dict(status='passed', report_sha256=sha(directory / 'report.json'), checks=names)


def verify_archive(archive, output):
    """Restore untrusted ZIP paths explicitly; reject traversal, links and extra files."""
    require(not output.exists(), 'Verification output exists; preserved unchanged')
    with zipfile.ZipFile(archive) as zipped:
        names = zipped.namelist()
        require(len(names) == len(set(names)) and 'MANIFEST.json' in names, 'Duplicate or missing ZIP members')
        require(zipped.testzip() is None, 'ZIP CRC failure')
        manifest = json.loads(zipped.read('MANIFEST.json'))
        require(manifest['schema'] == 'flex-release-files-v1', 'Unsupported release manifest')
        expected = manifest['files']
        require(set(names) == set(expected) | {'MANIFEST.json'}, 'ZIP inventory differs')
        for name in names:
            safe(name)
            info = zipped.getinfo(name)
            require(not info.is_dir() and stat.S_IFMT(info.external_attr >> 16) == stat.S_IFREG, 'Nonregular ZIP entry')
            mode = (info.external_attr >> 16) & 0o7777
            require(mode & 0o7000 == 0, 'Unexpected special permission bits')
            data = zipped.read(name)
            if name != 'MANIFEST.json':
                item = expected[name]
                require(dict(sha256=hashlib.sha256(data).hexdigest(), bytes=len(data), mode=mode) == item,
                        'Archived bytes or mode differ: ' + name)
        output.mkdir(parents=True)
        restored = output / 'release'; restored.mkdir()
        for name in names:
            path = restored / name; path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(zipped.read(name)); path.chmod((zipped.getinfo(name).external_attr >> 16) & 0o777)
    source = load(restored / 'SOURCE.json'); commit = source['commit']
    require(manifest['source_commit'] == commit, 'Source and archive revisions differ')
    require(inventory(restored / 'source') == source['files'], 'Reading source snapshot differs')
    clone = output / 'checkout'
    (output / 'bundle-verify.log').write_bytes(git('bundle', 'verify', str(restored / 'source.bundle')))
    (output / 'bundle-clone.log').write_bytes(git('clone', '--no-checkout', str(restored / 'source.bundle'), str(clone)))
    git('config', 'core.hooksPath', '/dev/null', cwd=clone)
    git('remote', 'remove', 'origin', cwd=clone)
    git('checkout', '--detach', commit, cwd=clone)
    actual_commit, tree, files = source_snapshot(clone)
    require(actual_commit == commit and tree == source['tree'] and files == source['files'], 'Restored Git source differs')
    for historical in ('c8b3645', '4c62b91'):
        git('merge-base', '--is-ancestor', historical, 'HEAD', cwd=clone)
    # Execute the restored source's integrity checkers, not the packager's imports.
    checks = {}
    for name in ('check_flex_submission.py', 'check_flex_migration_evidence.py'):
        command = [sys.executable, '-B', str(clone / 'tools' / name)]
        completed = subprocess.run(command, cwd=clone, capture_output=True, text=True)
        (output / (name + '.log')).write_text(completed.stdout + completed.stderr)
        require(completed.returncode == 0, 'Restored source checker failed: ' + name)
        checks[name] = json.loads(completed.stdout)
    physical_inventory(clone, restored / 'physical')
    acceptance = load(restored / 'ACCEPTANCE.json')
    require(acceptance['source_commit'] == commit and acceptance['status'] == 'passed', 'Acceptance revision differs')
    reviewer = validate_review(restored / 'reviewer', commit, source_hashes(files))
    require(reviewer == acceptance['reviewer'], 'Restored raw reviewer audit differs')
    release_checks = validate_release_checks(restored / 'release-checks', commit, tree, source_hashes(files))
    require(release_checks == acceptance['release_checks'], 'Restored release checks differ')
    result = dict(status='passed', source_commit=commit, source_tree=tree, source_files=len(files),
                  archive_members=len(names), every_byte_and_mode_verified=True, crc_passed=True,
                  restored_bundle_clean=True, restored_source_checks=checks, reviewer=reviewer, release_checks=release_checks,
                  scope='Restoration and raw-evidence audit; no simulation, dependency rebuild or physical flow rerun.')
    save(output / 'report.json', result)
    return result


def readme(commit, reviewer):
    freshness = ('The runtime build disabled Docker layer caching.' if reviewer['fresh_runtime'] else
                 'The runtime build reused cached Docker layers. Fresh dependency installation is not established by this release.')
    return f'''# Two-engine protocol emulator: private release

Exact tested source: `{commit}`. Start with [the six-chapter reviewer demo](reviewer/result/index.html).
Two independent engines each provide 128 instruction words and four fixed pins.
The 64-word repaired interrupt trigger runs while the second engine emits a 101-word UART diagnostic.

The six reviewer chapters were freshly executed from a clean checkout of this exact commit.
{freshness} Execution used image `{reviewer['runtime_image']}` in a read-only,
network-disabled Linux ARM64 container. The recipe chapters retain incorrect
firmware and independently inspect public-port traces. `ACCEPTANCE.json` and
the wrapper/child receipts identify what actually ran.

## Reproduce or inspect

Preserve LICENSE, NOTICE and all file-level third-party notices. Python 3.10+,
Bash, Git and local Docker are required for digital reproduction. The tested
host is Apple-silicon macOS; allow 10GB free disk and at least 6GB Docker memory.
Network access is needed when setting up pinned runtime dependencies. No SSH or paid CI is used.

```sh
git clone source.bundle reproduced-source
cd reproduced-source
git checkout --detach {commit}
./demo/submission/flex.sh --output "$PWD/build/flex-review-new"
```

Add `--fresh-runtime` to rebuild runtime dependencies with Docker's build cache
disabled. [Full instructions](source/demo/submission/FLEX-README.md) describe
acceptance and retained evidence. `source/` is a reading copy; use the bundle
clone for commands requiring history. The bundle includes the earlier release.

## Fabrication evidence and limits

`physical/` contains the exact retained GDS, LEF, netlist, final metrics and
extracted timing state. Their digests match the passed local pinned flow and
official 9-check precheck. The promoted `src/flex_*.v` files are byte-identical
to the qualified experiment RTL. This packaging run does not rerun place and
route, static timing or precheck. No SDF or physical hardware execution is claimed.

The compact [physical records](source/results/flexibility_evidence/manifest.json)
and [board/Linux/timing/OCaml migration records](source/results/flexibility_migration.json)
retain their original source identities and dated limitations. They are not
new executions of every adapter on this final commit. The supplied local
physical-flow helper requires its historical source revision and retained
pinned assets; the current GDS workflow is the new-flow entry point. Neither
is a fresh-machine physical toolchain installer. Final carrier/pad limits and real
board measurements remain pending. This is not a foundry-authorized tapeout.

`MANIFEST.json` inventories all other distributed files. The packager restores
the ZIP and Git bundle, checks every byte/mode and reruns source and observation
audits. These hashes establish integrity within the packet, not authenticity.
No publication, competition submission or change to GitHub visibility occurs.
'''


def package(args):
    run, output, physical_run = args.reviewer_run.resolve(), args.output.resolve(), args.physical_run.resolve()
    require(not output.exists(), 'Output exists; preserved unchanged')
    commit, tree, sources = source_snapshot()
    require(not output.is_relative_to(run) and not output.is_relative_to(physical_run), 'Output must not lie inside input evidence')
    hashes = source_hashes(sources)
    checks = validate_source_and_evidence(ROOT)
    reviewer = validate_review(run, commit, hashes)
    release_checks = validate_release_checks(args.release_checks.resolve(), commit, tree, hashes)
    physical = physical_inventory(ROOT, physical_run)
    run_files = {}
    for child in sorted(run.iterdir()):
        if child.name == 'source':
            continue
        require(not child.is_symlink(), 'Run symlink excluded')
        if child.is_dir():
            run_files.update({child.name + '/' + name: item for name, item in inventory(child).items()})
        else:
            require(child.is_file(), 'Nonregular run evidence')
            run_files[child.name] = dict(sha256=sha(child), bytes=child.stat().st_size, mode=child.stat().st_mode & 0o777)
    output.mkdir(parents=True); stage = output / 'release'; stage.mkdir()
    for name, item in sources.items():
        destination = stage / 'source' / name; destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(checked(ROOT, name, item['sha256']), destination); destination.chmod(item['mode'])
    save(stage / 'SOURCE.json', dict(commit=commit, tree=tree, files=sources))
    git('bundle', 'create', str(stage / 'source.bundle'), 'HEAD')
    for name in ('LICENSE', 'NOTICE'):
        shutil.copyfile(stage / 'source' / name, stage / name)
    for name, item in run_files.items():
        destination = stage / 'reviewer' / name; destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(checked(run, name, item['sha256']), destination); destination.chmod(item['mode'])
        require(sha(destination) == item['sha256'], 'Run changed during copy')
    for name, digest in physical.items():
        destination = stage / 'physical' / name; destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(checked(physical_run, name, digest), destination)
        require(sha(destination) == digest, 'Physical export changed during copy')
    shutil.copytree(args.release_checks.resolve(), stage / 'release-checks')
    require(validate_release_checks(stage / 'release-checks', commit, tree, hashes) == release_checks, 'Release checks changed during copy')
    save(stage / 'ACCEPTANCE.json', dict(schema='flex-release-acceptance-v1', status='passed', source_commit=commit,
        reviewer=reviewer, source_checks=checks, release_checks=release_checks, retained_physical=physical, physical_flow_rerun=False,
        silicon_tested=False, published=False, submitted=False))
    (stage / 'README.md').write_text(readme(commit, reviewer))
    save(stage / 'MANIFEST.json', dict(schema='flex-release-files-v1', source_commit=commit, files=inventory(stage)))
    archive = output / ('protocol-emulator-flex-v2-' + commit[:12] + '.zip')
    with zipfile.ZipFile(archive, 'x', zipfile.ZIP_DEFLATED, compresslevel=6) as zipped:
        for path in sorted(stage.rglob('*')):
            if path.is_file():
                zipped.write(path, path.relative_to(stage).as_posix())
    restored = verify_archive(archive, output / 'restoration')
    require(source_snapshot() == (commit, tree, sources), 'Source changed during packaging')
    receipt = dict(schema='flex-release-package-v1', status='passed', source_commit=commit, source_tree=tree,
        source_files=len(sources), reviewer=reviewer, release_checks=release_checks, physical_flow_rerun=False, silicon_tested=False,
        archive=dict(file=archive.name, sha256=sha(archive), bytes=archive.stat().st_size,
                     members=restored['archive_members'], every_byte_and_mode_verified=True, crc_passed=True),
        restored_bundle_clean=True, restored_sources_verified=restored['source_files'], published=False, submitted=False)
    save(output / 'report.json', receipt)
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reviewer-run', type=Path)
    parser.add_argument('--physical-run', type=Path)
    parser.add_argument('--release-checks', type=Path)
    parser.add_argument('--verify-archive', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.verify_archive:
        require(not args.reviewer_run and not args.physical_run and not args.release_checks, 'Choose packaging or archive verification')
        result = verify_archive(args.verify_archive.resolve(), args.output.resolve())
    else:
        require(args.reviewer_run and args.physical_run and args.release_checks,
                'Packaging requires --reviewer-run, --physical-run and --release-checks')
        result = package(args)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
