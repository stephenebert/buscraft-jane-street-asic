# SPDX-License-Identifier: Apache-2.0
"""CLI failures, archive checks and test imports stay reliable across Python modes."""
import ast
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
MODES = (((), None), (('-O',), None), (('-OO',), None), ((), '1'), ((), '2'))
RESTORERS = (
    ('experiments/clock_envelope/restore.py', 'clock_envelope'),
    ('experiments/clock_margin/restore.py', 'clock_margin'),
    ('experiments/asic_board_loader/check_profile_evidence.py', 'board_profile_selection'),
)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value) + '\n')


def archive_bytes(entries):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode='w:gz') as archive:
        for name, kind in entries:
            member = tarfile.TarInfo(name)
            if kind == 'file':
                data = b'fixture payload'
                member.size = len(data)
                archive.addfile(member, io.BytesIO(data))
            else:
                member.type = {'symlink': tarfile.SYMTYPE, 'hardlink': tarfile.LNKTYPE,
                               'fifo': tarfile.FIFOTYPE}[kind]
                member.linkname = '../outside'
                archive.addfile(member)
    return stream.getvalue()


def run_python(mode, *arguments):
    flags, optimize = mode
    env = os.environ.copy()
    env.pop('PYTHONOPTIMIZE', None)
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    if optimize is not None:
        env['PYTHONOPTIMIZE'] = optimize
    return subprocess.run([sys.executable, '-B', *flags, *map(str, arguments)],
                          cwd=ROOT, env=env, text=True, capture_output=True, timeout=60)


def run_fixture(mode, script, root, *arguments):
    command = ('import importlib.util, sys; from pathlib import Path; '
               'spec=importlib.util.spec_from_file_location("review_fixture", sys.argv[1]); '
               'module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module); '
               'module.ROOT=Path(sys.argv[2]); sys.argv=[sys.argv[1], *sys.argv[3:]]; module.main()')
    return run_python(mode, '-c', command, ROOT / script, root, *arguments)


class SavedRestorerControls(unittest.TestCase):
    def test_wrong_archive_digest_never_emits_a_passing_receipt(self):
        for script, result_name in RESTORERS:
            for mode in MODES:
                with self.subTest(script=script, mode=mode), tempfile.TemporaryDirectory() as folder:
                    root = Path(folder)
                    data = archive_bytes([('fixture.txt', 'file')])
                    (root / 'fixture.tar.gz').write_bytes(data)
                    write_json(root / ('results/' + result_name + '.json'), {
                        'evidence': {'path': 'fixture.tar.gz', 'sha256': '0' * 64, 'bytes': len(data)}})
                    output = root / 'output'
                    result = run_fixture(mode, script, root, '--output', output)
                    self.assertNotEqual(result.returncode, 0, result.stdout)
                    self.assertFalse(output.exists(), result.stdout + result.stderr)
                    if mode != MODES[0]:
                        self.assertIn('Python optimization is forbidden', result.stderr)

    def test_matching_archive_hash_does_not_permit_path_escape(self):
        for script, result_name in (RESTORERS[0], RESTORERS[2]):
            for mode in MODES:
                with self.subTest(script=script, mode=mode), tempfile.TemporaryDirectory() as folder:
                    root = Path(folder)
                    data = archive_bytes([('../outside', 'file')])
                    (root / 'fixture.tar.gz').write_bytes(data)
                    write_json(root / ('results/' + result_name + '.json'), {
                        'evidence': {'path': 'fixture.tar.gz', 'sha256': digest(data), 'bytes': len(data)}})
                    output = root / 'output'
                    result = run_fixture(mode, script, root, '--output', output)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse((output / 'outside').exists())
                    self.assertFalse((output / 'verification.json').exists())

    def test_imported_saved_decoder_also_refuses_optimization(self):
        command = ('from pathlib import Path; '
                   'from experiments.asic_board_loader.check_profile_evidence import check_saved; '
                   'check_saved(Path("missing-packet"), Path("missing-output"))')
        for mode in MODES[1:]:
            with self.subTest(mode=mode):
                result = run_python(mode, '-c', command)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('Python optimization is forbidden', result.stderr)


class StalledHostArchiveControls(unittest.TestCase):
    def test_valid_package_and_restore_still_work_in_all_modes(self):
        for mode in MODES:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                source = root / 'source'
                source.mkdir()
                (source / 'observation.txt').write_bytes(b'unchanged observation')
                archive, index, output = (root / name for name in ('evidence.tar.gz', 'index.json', 'restore'))
                script = ROOT / 'experiments/stalled_host/evidence.py'
                packed = run_python(mode, script, 'package', '--folder', source, '--archive', archive, '--index', index)
                self.assertEqual(packed.returncode, 0, packed.stderr)
                restored = run_python(mode, script, 'restore', '--archive', archive, '--index', index, '--destination', output)
                self.assertEqual(restored.returncode, 0, restored.stderr)
                self.assertEqual((output / 'source/observation.txt').read_bytes(), b'unchanged observation')

    def test_invalid_archives_fail_in_all_modes(self):
        cases = ('hash', 'parent-path', 'symlink', 'hardlink', 'fifo', 'duplicate', 'inventory')
        for case in cases:
            for mode in MODES:
                with self.subTest(case=case, mode=mode), tempfile.TemporaryDirectory() as folder:
                    root = Path(folder)
                    entries = [('source/value.txt', 'file')]
                    if case == 'parent-path': entries = [('source/../../outside', 'file')]
                    if case in ('symlink', 'hardlink', 'fifo'): entries = [('source/value.txt', case)]
                    if case == 'duplicate': entries *= 2
                    data = archive_bytes(entries)
                    archive, index, output = (root / name for name in ('evidence.tar.gz', 'index.json', 'restore'))
                    archive.write_bytes(data)
                    write_json(index, {'root': 'source', 'archive_sha256': '0' * 64 if case == 'hash' else digest(data),
                                       'archive_bytes': len(data), 'files': {'value.txt': '0' * 64}})
                    result = run_python(mode, ROOT / 'experiments/stalled_host/evidence.py', 'restore',
                                        '--archive', archive, '--index', index, '--destination', output)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse((root / 'outside').exists())


class SdkArchiveControls(unittest.TestCase):
    def test_download_identity_and_archive_checks_survive_optimization(self):
        cases = ('valid', 'hash', 'sdk-source-hash', 'parent-path', 'symlink', 'hardlink', 'fifo', 'duplicate')
        for case in cases:
            for mode in MODES:
                with self.subTest(case=case, mode=mode), tempfile.TemporaryDirectory() as folder:
                    root = Path(folder)
                    entries = [('sdk/value.txt', 'file')]
                    if case == 'parent-path': entries = [('../outside', 'file')]
                    if case in ('symlink', 'hardlink', 'fifo'): entries = [('sdk/value.txt', case)]
                    if case == 'duplicate': entries *= 2
                    data = archive_bytes(entries)
                    archive = root / 'source.tar.gz'
                    archive.write_bytes(data)
                    sources = []
                    if case == 'sdk-source-hash':
                        source = root / 'sdk.py'
                        source.write_bytes(b'unexpected source')
                        sources = [{'title': 'SDK fixture', 'raw_url': source.as_uri(), 'path': 'sdk.py', 'sha256': '0' * 64}]
                    write_json(root / 'demo/asic-startup/sources.json', {'sources': sources})
                    write_json(root / 'demo/asic-bringup/sdk-additional-sources.json', [])
                    write_json(root / 'demo/asic-bringup/microcotb-source.json', {
                        'url': archive.as_uri(), 'sha256': '0' * 64 if case == 'hash' else digest(data)})
                    output = root / 'output'
                    result = run_fixture(mode, 'experiments/asic_board_loader/prepare_sdk.py', root, '--output', output)
                    if case == 'valid':
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertTrue((output / 'download-receipt.json').is_file())
                        self.assertEqual((output / 'sdk/value.txt').read_bytes(), b'fixture payload')
                    else:
                        self.assertNotEqual(result.returncode, 0)
                        self.assertFalse((output / 'download-receipt.json').exists())
                    self.assertFalse((root / 'outside').exists())


class HostedAuditExitStatus(unittest.TestCase):
    def test_failed_audit_returns_nonzero_and_retains_failure_json(self):
        for mode in MODES:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                downloads = root / 'downloads'
                downloads.mkdir()
                output = root / 'audit.json'
                result = run_python(mode, ROOT / 'tools/audit_hosted_download.py', '--downloads', downloads,
                                    '--run-records', root, '--extracted', root / 'extracted',
                                    '--extract', '--output', output)
                self.assertEqual(result.returncode, 1, result.stderr)
                audit = json.loads(output.read_text())
                self.assertEqual(audit['status'], 'failed')
                self.assertTrue(audit['errors'])
                self.assertEqual(json.loads(result.stdout), audit)


class TestImportPortability(unittest.TestCase):
    @staticmethod
    def collisions(source, suffix):
        """Inspect imports and embedded module commands in every runnable file."""
        references = []
        if suffix == '.py':
            tree = ast.parse(source)
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and (node.module or '').split('.')[0] == 'test':
                    references.append(node.lineno)
                elif isinstance(node, ast.Import):
                    references.extend(node.lineno for item in node.names
                                      if item.name.startswith('test.'))
                elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                    if re.search(r'\btest\.(?:test_\w+|prehardware_reset)(?:\b|\.)', node.value):
                        references.append(node.lineno)
        else:
            references = [number for number, line in enumerate(source.splitlines(), 1)
                          if re.search(r'\btest\.(?:test_\w+|prehardware_reset)(?:\b|\.)', line)]
        return sorted(set(references))

    def test_every_tracked_runnable_file_avoids_stdlib_test_imports(self):
        names = subprocess.check_output(['git', 'ls-files', '-z'], cwd=ROOT).decode().split('\0')
        violations = []
        for name in names:
            path = ROOT / name
            if path.suffix not in ('.py', '.sh', '.yml', '.yaml'):
                continue
            # Captured source/evidence is immutable historical input, not an entrypoint.
            if any(part in ('evidence', 'baseline', 'frozen') for part in path.relative_to(ROOT).parts):
                continue
            violations.extend('%s:%d' % (name, line)
                              for line in self.collisions(path.read_text(), path.suffix))
        self.assertEqual(violations, [])

    def test_import_guard_catches_new_imports_and_embedded_commands(self):
        package = 'test'
        for source, suffix in (
                ('from %s import test_new\n' % package, '.py'),
                ('from %s.fixture import helper\n' % package, '.py'),
                ('import %s.test_new\n' % package, '.py'),
                ('command = ["-m", "unittest", "%s.test_new"]\n' % package, '.py'),
                ('python -m unittest %s.test_new\n' % package, '.sh'),
                ('run: python -m unittest %s.test_new\n' % package, '.yaml')):
            with self.subTest(source=source):
                self.assertEqual(self.collisions(source, suffix), [1])
        self.assertEqual(self.collisions('from historical_rtl_fixture import helper\n', '.py'), [])

    def test_local_fixtures_do_not_resolve_through_stdlib_test_package(self):
        with tempfile.TemporaryDirectory() as folder:
            shadow = Path(folder) / 'test'
            shadow.mkdir()
            (shadow / '__init__.py').write_text('fixture_marker = "stdlib-test-package"\n')
            command = """
import importlib.util, sys, unittest
from pathlib import Path
root, shadow = map(Path, sys.argv[1:])
sys.path.insert(0, str(shadow))
import test
assert test.fixture_marker == 'stdlib-test-package'
sys.path.insert(0, str(root / 'test'))
for name in ('test_flex_submission_binding', 'test_package_flex_release', 'test_optimized_evidence_guards',
             'test_acquisition_runtime', 'test_buscraft40_recovery', 'historical_recovery_fixture',
             'test_build_clock', 'test_hosted_workspace', 'test_routing_submission_binding',
             'test_package_routing_release', 'test_max31855_cleanup', 'test_max31855_fault_display',
             'test_max31855_repair'):
    __import__(name)
for index, name in enumerate(('experiments/hardware_physical/test_recover_precheck.py',
                             'experiments/formal_current40/test_run.py',
                             'experiments/max31855_clock40/test_clock40.py',
                             'experiments/checksum_recovery/test_audit.py',
                             'experiments/clock40_recovery/test_migration.py',
                             'experiments/reset_qualification/run_gates.py')):
    spec = importlib.util.spec_from_file_location('portable_fixture_%d' % index, root / name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
spec = importlib.util.spec_from_file_location('recovery_fixture', root / 'experiments/stalled_host_linux/test_reproduce.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
suite = unittest.TestSuite([module.ReviewerEntryControls('test_cached_recovery_requires_explicit_opt_in_and_separate_receipts')])
result = unittest.TextTestRunner().run(suite)
assert test.fixture_marker == 'stdlib-test-package'
raise SystemExit(0 if result.wasSuccessful() else 1)
"""
            result = run_python(MODES[0], '-c', command, ROOT, folder)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('Ran 1 test', result.stderr)


if __name__ == '__main__':
    unittest.main()
