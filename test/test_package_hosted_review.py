"""Exercise review packaging with real Git objects and round-tripped ZIP bytes."""
# SPDX-License-Identifier: Apache-2.0
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from tools import package_hosted_review as packager


class ReviewPackageTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.root = self.work / 'source'
        self.root.mkdir()
        self.receipts = self.work / 'receipts'
        self.receipts.mkdir()
        self.output = self.work / 'review.zip'
        self.overleaf = 'results/overleaf_export_20261017.json'
        self.source_zip = 'docs/buscraft-writeup-source.zip'
        self.addCleanup(patch.stopall)
        patch.object(packager, 'ROOT', self.root).start()
        self.git('init', '-q')
        for name in set(packager.SOURCE_FILES) | set(packager.MAX31855_FILES):
            self.write(self.root, name, ('fixture: ' + name + '\n').encode())
        self.write(self.root, 'docs/figures/example.svg', b'<svg/>')
        self.write(self.root, self.source_zip, b'captured write-up source bytes')
        self.pdf = b'%PDF-1.4\nfixture\n'
        self.write(self.root, 'docs/submission-writeup.pdf', self.pdf)
        export = {'pdf': {'path': 'docs/submission-writeup.pdf', **self.identity(self.pdf)}}
        self.default_receipt = 'results/fixture_buscraft_pages_export.json'
        for suffix in ('hosted_update', 'accessibility_update', 'final_alignment'):
            self.write_json(self.root, f'results/fixture_{suffix}.json', {})
        for name in (self.default_receipt, self.overleaf):
            self.write_json(self.root, name, export)
        # Negative numerical results are data to preserve, not an acceptance
        # condition that a documentation packager should silently rewrite.
        self.sensor = {'execution_integrity': True, 'prediction_matched': False,
                       'prediction_errors': ['retained ambient prediction']}
        self.write_json(self.root, 'results/max31855_clean_reproduction.json', self.sensor)
        run = {'id': packager.RUN, 'head_sha': packager.BUILD,
               'status': 'completed', 'conclusion': 'success'}
        receipt = {'commit': packager.BUILD, 'run_id': str(packager.RUN)}
        receipt_data = self.write_json(self.receipts, 'downloads/run-receipt.json', receipt)
        self.write_json(self.receipts, 'run.json', run)
        for name in ('jobs.json', 'annotations.json'):
            self.write_json(self.receipts, name, [])
        self.write(self.receipts, 'logs.zip', b'retained log archive')
        self.write(self.receipts, 'logs/verify/9_Run official gate tests on local package.txt',
                   b'retained gate log')
        self.write_json(self.receipts, 'downloads/transport-probe.json', {})
        review_name = 'results/hosted_flex_v3/independent-review.json'
        review_data = self.write_json(self.root, review_name, {'fixture': True})
        external = self.identity(b'external hosted evidence')
        self.hosted = {
            'status': 'passed_with_documented_limits', 'run_id': packager.RUN,
            'build_source_commit': packager.BUILD, 'build_source_tree': 'a' * 40,
            'engineering_baseline': packager.BASELINE,
            'run_url': 'https://example.invalid/run',
            'reviews': {review_name: self.identity(review_data)},
            'assets': {'hosted-evidence.tar.gz': external,
                       'run-receipt.json': self.identity(receipt_data),
                       'release_tag': 'historical-evidence', 'draft': True},
            'limits': ['Functional gates without SDF'],
        }
        self.write_json(self.root, 'results/hosted_flex_v3.json', self.hosted)
        sums = ''.join(self.hosted['assets'][name]['sha256'] + '  ' + name + '\n'
                       for name in ('hosted-evidence.tar.gz', 'run-receipt.json'))
        self.write(self.receipts, 'downloads/SHA256SUMS', sums.encode())
        self.commit()

    @staticmethod
    def identity(data):
        return {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}

    @staticmethod
    def write(root, name, data):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return data

    def write_json(self, root, name, value):
        return self.write(root, name, (json.dumps(value) + '\n').encode())

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.root, text=True).strip()

    def commit(self):
        self.git('add', '-A')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                 'commit', '-qm', 'fixture')
        self.commit_id = self.git('rev-parse', 'HEAD')

    def package(self, **kwargs):
        return packager.package(self.commit_id, self.receipts, self.output, **kwargs)

    def test_sensor_and_overleaf_bytes_survive_round_trip(self):
        result = self.package(document_receipt=self.overleaf,
                              include_max31855=True, writeup_source=self.source_zip)
        self.assertTrue(result['round_trip_verified'])
        with zipfile.ZipFile(self.output) as archive:
            manifest = json.loads(archive.read('MANIFEST.json'))
            self.assertEqual(set(archive.namelist()), set(manifest['files']) | {'MANIFEST.json'})
            for name, expected in manifest['files'].items():
                self.assertEqual(self.identity(archive.read(name)), expected, name)
            for name in packager.MAX31855_FILES:
                self.assertEqual(archive.read('source/' + name), (self.root / name).read_bytes())
            self.assertEqual(archive.read('source/docs/submission-writeup.pdf'), self.pdf)
            self.assertEqual(json.loads(archive.read('source/results/max31855_clean_reproduction.json')),
                             self.sensor)
            source = json.loads(archive.read('SOURCE.json'))
            self.assertEqual(source['documentation_commit'], self.commit_id)
            self.assertEqual(source['document_receipt'], self.overleaf)
            self.assertEqual(source['writeup_source'], self.source_zip)

    def test_legacy_default_does_not_require_sensor_files(self):
        for name in set(packager.MAX31855_FILES) - set(packager.SOURCE_FILES):
            (self.root / name).unlink()
        self.commit()
        self.assertTrue(self.package()['round_trip_verified'])
        with zipfile.ZipFile(self.output) as archive:
            source = json.loads(archive.read('SOURCE.json'))
            self.assertEqual(source['document_receipt'], self.default_receipt)
            self.assertNotIn('max31855_clean_reproduction', source)

    def test_ambiguous_receipt_prefix_is_rejected(self):
        self.write_json(self.root, 'results/other_hosted_update.json', {})
        self.commit()
        with self.assertRaisesRegex(ValueError, 'Expected one committed hosted update receipt'):
            self.package()
        self.assertFalse(self.output.exists())

    def test_missing_new_observations_fail_closed(self):
        (self.root / 'results/max31855_clean_reproduction_evidence.tar.gz').unlink()
        self.commit()
        with self.assertRaisesRegex(ValueError, 'Missing or nonregular committed source'):
            self.package(include_max31855=True)
        self.assertFalse(self.output.exists())

    def test_missing_runtime_dependency_fails_closed(self):
        (self.root / 'demo/reviewer/install-runtime.py').unlink()
        self.commit()
        with self.assertRaisesRegex(ValueError, 'Missing or nonregular committed source'):
            self.package(include_max31855=True)

    def test_stale_export_receipt_is_rejected(self):
        self.write(self.root, 'docs/submission-writeup.pdf', self.pdf + b'changed')
        self.commit()
        with self.assertRaisesRegex(ValueError, 'Document export identity differs'):
            self.package(document_receipt=self.overleaf, include_max31855=True)

    def test_linked_writeup_source_is_rejected(self):
        path = self.root / self.source_zip
        path.unlink()
        path.symlink_to(self.work / 'outside.zip')
        self.commit()
        with self.assertRaisesRegex(ValueError, 'Missing or nonregular committed source'):
            self.package(writeup_source=self.source_zip)

    def test_sensor_option_keeps_hosted_identity_requirement(self):
        self.hosted['build_source_commit'] = '0' * 40
        self.write_json(self.root, 'results/hosted_flex_v3.json', self.hosted)
        self.commit()
        with self.assertRaisesRegex(ValueError, 'Unexpected audited result identity or outcome'):
            self.package(document_receipt=self.overleaf, include_max31855=True)


if __name__ == '__main__':
    unittest.main()
