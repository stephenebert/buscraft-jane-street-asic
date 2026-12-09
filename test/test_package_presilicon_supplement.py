"""Integrity and preservation checks; never run silicon experiments."""
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
import zipfile

SPEC = importlib.util.spec_from_file_location(
    'presilicon_packager', Path(__file__).resolve().parents[1] /
    'tools/package_presilicon_supplement.py')
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)


class PackageGuards(unittest.TestCase):
    def test_unsafe_paths_rejected(self):
        for name in ('', '/tmp/file', '../escape', 'a/../b', 'a//b', './file',
                     'a\\b', 'a\0b', 'directory/'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                M.safe_name(name)

    def test_historical_reference_rebases_only_build(self):
        self.assertEqual(M.normalized_reference('/old/root/build/run/x'), 'build/run/x')
        for name in ('/etc/passwd', '/old/build/../escape', '/old/build/x/build/y'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                M.normalized_reference(name)

    def test_file_corruption_and_missing_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'receipt').write_bytes(b'original')
            sha = M.digest(b'original')
            self.assertEqual(M.checked_file(root, 'receipt', sha), b'original')
            (root / 'receipt').write_bytes(b'corrupted')
            with self.assertRaisesRegex(ValueError, 'SHA-256 mismatch'):
                M.checked_file(root, 'receipt', sha)
            with self.assertRaises(ValueError):
                M.checked_file(root, 'missing', sha)

    def test_file_and_parent_symlinks_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'real').mkdir()
            (root / 'real/file').write_bytes(b'x')
            (root / 'link').symlink_to(root / 'real/file')
            (root / 'directory').symlink_to(root / 'real', target_is_directory=True)
            for name in ('link', 'directory/file'):
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'Symlink'):
                    M.checked_file(root, name)

    def test_payload_conflicts_rejected(self):
        payload = M.Payload()
        payload.add('a', b'x', 'source')
        payload.add('a', b'x', 'same')
        with self.assertRaisesRegex(ValueError, 'Conflicting'):
            payload.add('a', b'y', 'changed')

    def test_zip_deterministic_and_verified(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            files = {'b/data': b'b' * 1000, 'a': b'a'}
            M.write_zip(root / 'one.zip', files)
            M.write_zip(root / 'two.zip', dict(reversed(list(files.items()))))
            self.assertEqual((root / 'one.zip').read_bytes(), (root / 'two.zip').read_bytes())
            with self.assertRaises(FileExistsError):
                M.write_zip(root / 'one.zip', files)

    def test_zip_unexpected_and_wrong_bytes_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'bad.zip'
            with zipfile.ZipFile(path, 'w') as archive:
                archive.writestr('unexpected', b'x')
            with self.assertRaisesRegex(ValueError, 'unexpected'):
                M.verify_zip(path, {'expected': b'x'})
            with self.assertRaisesRegex(ValueError, 'content mismatch'):
                M.verify_zip(path, {'unexpected': b'y'})

    def test_existing_output_preserved_before_git_access(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            output = root / 'existing'
            output.mkdir()
            (output / 'keep').write_bytes(b'unchanged')
            with self.assertRaisesRegex(ValueError, 'Output already exists'):
                M.package(root / 'non-repository', root, output)
            self.assertEqual((output / 'keep').read_bytes(), b'unchanged')

    def test_uncommitted_source_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            subprocess.run(['git', 'init', '-q', str(root)], check=True)
            (root / 'selected').write_bytes(b'committed')
            M.git(root, 'add', 'selected')
            M.git(root, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                  '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture')
            commit = M.git(root, 'rev-parse', 'HEAD').decode().strip()
            self.assertEqual(M.committed_blob(root, commit, 'selected'), b'committed')
            (root / 'selected').write_bytes(b'uncommitted')
            with self.assertRaisesRegex(ValueError, 'differs from committed HEAD'):
                M.committed_blob(root, commit, 'selected')
            (root / 'untracked').write_bytes(b'x')
            with self.assertRaises(ValueError):
                M.committed_blob(root, commit, 'untracked')


if __name__ == '__main__':
    unittest.main()
