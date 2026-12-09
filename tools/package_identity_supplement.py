#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Portable, additive archive of the qualified identity/readback candidate.

No CAD, simulator, network or sibling checkout is needed by verify/restore.
Original reports retain their bytes and absolute path strings. Only this
manifest translates those strings to portable archive names. This is a byte
and recorded-result audit, not a fresh execution of the qualification tools.
"""
import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tarfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = 'buscraft-identity-evidence-v1'
ARCHIVE = 'buscraft-identity-evidence.tar.gz'
MANIFEST = 'buscraft_identity_evidence_manifest.json'
ORIGINAL = '/workspace/buscraft-bringup-exploration'
BASE = 'build/bringup-candidate-20261030-01/'
FULL = BASE + 'physical-full-01/'
AUDIT = BASE + 'physical-full-audit-01/report.json'
PRECHECK = BASE + 'physical-precheck-01/'
GATES = 'experiments/identity_regression/evidence/handoff-01/'
COMPARE = 'experiments/identity_regression/evidence/comparison-02/result.json'
QUALIFICATION = BASE + 'qualification-01.json'
RTL = {
    'src/flex_core.v': '99caff2bcd0daf19fc7cf9e64e27409d9a60257445b2ef505e833f1cc7c514e5',
    'src/flex_loader.v': '6767da25c2a206116e5a3894d1fddc0edfca32e678a60ac2886901ccc2e3e117',
    'src/flex_top.v': '5b23fa519bdc061b959e2396bd9f692ce8db9b7269a8c497ba1487e496d4192f',
}
ANCHORS = {
    QUALIFICATION: '9cddb3952ddbf778ee9d57d951da0f339498e6c088ad4427af0d1e6cf68747ee',
    'experiments/identity_formal/evidence/run-01/result.json': '319d5ff570e3b934f7de39783932d51bf04418c4f0edaf231bab1a3b6484d309',
    'experiments/identity_host/evidence/run-03/result.json': 'a1163154c392c5b8f665c16461897b0765155cfb3a05713ff15043f9146316d4',
    'experiments/identity_micropython/evidence/run-01/result.json': '2d20e6571c5bdb52b7585c3eccb732617eaff297853b22872623223e0a0469e1',
    'experiments/identity_readback/evidence/run-01/result.json': 'fb6d6526e1c8e3dafbac9f03e6439d0316f1bb8826eb49f4682320db56743c00',
    'experiments/reply_sequence/candidate40_receipt.json': 'bc15e57e99114aadc0aafb4362d50b76819a6dfdd1ba585cf84a6c69ab791017',
    'experiments/reply_sequence/linux_receipt.json': 'abd41566f68dfa92c82ea429239d4bd7525cce058c8bacaa8815822fa9124494',
}
EXPERIMENTS = ('identity_physical', 'identity_regression', 'identity_readback',
               'identity_host', 'identity_micropython', 'identity_formal', 'reply_sequence')
PRECHECKS = {'KLayout pin label overlapping drawing', 'KLayout SG13CMOS5L DRC',
    'KLayout zero area', 'KLayout Checks', 'Pin check', 'Boundary check',
    'Layer check', 'Cell name check', 'Analog pin check'}
HASH = re.compile(r'^[0-9a-f]{64}$')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def encode(value):
    return (json.dumps(value, indent=2, sort_keys=True) + '\n').encode()


def decode(data):
    def pairs(items):
        out = {}
        for k, v in items:
            require(k not in out, 'duplicate JSON key: ' + k)
            out[k] = v
        return out
    return json.loads(data, object_pairs_hook=pairs)


def digest(stream):
    h = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b''):
        h.update(block)
    return h.hexdigest()


def sha(path):
    with Path(path).open('rb') as stream:
        return digest(stream)


def safe_name(name):
    require(isinstance(name, str) and name and '\\' not in name and '\0' not in name,
            'invalid archive path')
    require(not name.startswith('/') and all(p not in ('', '.', '..') for p in name.split('/')),
            'unsafe archive path: ' + name)
    return name


def portable(original):
    require(original.startswith(ORIGINAL + '/'), 'unmapped original path: ' + original)
    return 'candidate/' + safe_name(original[len(ORIGINAL) + 1:])


def validate_manifest(m):
    require(m.get('schema') == SCHEMA and m.get('candidate_rtl_sha256') == RTL,
            'different archive or hardware identity')
    require(m.get('original_path_map') == {ORIGINAL + '/': 'candidate/'}, 'path map differs')
    files = m['files']
    require(isinstance(files, dict) and files, 'empty file inventory')
    for name, entry in files.items():
        safe_name(name)
        require(name.startswith(('candidate/', 'licenses/', 'verifier/')), 'unknown namespace')
        require(entry.get('type') == 'file' and HASH.fullmatch(entry['sha256']) and
                type(entry['bytes']) is int and entry['bytes'] >= 0 and
                type(entry['mode']) is int and entry['mode'] in (0o644, 0o755), 'bad file record')
        for parent in PurePosixPath(name).parents:
            require(str(parent) not in files, 'file/directory path collision')
        if 'original_symlink_target' in entry:
            target = entry['materialized_from']
            safe_name(target)
            require(target in files and files[target]['sha256'] == entry['sha256'] and
                    'original_symlink_target' not in files[target], 'unsafe materialized link')
    for name, expected in {**RTL, **ANCHORS}.items():
        require(files['candidate/' + name]['sha256'] == expected, 'qualified anchor changed: ' + name)
    return m


class Inventory:
    def __init__(self, root):
        self.root = root
        self.files, self.blobs = {}, {}

    def add(self, path, name=None):
        path = Path(path)
        name = name or 'candidate/' + path.relative_to(self.root).as_posix()
        safe_name(name)
        require(all(not p.is_symlink() for p in path.absolute().parents), 'symlink parent: ' + str(path))
        extra = {}
        if path.is_symlink():
            target = path.resolve(strict=True)
            require(target.is_file() and self.root in target.parents, 'link leaves candidate')
            extra = dict(original_symlink_target=os.readlink(path),
                         materialized_from='candidate/' + target.relative_to(self.root).as_posix())
        require(path.is_file(), 'not a regular source: ' + str(path))
        value = sha(path)
        entry = dict(type='file', sha256=value, bytes=path.stat().st_size,
                     mode=0o755 if path.stat().st_mode & 0o111 else 0o644, **extra)
        require(name not in self.files or self.files[name] == entry, 'conflicting inclusion: ' + name)
        self.files[name] = entry
        self.blobs.setdefault(value, path)

    def tree(self, path, skip=None):
        require(path.is_dir() and not path.is_symlink(), 'missing/linked tree: ' + str(path))
        for p in sorted(path.rglob('*')):
            if '__pycache__' in p.parts or p.suffix == '.pyc' or '.git' in p.parts:
                continue
            if skip and skip(p):
                continue
            if p.is_file() or p.is_symlink():
                self.add(p)
            else:
                require(p.is_dir(), 'special file in evidence: ' + str(p))


def selection(candidate, pdk_license):
    inventory = Inventory(candidate)
    for part in ('src', 'tools', 'test', 'demo'):
        inventory.tree(candidate / part)
    for name in ('LICENSE', 'info.yaml'):
        inventory.add(candidate / name)
    if (candidate / 'NOTICE').exists():
        inventory.add(candidate / 'NOTICE')
    for name in EXPERIMENTS:
        inventory.tree(candidate / 'experiments' / name)
    for path in sorted((candidate / 'build').glob('identity-*')):
        inventory.tree(path)
    # Keep all preliminary/failed attempts. The full run's successful stage
    # scratch is bounded to the independently audited closure and final exports.
    full_runs = candidate / FULL / 'runs'
    inventory.tree(candidate / BASE, skip=lambda p: p == full_runs or full_runs in p.parents)
    audit = decode((candidate / AUDIT).read_bytes())
    for name in audit['evidence']:
        inventory.add(candidate / portable(name)[len('candidate/'):])
    inventory.tree(candidate / FULL / 'runs/candidate/final')
    inventory.add(pdk_license, 'licenses/ihp-open-pdk-LICENSE')
    inventory.add(Path(__file__), 'verifier/package_identity_supplement.py')
    return inventory


def check_results(m, read):
    """Independently bind qualification edges against portable archived files."""
    files = m['files']
    def entry(name, expected, size=None):
        require(name in files and files[name]['sha256'] == expected, 'missing/changed bound file: ' + name)
        if size is not None:
            require(files[name]['bytes'] == size, 'bound length differs: ' + name)
    def original_map(items):
        for name, value in items.items():
            item = value if isinstance(value, dict) else {'sha256': value}
            entry(portable(name), item['sha256'], item.get('bytes'))
    def document(name):
        return decode(read('candidate/' + name))
    q = document(QUALIFICATION)
    require(q['status'] == 'passed' and q['candidate_rtl_sha256'] == RTL, 'qualification not passed')
    original_map(q['inputs'])
    audit = document(AUDIT)
    require(audit['status'] == 'passed' and audit['errors'] == [] and
            audit['physical_metric_checks'] == 28 and audit['physical_metric_errors'] == [], 'physical audit failed')
    original_map(audit['evidence'])
    metrics = audit['all_required_metrics']
    require(len(metrics) == 28, 'physical metric inventory differs')
    for key, value in metrics.items():
        require(type(value) in (float, int) and
                (value >= 0 if '__ws__corner:' in key else value == 0), 'physical metric failure: ' + key)
    exports = audit['sections']['exports']['exports']
    for item in exports.values():
        entry(portable(item['path']), item['sha256'])
    require(exports['nl']['sha256'] == q['netlist_sha256'], 'qualified netlist mismatch')
    pc = document(PRECHECK + 'report.json')
    require(pc['status'] == 'passed' and pc['returncode'] == 0 and
            {c['name'] for c in pc['checks']} == PRECHECKS and len(pc['checks']) == 9, 'precheck failed')
    for name, value in pc['artifacts'].items():
        entry('candidate/' + PRECHECK + safe_name(name), value)
    original_map(pc['input_sha256'])
    xml = ET.fromstring(read('candidate/' + PRECHECK + 'tools/precheck/reports/results.xml'))
    cases = list(xml.iter('testcase'))
    require(len(cases) == 9 and {c.attrib['name'] for c in cases} == PRECHECKS and
            all(not list(c) for c in cases), 'official XML has missing/failed/skipped cases')
    for name in ('gds', 'lef'):
        entry('candidate/' + PRECHECK + 'input/tt_um_stephen_ebert_flex.' + name, exports[name]['sha256'])
    comp = document(COMPARE)
    require(comp['status'] == 'passed' and comp['netlist_sha256'] == q['netlist_sha256'] and
            comp['negative_control']['rejected'] is True, 'gate comparison failed')
    original_map(comp['inputs'])
    digests = {item['sha256'] for item in files.values()}
    def has_hash(value, message):
        if isinstance(value, dict):
            for key, item in value.items():
                has_hash(item, message + ':' + key)
            return
        require(value in digests, 'missing evidence bytes: ' + message)
    for name in ('gate-regression', 'gate-controls'):
        gate = document(GATES + name + '/result.json')
        require(gate['status'] == 'passed' and gate['netlist_sha256'] == q['netlist_sha256'], 'gate identity failed')
        for path, value in gate['source_hashes'].items():
            entry('candidate/' + GATES + name + '/source/' + safe_name(path), value)
        if name == 'gate-regression':
            require(gate['passed'] == 11 and gate['clock_period_ps'] == 25000 and gate['inputs_unchanged'] is True,
                    'gate regression contract differs')
            for run in gate['runs']:
                require(run['status'] == 'passed' and run['exit_code'] == 0, 'gate suite failed')
                for key in ('xml_sha256', 'log_sha256', 'simulator_sha256'):
                    has_hash(run[key], name + ':' + key)
                xml = ET.fromstring(read('candidate/' + GATES + name + '/' + run['suite'] + '/results.xml'))
                cases = list(xml.iter('testcase'))
                require(len(cases) == run['passed'] and all(not list(c) for c in cases), 'gate XML failure')
    for suite in ('default', 'boundary'):
        for key in ('gate_vcd_sha256', 'rtl_vcd_sha256'):
            has_hash(comp['comparisons'][suite][key], suite + ':' + key)
    has_hash(comp['comparisons']['identity']['uart_trace_sha256'], 'identity UART trace')
    has_hash(comp['comparisons']['sequence']['hold_last_trace_sha256'], 'sequence hold trace')
    # The small fixed receipt anchors above prevent an edited pass summary from
    # redefining this packet. Also require their retained evidence payloads.
    for path in ANCHORS:
        doc = document(path)
        require(doc['status'] == 'passed', 'retained qualification failed: ' + path)
    formal = document('experiments/identity_formal/evidence/run-01/result.json')
    require(formal['actual_rtl_sha256'] == RTL and formal['proof']['status'] == 'passed' and
            len(formal['witnesses']) == 6 and len(formal['controls']) == 2, 'formal scope differs')
    def recorded_payloads(obj):
        if isinstance(obj, dict):
            for key, value in obj.items():
                if key in ('log_sha256', 'script_sha256', 'qualification_sha256', 'result_sha256',
                           'linux_result_sha256', 'verification_sha256', 'trace_sha256', 'console_sha256'):
                    has_hash(value, key)
                elif isinstance(value, (dict, list)):
                    recorded_payloads(value)
        elif isinstance(obj, list):
            for value in obj:
                recorded_payloads(value)
    for path in ANCHORS:
        recorded_payloads(document(path))
    return dict(status='passed', schema=SCHEMA, files=len(files),
                candidate_rtl_sha256=RTL, netlist_sha256=q['netlist_sha256'],
                physical_metric_checks=28, official_prechecks=9, gate_tests=11,
                physical_audit_files=len(audit['evidence']), precheck_artifacts=len(pc['artifacts']),
                scope='Offline byte integrity and recorded qualification binding; no fresh CAD, simulation, SDF, board or silicon test.')


def write_bundle(path, manifest, blobs):
    with path.open('xb') as raw, gzip.GzipFile(fileobj=raw, mode='wb', filename='', mtime=0, compresslevel=6) as gz:
        with tarfile.open(fileobj=gz, mode='w|', format=tarfile.USTAR_FORMAT) as archive:
            data = encode(manifest)
            member = tarfile.TarInfo('manifest.json'); member.size = len(data); member.mode = 0o644
            archive.addfile(member, io.BytesIO(data))
            for value, source in sorted(blobs.items()):
                member = tarfile.TarInfo('blobs/' + value)
                member.size = source.stat().st_size; member.mode = 0o644
                with source.open('rb') as stream:
                    archive.addfile(member, stream)


class BoundArchive:
    """Hash the compressed bytes actually parsed, retaining file identity."""
    def __init__(self, path):
        self.path = Path(path)
        self.hash = hashlib.sha256()

    @staticmethod
    def identity(info):
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)

    def __enter__(self):
        self.stream = self.path.open('rb')
        self.before = self.identity(os.fstat(self.stream.fileno()))
        return self

    def read(self, size=-1):
        data = self.stream.read(size)
        self.hash.update(data)
        return data

    def assert_unchanged(self):
        require(self.identity(self.path.stat()) == self.before, 'archive changed during verification')

    def __exit__(self, kind, value, traceback):
        try:
            if kind is None:
                while self.read(1024 * 1024):
                    pass
                require(self.identity(os.fstat(self.stream.fileno())) == self.before,
                        'open archive changed during verification')
                self.assert_unchanged()
        finally:
            self.stream.close()


def scan_bundle(bundle, blob_output=None, expected_manifest=None):
    metadata, seen, manifest = {}, set(), None
    binding = BoundArchive(bundle)
    with binding, tarfile.open(fileobj=binding, mode='r|gz') as archive:
        for member in archive:
            require(member.isfile() and member.name not in seen, 'duplicate or nonregular tar member')
            seen.add(member.name)
            source = archive.extractfile(member)
            if manifest is None:
                require(member.name == 'manifest.json' and member.size <= 32 * 1024 * 1024,
                        'manifest must be first and bounded')
                manifest_bytes = source.read()
                if expected_manifest is not None:
                    require(manifest_bytes == Path(expected_manifest).read_bytes(), 'published manifest differs')
                manifest = validate_manifest(decode(manifest_bytes))
                expected = {}
                for item in manifest['files'].values():
                    name = 'blobs/' + item['sha256']
                    require(name not in expected or expected[name] == item['bytes'], 'conflicting blob length')
                    expected[name] = item['bytes']
                metadata_hashes = {e['sha256'] for n, e in manifest['files'].items()
                                   if n.endswith(('.json', '.xml')) and e['bytes'] <= 32 * 1024 * 1024}
                continue
            require(member.name in expected and member.size == expected[member.name], 'unexpected member/length')
            value = member.name[6:]
            target = (blob_output / value).open('xb') if blob_output else None
            h, chunks = hashlib.sha256(), []
            try:
                for block in iter(lambda: source.read(1024 * 1024), b''):
                    h.update(block)
                    if target:
                        target.write(block)
                    if value in metadata_hashes:
                        chunks.append(block)
            finally:
                if target:
                    target.close()
            require(h.hexdigest() == value, 'blob digest differs: ' + member.name)
            if value in metadata_hashes:
                metadata[value] = b''.join(chunks)
    require(manifest is not None and seen == {'manifest.json'} | set(expected), 'incomplete archive')
    report = check_results(manifest, lambda name: metadata[manifest['files'][name]['sha256']])
    binding.assert_unchanged()
    report.update(bundle_sha256=binding.hash.hexdigest(), manifest_sha256=hashlib.sha256(encode(manifest)).hexdigest())
    return manifest, report


def new_directory(path):
    path = Path(path).absolute()
    require(not path.exists() and not path.is_symlink(), 'preserve existing output: ' + str(path))
    require(all(not p.is_symlink() for p in path.parents), 'output parent is a symlink')
    path.mkdir(parents=True, exist_ok=False)
    return path


def build(candidate, output, pdk_license):
    candidate = candidate.resolve()
    inventory = selection(candidate, pdk_license)
    manifest = dict(schema=SCHEMA, candidate_rtl_sha256=RTL,
        original_path_map={ORIGINAL + '/': 'candidate/'}, files=inventory.files,
        selection=dict(experiment_trees=list(EXPERIMENTS), build_trees='identity-* and bringup-candidate-20261030-01',
            full_physical='All 107 audit-bound files, final exports and run-level receipts; intermediate successful-stage scratch omitted.',
            excluded='Only .git, Python caches and unaudited full-flow stage scratch. Failed attempts are included.',
            links='Original target strings retained; target bytes materialized as independent regular files for safe offline restoration.'),
        limits=['Historical recorded absolute paths are provenance, not portable execution commands.',
                'No container images, complete PDK, external CAD executables or kernel build volume.',
                'Functional gate simulations lack SDF; extracted STA has three cell PVT corners and nominal RC.',
                'This packet retains candidate qualification; later main adapter/integration runs belong in a separate release supplement.'])
    validate_manifest(manifest)
    check_results(manifest, lambda n: inventory.blobs[inventory.files[n]['sha256']].read_bytes())
    output = new_directory(output)
    write_bundle(output / ARCHIVE, manifest, inventory.blobs)
    _, report = scan_bundle(output / ARCHIVE)
    report.update(archive_bytes=(output / ARCHIVE).stat().st_size,
                  logical_bytes=sum(e['bytes'] for e in inventory.files.values()),
                  unique_blob_bytes=sum(p.stat().st_size for p in inventory.blobs.values()))
    (output / MANIFEST).write_bytes(encode(manifest))
    (output / 'package-receipt.json').write_bytes(encode(report))
    (output / 'SHA256SUMS').write_text(''.join(sha(output / n) + '  ' + n + '\n'
        for n in (ARCHIVE, MANIFEST, 'package-receipt.json')))
    return report


def restore(bundle, output, expected_manifest):
    output = new_directory(output)
    blobs = output / '.blobs'; blobs.mkdir()
    manifest, report = scan_bundle(bundle, blobs, expected_manifest)
    for name, item in sorted(manifest['files'].items()):
        target = output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with (blobs / item['sha256']).open('rb') as source, target.open('xb') as stream:
            shutil.copyfileobj(source, stream)
        target.chmod(item['mode'])
    shutil.rmtree(blobs)
    (output / MANIFEST).write_bytes(encode(manifest))
    report['restored'] = verify_restored(output, expected_manifest)
    (output / 'restore-receipt.json').write_bytes(encode(report))
    return report


def verify_restored(output, expected_manifest):
    output = Path(output).absolute()
    require(not output.is_symlink() and all(not p.is_symlink() for p in output.parents), 'linked restore root')
    manifest_path = output / MANIFEST
    require(not manifest_path.is_symlink(), 'linked manifest')
    require(manifest_path.read_bytes() == Path(expected_manifest).read_bytes(), 'published manifest differs')
    manifest = validate_manifest(decode(manifest_path.read_bytes()))
    for name, item in manifest['files'].items():
        path = output / name
        require(not path.is_symlink() and all(not p.is_symlink() for p in path.parents) and path.is_file(),
                'missing/linked restored file: ' + name)
        require(path.stat().st_size == item['bytes'] and sha(path) == item['sha256'], 'restored bytes differ: ' + name)
        require(stat.S_IMODE(path.stat().st_mode) == item['mode'], 'restored mode differs: ' + name)
    return check_results(manifest, lambda n: (output / n).read_bytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    make = commands.add_parser('build')
    make.add_argument('--candidate', type=Path, required=True)
    make.add_argument('--pdk-license', type=Path, required=True)
    make.add_argument('--output', type=Path, required=True)
    for command in ('verify', 'restore'):
        sub = commands.add_parser(command)
        sub.add_argument('--bundle', type=Path, required=True)
        sub.add_argument('--manifest', type=Path, required=True, help='Separately published, source-bound manifest')
        if command == 'restore':
            sub.add_argument('--output', type=Path, required=True)
    restored = commands.add_parser('verify-restored')
    restored.add_argument('--output', type=Path, required=True)
    restored.add_argument('--manifest', type=Path, required=True)
    args = parser.parse_args()
    if args.command == 'build':
        report = build(args.candidate, args.output, args.pdk_license)
    elif args.command == 'restore':
        report = restore(args.bundle, args.output, args.manifest)
    elif args.command == 'verify-restored':
        report = verify_restored(args.output, args.manifest)
    else:
        _, report = scan_bundle(args.bundle, expected_manifest=args.manifest)
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
