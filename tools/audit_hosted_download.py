#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Recheck downloaded hosted evidence offline, without rerunning the build.

Example (run.json, jobs.json and logs/ are beside downloads/):
  python3 tools/audit_hosted_download.py --downloads build/hosted/downloads \
      --extracted build/hosted/extracted --extract --output build/hosted/audit.json

Omit --extract to check an existing extraction. Archive extraction accepts only
regular files with safe, unique paths and never overwrites existing files.
"""
import argparse
import difflib
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys
import tarfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.check_hosted_workspace import CORNERS, GATE_TESTS, PDK_REVISION, xml_cases
from tools.check_physical_reports import check_reports, CORNER_NONNEGATIVE_SLACKS
from tools.check_routing_evidence import CHECKS
from tools.check_routing_submission import RTL, TOP
from tools.prepare_hosted_actions import ACTION_REVISION, SOURCE_HASHES, SOURCES, transform

EXPECTED_SHA = '5e537ad857f2fd96554e14f0e3de3108ee21ecc8'
EXPECTED_TREE = 'b529b70a0046453d8d9b03f93b4c7af58ea2d61f'
EXPECTED_RUN = 38198023828
TOOLS_REVISION = 'f6bf5c587fba4a4a8abd4c0a03234fccfbf6e61e'
REPOSITORY = 'stephenebert/protocol-emulator-submission'
RUNNER_ROOT = PurePosixPath('/home/runner/work/protocol-emulator-submission/protocol-emulator-submission')
RECEIPT_PATH = 'build/hosted-evidence/run-receipt.json'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def relative_name(name):
    path = PurePosixPath(name)
    require(name and not path.is_absolute() and '..' not in path.parts and '\\' not in name
            and path.as_posix() == name and name != '.', 'Unsafe/noncanonical path: ' + name)
    return path


def contained(root, name):
    relative = relative_name(name)
    path = root
    for part in relative.parts:
        path = path / part
        require(not path.is_symlink(), 'Linked input: ' + str(path))
    require(path.resolve().is_relative_to(root.resolve()), 'Input outside root: ' + name)
    return path


def regular(path):
    require(path.is_file() and not path.is_symlink(), 'Missing/linked input: ' + str(path))
    return path


def sha(path):
    result = hashlib.sha256()
    with regular(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def read(path):
    def unique_pairs(pairs):
        value = {}
        for key, item in pairs:
            require(key not in value, 'Duplicate JSON key: ' + key)
            value[key] = item
        return value
    return json.loads(regular(path).read_text(), object_pairs_hook=unique_pairs)


def check_record(root, name, record):
    path = regular(contained(root, name))
    require(path.stat().st_size == record['bytes'] and sha(path) == record['sha256'],
            'File bytes differ: ' + name)


def archive_files(downloads, extracted, extract):
    checksums = {}
    for line in regular(downloads / 'SHA256SUMS').read_text().splitlines():
        match = re.fullmatch(r'([0-9a-f]{64})  (hosted-evidence.tar.gz|run-receipt.json)', line)
        require(match and match[2] not in checksums, 'Unexpected/duplicate checksum entry')
        checksums[match[2]] = match[1]
    require(set(checksums) == {'hosted-evidence.tar.gz', 'run-receipt.json'}, 'Missing transport checksum')
    for name, expected in checksums.items():
        require(sha(downloads / name) == expected, 'Download checksum differs: ' + name)
    receipt = read(downloads / 'run-receipt.json')
    expected = dict(receipt['files'])
    expected[RECEIPT_PATH] = {'bytes': (downloads / 'run-receipt.json').stat().st_size,
                              'sha256': checksums['run-receipt.json']}
    for name in expected:
        relative_name(name)
    if extract:
        require(not extracted.exists() or (extracted.is_dir() and not any(extracted.iterdir())),
                'Extraction requires a missing or empty destination')
        extracted.mkdir(parents=True, exist_ok=True)
    require(extracted.is_dir() and not extracted.is_symlink(), 'Missing/linked extraction directory')
    seen = set()
    with tarfile.open(downloads / 'hosted-evidence.tar.gz', 'r:gz') as archive:
        for member in archive:
            name = member.name
            relative_name(name)
            require(member.isfile() and name not in seen and name in expected,
                    'Unexpected, linked or duplicate archive member: ' + name)
            seen.add(name)
            require(member.size == expected[name]['bytes'], 'Archive member size differs: ' + name)
            target = contained(extracted, name)
            if extract:
                target.parent.mkdir(parents=True, exist_ok=True)
            output = target.open('xb') if extract else None
            digest = hashlib.sha256()
            try:
                with archive.extractfile(member) as stream:
                    for block in iter(lambda: stream.read(1024 * 1024), b''):
                        digest.update(block)
                        if output:
                            output.write(block)
            finally:
                if output:
                    output.close()
            require(digest.hexdigest() == expected[name]['sha256'], 'Archive member hash differs: ' + name)
            check_record(extracted, name, expected[name])
    require(seen == set(expected), 'Archive members differ from receipt inventory')
    all_paths = list(extracted.rglob('*'))
    require(not any(path.is_symlink() for path in all_paths), 'Extraction contains a symlink')
    require({str(path.relative_to(extracted)) for path in all_paths if path.is_file()} == seen,
            'Extraction has missing or additional files')
    return receipt, {'sha256': checksums, 'manifest_files': len(receipt['files']),
                     'archive_files': len(seen), 'extracted_now': extract}


def git_tree(tree):
    entries = []
    for name, value in tree.items():
        if isinstance(value, dict):
            mode, digest, order = '40000', git_tree(value), name + '/'
        else:
            mode, digest = value
            order = name
        entries.append((order.encode(), mode.encode() + b' ' + name.encode() + b'\0' + bytes.fromhex(digest)))
    body = b''.join(value for _, value in sorted(entries))
    return hashlib.sha1(b'tree ' + str(len(body)).encode() + b'\0' + body).hexdigest()


def source_tree(path, expected_sha, expected_tree):
    tree, files, selected = {}, {}, {}
    wanted = {'info.yaml', 'src/config.json', '.github/workflows/hosted-single-job.yaml',
              'tools/check_hosted_workspace.py', 'tools/check_physical_reports.py',
              'tools/prepare_hosted_actions.py', *('src/' + name for name in RTL)}
    with tarfile.open(path, 'r:gz') as archive:
        require(archive.pax_headers.get('comment') == expected_sha, 'Source archive commit label differs')
        for member in archive:
            name = member.name.rstrip('/') if member.isdir() else member.name
            parts = relative_name(name).parts
            if member.isdir():
                continue
            require(name not in files and (member.isfile() or member.issym()), 'Invalid source archive member: ' + name)
            data = member.linkname.encode() if member.issym() else None
            size = len(data) if data is not None else member.size
            blob = hashlib.sha1(b'blob ' + str(size).encode() + b'\0')
            content = hashlib.sha256()
            saved = bytearray()
            if data is not None:
                blob.update(data); content.update(data)
            else:
                with archive.extractfile(member) as stream:
                    for block in iter(lambda: stream.read(1024 * 1024), b''):
                        blob.update(block); content.update(block)
                        if name in wanted:
                            saved.extend(block)
            mode = '120000' if member.issym() else ('100755' if member.mode & 0o111 else '100644')
            branch = tree
            for part in parts[:-1]:
                branch = branch.setdefault(part, {})
                require(isinstance(branch, dict), 'Conflicting source paths')
            require(parts[-1] not in branch, 'Conflicting source path: ' + name)
            branch[parts[-1]] = (mode, blob.hexdigest())
            files[name] = {'sha256': content.hexdigest(), 'bytes': size}
            if name in wanted:
                selected[name] = bytes(saved)
    observed = git_tree(tree)
    require(observed == expected_tree, 'Source archive Git tree differs: ' + observed)
    require(wanted <= set(selected), 'Required source files missing from exact tree')
    return files, selected, {'commit_label': expected_sha, 'computed_git_tree': observed, 'files': len(files)}


def audit(downloads, extracted, records, expected_sha, expected_tree, expected_run, extract=False):
    result = {'schema': 'hosted-download-audit-v1', 'status': 'failed', 'checks': {}, 'errors': [],
              'fresh_build_executed': False, 'fresh_simulation_executed': False,
              'verifier_sha256': sha(Path(__file__)),
              'scope': 'Offline verification of saved bytes and recorded hosted outcomes.',
              'limits': ['No SDF simulation, board or silicon measurements.',
                         'The gate input file was not archived; its identity relies on the archived in-run measurement and copy/compile log.',
                         'API receipts and console logs are saved observations, not a new query or independent rerun.']}
    def section(name, function):
        try:
            result['checks'][name] = function()
        except (OSError, ValueError, KeyError, TypeError, AttributeError, tarfile.TarError, ET.ParseError) as error:
            result['errors'].append(name + ': ' + str(error))

    try:
        receipt, integrity = archive_files(downloads, extracted, extract)
        result['checks']['archive_and_receipt'] = integrity
        source, selected, source_result = source_tree(extracted / 'build/hosted-evidence/source.tar.gz', expected_sha, expected_tree)
        result['checks']['source_archive'] = source_result
        inrun = read(extracted / 'build/hosted-workspace-audit.json')
    except (OSError, ValueError, KeyError, TypeError, tarfile.TarError) as error:
        result['errors'].append('archive/source: ' + str(error))
        return result
    run_dir, package = extracted / 'runs/wokwi', extracted / 'tt_submission'

    def workflow():
        run, jobs = read(records / 'run.json'), read(records / 'jobs.json')['jobs']
        require(run['id'] == expected_run and run['head_sha'] == expected_sha, 'Run ID/SHA differs')
        require(run['status'] == 'completed' and run['conclusion'] == 'success', 'Run did not succeed')
        require(run['repository']['full_name'] == REPOSITORY and run['repository']['private'] is True,
                'Repository identity/privacy differs')
        require(len(jobs) == 1 and jobs[0]['name'] == 'verify', 'Expected the single verify job')
        job = jobs[0]
        require(job['run_id'] == expected_run and job['head_sha'] == expected_sha
                and job['status'] == 'completed' and job['conclusion'] == 'success', 'Job did not succeed for this source')
        required = ['Check source and private release transport', 'Build and package CMOS5L GDS',
                    'Check all final physical metrics', 'Run official precheck on local package',
                    'Run official gate tests on local package', 'Audit complete workspace evidence',
                    'Preserve evidence including failed checks', 'Require every stage']
        for name in required:
            matches = [step for step in job['steps'] if step['name'] == name]
            require(len(matches) == 1 and matches[0]['conclusion'] == 'success', 'Missing/failed step: ' + name)
        require(receipt['commit'] == expected_sha and receipt['run_id'] == str(expected_run)
                and receipt['repository'] == REPOSITORY and int(receipt['run_attempt']) == run['run_attempt'],
                'Packaged receipt belongs to another run')
        for name in ('transport', 'gds', 'physical', 'precheck', 'gates', 'audit'):
            require(receipt['steps'][name]['outcome'] == 'success' and receipt['steps'][name]['conclusion'] == 'success',
                    'Receipt stage failed: ' + name)
        return {'run_id': expected_run, 'head_sha': expected_sha, 'job_id': job['id'], 'run_url': run['html_url'],
                'required_successful_steps': required, 'run_json_sha256': sha(records / 'run.json'),
                'jobs_json_sha256': sha(records / 'jobs.json')}

    def binding():
        resolved = read(run_dir / 'resolved.json')
        require(resolved['DESIGN_NAME'] == TOP and resolved['PDK'] == 'ihp-sg13cmos5l', 'Wrong top/PDK')
        require(resolved['CLOCK_PERIOD'] == 50 and resolved['DIE_AREA'] == [0, 0, 1289.28, 710.64], 'Wrong period/geometry')
        require(Path(resolved['FP_DEF_TEMPLATE']).name == 'tt_block_6x4_pgvdd.def', 'Wrong floorplan')
        require(resolved['STA_CORNERS'] == CORNERS and resolved['meta']['librelane_version'] == '3.1.0.dev3',
                'Wrong corners/physical flow')
        require(resolved['VERILOG_FILES'] == [str(RUNNER_ROOT / 'src' / name) for name in RTL], 'Unexpected runner source paths')
        identities = {}
        for name, expected in RTL.items():
            relative = 'src/' + name
            require(source[relative]['sha256'] == expected and sha(extracted / relative) == expected,
                    'Source archive/captured qualified RTL differs: ' + name)
            identities[str(RUNNER_ROOT / relative)] = {'captured_path': relative, 'sha256': expected}
        for name in ('info.yaml', 'src/config.json'):
            require(sha(extracted / name) == source[name]['sha256'], 'Captured source differs: ' + name)
        info = read(extracted / 'info.yaml')['project']
        require(info['top_module'] == TOP and info['source_files'] == list(RTL)
                and info['clock_hz'] == 20000000 and info['tiles'] == '6x4', 'Metadata differs')
        commit = read(run_dir / 'final/commit_id.json')
        require(commit['commit'] == expected_sha and read(package / 'commit_id.json') == commit, 'Commit metadata differs')
        require(read(package / 'resolved.json') == resolved, 'Packaged configuration differs')
        pdk = read(run_dir / 'pdk.json')
        require(pdk == read(package / 'pdk.json') and pdk['PDK_VERSION'] == PDK_REVISION
                and pdk['FLOW_VERSION'] == '3.1.0.dev3' and pdk['PDK'] == 'ihp-sg13cmos5l', 'PDK metadata differs')
        return {'qualified_rtl': identities, 'runner_paths_modified': False, 'clock_period_ns': 50, 'tiles': '6x4'}

    def physical():
        metrics, resolved = read(run_dir / 'final/metrics.json'), read(run_dir / 'resolved.json')
        require(resolved['STA_CORNERS'] == CORNERS, 'Corner set differs')
        errors = check_reports(metrics, resolved)
        require(not errors, '; '.join(errors))
        slack = {corner: {name: metrics[name + '__corner:' + corner] for name in CORNER_NONNEGATIVE_SLACKS}
                 for corner in CORNERS}
        require(inrun['checks']['physical_metrics']['strict_checks'] == 28
                and inrun['checks']['physical_metrics']['slack_ns'] == slack, 'In-run metric observation differs')
        return {'strict_checks': 28, 'slack_ns': slack, 'metrics_sha256': sha(run_dir / 'final/metrics.json')}

    def exports():
        paths = [('gds/' + TOP + '.gds', TOP + '.gds'), ('nl/' + TOP + '.nl.v', TOP + '.v'),
                 ('lef/' + TOP + '.lef', TOP + '.lef'), ('spef/nom/' + TOP + '.nom.spef', TOP + '.nom.spef')]
        require(sorted(path.name for path in package.glob('*.spef')) == [TOP + '.nom.spef'], 'Packaged SPEF set differs')
        observed = []
        for final, copied in paths:
            original = run_dir / 'final' / final
            require(sha(original) == sha(package / copied), 'Packaged export differs: ' + copied)
            observed.append({'final': str(original.relative_to(extracted)), 'packaged': 'tt_submission/' + copied,
                             'sha256': sha(original), 'bytes': original.stat().st_size})
        gate = inrun['checks']['packaged_identities']['gate_input']
        require(gate['path'] == 'test/gate_level_netlist.v' and gate['sha256'] == sha(package / (TOP + '.v'))
                and gate['bytes'] == (package / (TOP + '.v')).stat().st_size, 'Recorded gate input differs')
        log_path = records / 'logs/verify/9_Run official gate tests on local package.txt'
        log = regular(log_path).read_text()
        for text in ('cp tt_submission/*.v "test/gate_level_netlist.v"', 'GATES=yes make',
                     str(RUNNER_ROOT / 'test/gate_level_netlist.v'), 'TESTS=5 PASS=5 FAIL=0 SKIP=0',
                     'id=gates.__run_7;outcome=success;conclusion=success'):
            require(text in log, 'Missing recorded gate copy/compile/run evidence: ' + text)
        require(not (extracted / gate['path']).exists(), 'Expected original capture gap changed; review the evidence scope')
        return {'directly_rechecked_exports': observed, 'gate_input': gate, 'gate_input_file_archived': False,
                'gate_identity_basis': 'Archived in-run checksum observation and console copy/compile command, not direct input-file restoration.',
                'gate_console_sha256': sha(log_path)}

    def checker():
        require(inrun['status'] == 'passed' and not inrun['errors'] and inrun['expected_head_sha'] == expected_sha,
                'In-run checker did not pass')
        required = {'source_and_settings', 'physical_metrics', 'packaged_identities', 'raw_timing',
                    'official_prechecks', 'functional_gate_tests'}
        require(set(inrun['checks']) == required, 'In-run checker is incomplete')
        count = 0
        def visit(value):
            nonlocal count
            if isinstance(value, dict):
                if {'path', 'bytes', 'sha256'} <= set(value):
                    if value['path'] != 'test/gate_level_netlist.v':
                        check_record(extracted, value['path'], value)
                        count += 1
                for child in value.values():
                    visit(child)
            elif isinstance(value, list):
                for child in value:
                    visit(child)
        visit(inrun['checks'])
        return {'archived_status': 'passed', 'rehash_record_count': count, 'checker_sha256': source['tools/check_hosted_workspace.py']['sha256'],
                'missing_archived_observation': 'test/gate_level_netlist.v'}

    def tools():
        require(receipt['tool_commits'] == {'build/official-action': ACTION_REVISION, 'tt': TOOLS_REVISION}, 'Tool revisions differ')
        base = extracted / 'build/hosted-actions'
        manifest = read(base / 'manifest.json')
        require(manifest['upstream_revision'] == ACTION_REVISION and manifest['upstream_sha256'] == SOURCE_HASHES,
                'Upstream action pins differ')
        for name, record in manifest['files'].items():
            check_record(base, name, record)
        for name, expected in SOURCE_HASHES.items():
            require(sha(base / 'upstream' / name) == expected, 'Upstream input hash differs: ' + name)
        differences = []
        for stage, name in SOURCES.items():
            before = (base / 'upstream' / name).read_text()
            after, changes = transform(stage, before)
            require((base / stage / 'action.yml').read_text() == after, 'Adapted action differs: ' + stage)
            require(manifest['stages'][stage] == {'upstream_file': name, 'output_file': stage + '/action.yml', **changes},
                    'Transformation record differs: ' + stage)
            differences.extend(difflib.unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True),
                                                   fromfile='upstream/' + name, tofile=stage + '/action.yml'))
        require((base / 'review.diff').read_text() == ''.join(differences), 'Transformation diff differs')
        for name in ('install_sg13cmos5l.sh', 'gds/install_sg13cmos5l.sh'):
            require(sha(base / name) == SOURCE_HASHES['install_sg13cmos5l.sh'], 'Installer copy differs')
        require(sha(base / 'LICENSE') == SOURCE_HASHES['LICENSE'], 'License copy differs')
        pins = {'gds': {'librelane==3.1.0.dev3', 'klayout==0.29.12'},
                'precheck': {'klayout==0.28.17.post1', 'pytest==8.2.2'},
                'gl_test': {'cocotb==2.0.1', 'pytest==8.4.2'}}
        for stage, expected in pins.items():
            dependency = receipt['python_dependencies'][stage]
            require(dependency['returncode'] == 0 and expected <= set(dependency['requirements']), 'Dependency freeze differs: ' + stage)
        return {'action_revision': ACTION_REVISION, 'tools_revision': TOOLS_REVISION,
                'transformation_recomputed': True, 'python_dependency_freezes_checked': list(pins)}

    for name, function in [('workflow_outcome', workflow), ('source_and_settings', binding),
                           ('physical_metrics', physical), ('packaged_exports_and_gate_observation', exports),
                           ('inrun_checker', checker), ('tool_provenance', tools),
                           ('official_prechecks', lambda: xml_cases(extracted / 'tt/precheck/reports/results.xml', CHECKS)),
                           ('functional_gate_tests', lambda: xml_cases(extracted / 'test/results.xml', GATE_TESTS))]:
        section(name, function)
    result['status'] = 'passed' if not result['errors'] else 'failed'
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--downloads', type=Path, required=True)
    parser.add_argument('--extracted', type=Path, required=True)
    parser.add_argument('--run-records', type=Path, help='Directory containing run.json, jobs.json and logs/; defaults to downloads parent')
    parser.add_argument('--extract', action='store_true', help='Safely restore into an empty or new destination')
    parser.add_argument('--expected-sha', default=EXPECTED_SHA)
    parser.add_argument('--expected-tree', default=EXPECTED_TREE)
    parser.add_argument('--expected-run', type=int, default=EXPECTED_RUN)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    downloads, extracted = args.downloads.resolve(), args.extracted.resolve()
    output = args.output.resolve()
    require(not output.is_relative_to(extracted) and not output.is_relative_to(downloads), 'Keep audit output outside saved evidence')
    records = args.run_records.resolve() if args.run_records else downloads.parent
    result = audit(downloads, extracted, records, args.expected_sha, args.expected_tree, args.expected_run, args.extract)
    text = json.dumps(result, indent=2, sort_keys=True) + '\n'
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text)
    print(text, end='')
    return 0 if result['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
