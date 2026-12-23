#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Package Buscraft review material and saved results without the large hosted archive."""
import argparse
import hashlib
import json
from pathlib import Path
import stat
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BASELINE = '39baefd6d366a2acd9d109141b951e8599530738'
BUILD = '5e537ad857f2fd96554e14f0e3de3108ee21ecc8'
RUN = 38198023828
SOURCE_FILES = (
    'README.md', 'LICENSE', 'NOTICE', 'docs/judges-brief.md',
    'docs/submission-index.md', 'docs/repository-guide.md', 'docs/reviewer-start.md',
    'docs/evidence-access.md', 'results/evidence_access.json',
    'docs/archive/reviews/competition-readiness.md', 'docs/hosted-single-job.md',
    'docs/build-and-bringup.md', 'docs/reviewer-walkthrough.md',
    'demo/asic-bringup/README.md', 'experiments/linux_host_bridge/README.md',
    'docs/third-party-materials.md', 'docs/submission-writeup.pdf',
    'docs/figures/layout-detail/README.md',
    'docs/figures/layout-detail/provenance.json',
    'docs/figures/layout-detail/qualified-layout-detail.png',
    'results/hosted_flex_v3.json',
    'results/hosted_local_comparison.json',
    'tools/audit_hosted_download.py', 'tools/check_hosted_workspace.py',
    'tools/check_physical_reports.py', 'tools/check_routing_evidence.py',
    'tools/check_routing_submission.py', 'tools/check_flex_submission.py',
    'tools/prepare_hosted_actions.py', 'tools/package_hosted_review.py',
    'docs/firmware-timeout.md', 'experiments/firmware_timeout/README.md',
    'tools/firmware_timeout.py', 'test/test_firmware_timeout.py',
    'experiments/firmware_timeout/run.py', 'experiments/firmware_timeout/testbench.v',
    'experiments/stalled_host/flex_program.py', 'tools/protocol_program.py',
    'tools/hardware_profile.py', 'src/flex_core.v',
    'results/firmware_timeout.json', 'results/firmware_timeout_evidence.tar.gz',
    'results/buscraft_release_update.json',
)
MAX31855_FILES = (
    'docs/max31855-feasibility.md', 'docs/max31855-linux.md',
    'docs/max31855-clean-reproduction.md',
    'docs/writeup-supplements/max31855-linux.tex',
    'results/max31855_feasibility.json',
    'results/max31855_feasibility_evidence.tar.gz',
    'results/max31855_feasibility_verification.json',
    'results/max31855_linux.json', 'results/max31855_linux_evidence.tar.gz',
    'results/max31855_linux_verification.json',
    'results/max31855_clean_reproduction.json',
    'results/max31855_clean_reproduction_evidence.tar.gz',
    'results/max31855_clean_reproduction_verification.json',
    'results/max31855_writeup_update.json',
    *('experiments/max31855/' + name for name in (
        'README.md', 'plan.md', 'plan.sha256', 'profiles.json', 'program.py',
        'testbench.v', 'run.py', 'audit.py', 'check_evidence.py')),
    *('experiments/max31855_linux/' + name for name in (
        'README.md', 'plan.md', 'plan.sha256', 'run.py', 'audit.py', 'bridge.py',
        'bridge_tb.v', 'build_kernel.py', 'kernel_fixture.c', 'guest.c',
        'guest_protocol.h', 'Kbuild', 'scale_lookup_check.py',
        'scale_lookup_probe.c', 'package_evidence.py')),
    'experiments/linux_integration/prepare_guest.py',
    'experiments/linux_integration/kernel.config',
    'experiments/release_integration/Dockerfile',
    'experiments/robust_trigger/LICENSE.GPL-2.0',
    'demo/reviewer/Dockerfile', 'demo/reviewer/runtime-manifest.json',
    'demo/reviewer/install-runtime.py', 'demo/reviewer/vvp-base-python.sh',
    'tools/uart_program.py', 'src/flex_loader.v', 'src/flex_top.v',
    'test/test_max31855_program.py', 'test/test_max31855_audit.py',
    'test/test_max31855_linux_audit.py',
)
MAX31855_DIRECTORIES = ('experiments/max31855/', 'experiments/max31855_linux/')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(value):
    return (json.dumps(value, indent=2, sort_keys=True) + '\n').encode()


def regular(root, name):
    path = root
    for part in Path(name).parts:
        require(part not in ('..', '') and not Path(part).is_absolute(), 'Unsafe path: ' + name)
        path = path / part
        require(not path.is_symlink(), 'Linked input: ' + str(path))
    require(path.is_file(), 'Missing regular input: ' + str(path))
    return path.read_bytes()


def export_receipts(entries, document_receipt=None):
    """Resolve the receipt set using the prefix in the original checkout."""
    suffix = '_hosted_update.json'
    matches = [name for name in entries
               if Path(name).parent == Path('results') and name.endswith(suffix)]
    require(len(matches) == 1, 'Expected one committed hosted update receipt')
    prefix = matches[0][:-len(suffix)]
    if document_receipt is None:
        document_receipt = prefix + '_buscraft_pages_export.json'
    require(isinstance(document_receipt, str) and document_receipt in entries,
            'Document receipt must be a committed repository-relative file')
    required = {matches[0], prefix + '_accessibility_update.json',
                prefix + '_final_alignment.json', document_receipt}
    historical = {prefix + '_' + name + '_export.json'
                  for name in ('main', 'buscraft', 'buscraft_release')}
    return document_receipt, required | historical.intersection(entries)


def readme(commit, result, document_receipt,
           include_max31855=False, writeup_source=None):
    asset = result['assets']['hosted-evidence.tar.gz']
    additions = ''
    if include_max31855:
        additions += '''
## Sensor acquisition through Linux

Read `source/docs/max31855-linux.md` for the real-driver result and
`source/docs/max31855-clean-reproduction.md` for the separate clean-checkout
execution and rebuilt dependencies. Their result records, observation archives,
restoration receipts, experiment sources, runtime recipes and license notices
are included. Acquisition integrity and agreement with the original numerical
predictions are separate verdicts; the original ambient-scale discrepancies
remain in the evidence. Consult each receipt for the actual outcomes.

The MAX31855 experiment sources and dependencies are available under `source/`.
Use the full repository bundle for the documented clean-checkout workflow and
complete history. Built containers, kernel images, modules and initramfs files
are external build products, not part of this packet. Packaging does not rerun
the experiments or enlarge the frozen hardware's qualification.
'''
    if writeup_source:
        additions += f'''
The write-up source export is `source/{writeup_source}`. Its exact bytes, like
the PDF and export receipt, are included in this packet's file manifest.
'''
    return f'''# Buscraft review supplement

This is a limited documentation snapshot and receipt packet, not a replacement
for the full repository or frozen engineering baseline. Read the standalone
illustrated write-up at `source/docs/submission-writeup.pdf`, or the concise
`source/docs/judges-brief.md`. For working relative links and other experiments,
use the full private repository at documentation commit `{commit}`:
https://github.com/stephenebert/buscraft/tree/{commit}

The hosted execution used `{BUILD}`; the engineering baseline remains
`{BASELINE}`. These are separate source identities. The large evidence archive
captures the execution sources; this packet captures the later documentation.
Use `source/{document_receipt}` to check this PDF. Earlier receipts give
checksums for the exports they accompanied.

Run: {result['run_url']}
Scope: pinned official tools with adapted single-job orchestration and private
draft-release transport. Functional gate tests have no SDF delays. No board or
silicon measurements are established. See `source/results/hosted_flex_v3.json`
and its linked retained reviews for the exact outcomes and limitations,
including raw timing annotation exceptions and the gate-input observation.
The earlier official run's artifact-quota failure remains unchanged; any retained
previous-run receipts and log archive are under `receipts/previous-official/`.

## Inspect or re-audit

The saved result and PDF can be inspected without a simulator or network.
`MANIFEST.json` records the size and SHA-256 of every other packet member.
All packaged entries are regular files with normalized mode 0644.
`SOURCE.json` distinguishes the documentation commit, hosted source and baseline.
Receipts and logs are saved observations; their hashes are not independent signatures.

The timeout checker, unit tests, core RTL and experiment dependencies are included
for inspection beside `source/docs/firmware-timeout.md`. Its retained observations
are bound by `source/results/firmware_timeout.json` and the accompanying archive;
the later review fixes and checks are recorded separately in
`source/results/buscraft_release_update.json`.
These are separate from the earlier hosted build; packaging does not rerun either
experiment. A timeout certificate concerns stopping and output release, including
FAULT, not successful protocol completion. It assumes a continuously clocked
engine, the declared image and ordinary RESUME only; checkpoint claims do not
certify the full START path.

This selected packet is not a standalone submission-index checkout. For fresh
execution, the complete source history, all relative links and the full evidence
index, restore the release's repository bundle or use a full clone. Follow
`source/docs/reviewer-start.md` for the available inspection and execution paths.

The large hosted archive is intentionally external ({asset['bytes']:,} bytes):
SHA-256 `{asset['sha256']}`.
With authorized private-repository access and GitHub CLI, run from this packet's
root after extracting it into a new directory:

```sh
gh release download {result['assets']['release_tag']} \\
  --repo stephenebert/buscraft \\
  --pattern hosted-evidence.tar.gz --dir downloads
```

The evidence release is published within the private repository. Its original
draft status describes capture-time transport; see `source/docs/evidence-access.md`
for current access. The other download receipts are already included.
With Python 3.10+ and its standard library, re-audit the downloaded
archive and saved observations using this one command from the packet root:

```sh
python3 -B source/tools/audit_hosted_download.py \\
  --downloads downloads --run-records receipts \\
  --extracted extracted --extract --output audit.json
```

Use a missing or empty `extracted` directory. The command verifies download
checksums, safely extracts the archive, checks captured source and file identities,
and re-evaluates saved physical/test reports. It does not rerun tools, simulations,
or the physical build. Omit `--extract` to check an existing unmodified extraction.
The copied auditor and its full seven-file Python dependency set need no pip setup.

The frozen baseline ZIP is unchanged and is not included here. Its existing
release and instructions are recorded in `source/docs/repository-guide.md`.
Both repositories remain private; this packet does not authorize public disclosure.
{additions}'''


def package(commit_arg, receipts, output, document_receipt=None,
            include_max31855=False, writeup_source=None):
    commit = git('rev-parse', '--verify', commit_arg + '^{commit}').decode().strip()
    require(commit == git('rev-parse', 'HEAD').decode().strip(), 'Use the current committed checkout')
    require(not git('status', '--porcelain', '--untracked-files=all').strip(), 'Source checkout must be clean')
    require(not receipts.is_symlink() and receipts.is_dir(), 'Missing or linked receipts directory')
    require(output.suffix == '.zip' and not output.exists(), 'Use a new .zip output path')
    tree = git('rev-parse', commit + '^{tree}').decode().strip()
    entries = {}
    for row in git('ls-tree', '-rz', commit).split(b'\0'):
        if row:
            metadata, name = row.split(b'\t', 1)
            entries[name.decode()] = metadata.decode().split()
    document_receipt, export_files = export_receipts(entries, document_receipt)
    selected = set(SOURCE_FILES) | export_files
    if include_max31855:
        selected.update(MAX31855_FILES)
        selected.update(name for name in entries if name.startswith(MAX31855_DIRECTORIES))
    if writeup_source is not None:
        require(isinstance(writeup_source, str) and writeup_source in entries,
                'Write-up source must be a committed repository-relative file')
        selected.add(writeup_source)
    selected.update(name for name in entries if name.startswith('docs/figures/'))
    selected.update(name for name in entries if name.startswith('results/hosted_flex_v3/'))
    require(any(name.startswith('results/hosted_flex_v3/') for name in selected), 'Missing retained reviews')
    files = {}
    for name in sorted(selected):
        require(name in entries and entries[name][0] in ('100644', '100755') and entries[name][1] == 'blob',
                'Missing or nonregular committed source: ' + name)
        files['source/' + name] = git('cat-file', 'blob', entries[name][2])
    result = json.loads(files['source/results/hosted_flex_v3.json'])
    require(result['status'] == 'passed_with_documented_limits' and result['run_id'] == RUN
            and result['build_source_commit'] == BUILD and result['engineering_baseline'] == BASELINE,
            'Unexpected audited result identity or outcome')
    for name, expected in result['reviews'].items():
        data = files['source/' + name]
        require(len(data) == expected['bytes'] and digest(data) == expected['sha256'], 'Review identity differs: ' + name)
    for name in ('run.json', 'jobs.json', 'annotations.json', 'logs.zip'):
        files['receipts/' + name] = regular(receipts, name)
    log_root = receipts / 'logs'
    require(log_root.is_dir() and not log_root.is_symlink(), 'Missing extracted logs')
    for path in sorted(log_root.rglob('*')):
        require(not path.is_symlink(), 'Linked log path: ' + str(path))
        if path.is_file():
            name = path.relative_to(receipts).as_posix()
            files['receipts/' + name] = regular(receipts, name)
    require('receipts/logs/verify/9_Run official gate tests on local package.txt' in files, 'Missing gate console log')
    run = json.loads(files['receipts/run.json'])
    require(run['id'] == RUN and run['head_sha'] == BUILD and run['status'] == 'completed'
            and run['conclusion'] == 'success', 'Terminal run receipt differs')
    previous = receipts.parent / 'hosted-flex-v3-20261011-01'
    if previous.exists():
        require(previous.is_dir() and not previous.is_symlink(), 'Linked previous-run receipts')
        names = {'run.json', 'jobs.json', 'logs.zip', 'result.json', 'result.md'}
        names.update(path.name for path in previous.glob('annotations*.json'))
        for name in sorted(names):
            if (previous / name).exists():
                files['receipts/previous-official/' + name] = regular(previous, name)
    for name in ('SHA256SUMS', 'run-receipt.json', 'transport-probe.json'):
        files['downloads/' + name] = regular(receipts, 'downloads/' + name)
    receipt = json.loads(files['downloads/run-receipt.json'])
    require(receipt['commit'] == BUILD and int(receipt['run_id']) == RUN, 'Hosted receipt source differs')
    expected = result['assets']['run-receipt.json']
    require(len(files['downloads/run-receipt.json']) == expected['bytes']
            and digest(files['downloads/run-receipt.json']) == expected['sha256'], 'Hosted receipt hash differs')
    checksums = files['downloads/SHA256SUMS'].decode().splitlines()
    expected_checksums = {result['assets'][name]['sha256'] + '  ' + name
                          for name in ('hosted-evidence.tar.gz', 'run-receipt.json')}
    require(len(checksums) == 2 and set(checksums) == expected_checksums, 'Transport checksum list differs')
    pdf = json.loads(files['source/' + document_receipt])['pdf']
    pdf_data = files['source/' + pdf['path']]
    require(len(pdf_data) == pdf['bytes'] and digest(pdf_data) == pdf['sha256'], 'Document export identity differs')
    source = {'schema': 'hosted-review-source-v1', 'documentation_commit': commit,
              'documentation_tree': tree, 'hosted_build_commit': BUILD,
              'hosted_build_tree': result['build_source_tree'], 'engineering_baseline': BASELINE,
              'document_receipt': document_receipt,
              'run_id': RUN, 'scope': 'Selected committed documentation and auditors; separate saved execution receipts'}
    if include_max31855:
        source['max31855_clean_reproduction'] = 'results/max31855_clean_reproduction.json'
    if writeup_source is not None:
        source['writeup_source'] = writeup_source
    files['SOURCE.json'] = json_bytes(source)
    files['README.md'] = readme(commit, result, document_receipt,
                              include_max31855, writeup_source).encode()
    manifest = {'schema': 'hosted-review-files-v1', 'source': source,
                'files': {name: {'bytes': len(data), 'sha256': digest(data)} for name, data in sorted(files.items())},
                'external_assets': {'downloads/hosted-evidence.tar.gz': {
                    **result['assets']['hosted-evidence.tar.gz'], 'release_tag': result['assets']['release_tag'],
                    'repository': 'stephenebert/protocol-emulator-submission',
                    'draft_at_capture': result['assets']['draft'],
                    'access_note': 'Historical capture status; see source/docs/evidence-access.md for access instructions.'}},
                'limits': result['limits']}
    files['MANIFEST.json'] = json_bytes(manifest)
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
        for name, data in sorted(files.items()):
            info = zipfile.ZipInfo(name, date_time=(2026, 10, 12, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            bundle.writestr(info, data)
    with zipfile.ZipFile(output) as bundle:
        require(len(bundle.namelist()) == len(files) and set(bundle.namelist()) == set(files), 'ZIP inventory differs')
        require(bundle.testzip() is None, 'ZIP CRC failure')
        for info in bundle.infolist():
            require(info.external_attr >> 16 == stat.S_IFREG | 0o644, 'ZIP file mode differs')
            data = bundle.read(info)
            require(data == files[info.filename], 'ZIP byte mismatch: ' + info.filename)
            if info.filename != 'MANIFEST.json':
                expected = manifest['files'][info.filename]
                require(len(data) == expected['bytes'] and digest(data) == expected['sha256'], 'ZIP manifest mismatch')
    require(not git('status', '--porcelain', '--untracked-files=all').strip()
            and git('rev-parse', 'HEAD').decode().strip() == commit, 'Source changed during packaging')
    return {'archive': str(output), 'bytes': output.stat().st_size, 'sha256': digest(output.read_bytes()),
            'files': len(files), 'documentation_commit': commit, 'round_trip_verified': True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-commit', required=True)
    parser.add_argument('--receipts', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--document-receipt',
                        help='committed export receipt for the packaged PDF')
    parser.add_argument('--include-max31855', action='store_true',
                        help='require and include sensor firmware, Linux and clean-reproduction evidence')
    parser.add_argument('--writeup-source',
                        help='optional committed repository-relative write-up source export')
    args = parser.parse_args()
    print(json.dumps(package(args.source_commit, args.receipts.absolute(), args.output.absolute(),
                             args.document_receipt, args.include_max31855,
                             args.writeup_source), indent=2))


if __name__ == '__main__':
    main()
