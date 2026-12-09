"""Ensure evidence survives failed checks and stays bound to the checkout."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest


class EvidencePackageTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'tools').mkdir()
        shutil.copy(Path(__file__).resolve().parents[1] / 'tools/package_hosted_evidence.py', self.root / 'tools')
        subprocess.run(['git', 'init', '-q', str(self.root)], check=True)
        subprocess.run(['git', 'add', 'tools'], cwd=self.root, check=True)
        subprocess.run(['git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture'], cwd=self.root, check=True)
        self.sha = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=self.root, text=True).strip()
        self.env = dict(os.environ, GITHUB_SHA=self.sha, GITHUB_REPOSITORY='owner/private', GITHUB_RUN_ID='123', GITHUB_RUN_ATTEMPT='1', HOSTED_STEPS=json.dumps({'precheck': {'outcome': 'failure'}}))

    def run_package(self, *args):
        return subprocess.run([sys.executable, str(self.root / 'tools/package_hosted_evidence.py'), *args], cwd=self.root, env=self.env, capture_output=True, text=True)

    def test_retains_failed_test_and_hashes_exact_bytes(self):
        reports = self.root / 'tt/precheck/reports'
        reports.mkdir(parents=True)
        (reports / 'results.xml').write_text('<testsuite><testcase><failure/></testcase></testsuite>')
        self.assertEqual(self.run_package('--probe').returncode, 0)
        result = self.run_package()
        self.assertEqual(result.returncode, 0, result.stderr)
        out = self.root / 'build/hosted-evidence'
        record = json.loads((out / 'run-receipt.json').read_text())
        self.assertEqual(record['steps']['precheck']['outcome'], 'failure')
        self.assertIn('runs/wokwi', record['missing_paths'])
        with tarfile.open(out / 'hosted-evidence.tar.gz') as archive:
            self.assertEqual(archive.extractfile('tt/precheck/reports/results.xml').read(), (reports / 'results.xml').read_bytes())
        for line in (out / 'SHA256SUMS').read_text().splitlines():
            expected, name = line.split('  ')
            self.assertEqual(hashlib.sha256((out / name).read_bytes()).hexdigest(), expected)

    def test_rejects_different_checkout(self):
        self.env['GITHUB_SHA'] = '0' * 40
        self.assertNotEqual(self.run_package('--probe').returncode, 0)

    def test_rejects_link_to_external_file(self):
        (self.root / 'src').mkdir()
        (self.root / 'src/link').symlink_to(self.root / 'tools/package_hosted_evidence.py')
        self.assertNotEqual(self.run_package().returncode, 0)

    def test_rejects_candidate_directory_link(self):
        (self.root / 'src').symlink_to(self.root / 'tools', target_is_directory=True)
        self.assertNotEqual(self.run_package().returncode, 0)

    def test_rejects_parent_directory_link(self):
        (self.root / 'tt').symlink_to(self.root / 'tools', target_is_directory=True)
        self.assertNotEqual(self.run_package().returncode, 0)


if __name__ == '__main__':
    unittest.main()
