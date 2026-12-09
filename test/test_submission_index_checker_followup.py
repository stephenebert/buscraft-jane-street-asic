"""New evidence families retain their sources, outcomes and historical scope."""
import copy
import errno
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import tarfile
import tempfile
import unittest
import xml.etree.ElementTree as ET

from tools import check_submission_index as index
from tools import check_checker_followup_index as followup
from tools.retained_source_versions import RETAINED

ROOT = Path(__file__).resolve().parents[1]


class CheckerFollowupIndexTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = index.read_json(ROOT / 'docs/submission-evidence.json')
        paths = {item['path'] for item in cls.manifest['artifacts'].values()}
        paths.update(path for path, _ in RETAINED.values())
        paths.update(cls.manifest['checker_followup']['documentation'])
        regression = index.read_json(ROOT / 'results/checker_followup_regressions.json')
        paths.update(regression['protected_sha256'])
        with tarfile.open(ROOT / 'results/checker_followup_regressions.tar.gz') as bundle:
            isa = json.loads(bundle.extractfile('isa-regression-01/report.json').read())
        paths.update(name[len('/work/'):] for name in isa['source_hashes'])
        cls.paths = paths

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.manifest = copy.deepcopy(self.__class__.manifest)
        for name in self.paths:
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(ROOT / name, target)
            except OSError as error:
                if error.errno != errno.EXDEV:
                    raise
                shutil.copyfile(ROOT / name, target)

    def artifact(self, key):
        item = self.manifest['artifacts'][key]
        index.check_identity(index.file_at(self.root, item['path']), item, key)
        return item

    def role(self, family, role='summary'):
        return self.manifest['artifacts'][self.manifest['checker_followup']['families'][family][role]]

    def replace(self, item, data):
        path = self.root / item['path']
        path.unlink()  # Hard links in the fixture must never modify tracked files.
        path.write_bytes(data)
        item.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())

    def change(self, family, fn):
        item = self.role(family)
        data = index.read_json(self.root / item['path'])
        fn(data)
        self.replace(item, (json.dumps(data, indent=2) + '\n').encode())

    def verify(self):
        return followup.check(self.root, self.manifest['checker_followup'], self.artifact)

    def test_retained_followup_checks_without_git_or_simulator(self):
        result = self.verify()
        self.assertEqual(result['families_checked'], 4)
        self.assertEqual(result['recorded_firmware_images'], 2509)
        self.assertFalse(result['historical_checkout_is_current_execution'])
        self.assertFalse(result['evidence_reexecuted'])
        self.assertFalse((self.root / '.git').exists())

    def test_missing_family_rejected(self):
        del self.manifest['checker_followup']['families']['loader']
        with self.assertRaisesRegex(ValueError, 'required checker follow-up family'):
            self.verify()

    def test_live_document_edits_do_not_invalidate_evidence(self):
        path = self.root / 'docs/checker-followup.md'
        path.unlink(); path.write_text('Editorial clarification.\n')
        self.verify()

    def test_missing_document_rejected(self):
        (self.root / 'docs/checker-followup.md').unlink()
        with self.assertRaisesRegex(ValueError, 'missing indexed file'):
            self.verify()

    def test_firmware_source_mutation_even_with_rehashed_artifact_rejected(self):
        item = next(item for item in self.manifest['artifacts'].values() if item['path'] == 'tools/uart_program.py')
        self.replace(item, (self.root / item['path']).read_bytes() + b'\n# executable source drift\n')
        with self.assertRaisesRegex(ValueError, 'current follow-up source differs'):
            self.verify()

    def test_missing_source_binding_rejected(self):
        self.change('firmware', lambda data: data['sources'].pop('test/test_firmware_validation.py'))
        with self.assertRaisesRegex(ValueError, 'firmware follow-up source coverage'):
            self.verify()

    def test_rehashed_firmware_count_rejected(self):
        self.change('firmware', lambda data: data['comparison'].update(images=2510))
        with self.assertRaisesRegex(ValueError, 'comparison coverage/verdict'):
            self.verify()

    def test_rehashed_firmware_failure_rejected(self):
        self.change('firmware', lambda data: data['tests'][0].update(returncode=1))
        with self.assertRaisesRegex(ValueError, 'firmware test outcomes'):
            self.verify()

    def test_rehashed_regression_count_rejected(self):
        self.change('regressions', lambda data: data['pytest'].update(tests=120))
        with self.assertRaisesRegex(ValueError, 'pytest count/verdict'):
            self.verify()

    def test_rehashed_loader_coverage_rejected(self):
        self.change('loader', lambda data: data['cases'].pop())
        # Bind its new digest in the aggregate receipt as well.
        self.change('regressions', lambda data: data['loader'].update(receipt_sha256=self.role('loader')['sha256']))
        with self.assertRaisesRegex(ValueError, 'loader follow-up coverage/verdict'):
            self.verify()

    def test_rehashed_checkout_cannot_be_labeled_current(self):
        self.change('checkout', lambda data: data.update(verified_source_commit='4f5e3b84a7ee940a887d3b6dbb57c7b962b6eec8'))
        with self.assertRaisesRegex(ValueError, 'historical checker checkout scope'):
            self.verify()

    def test_archived_loader_source_is_bound(self):
        self.change('loader', lambda data: data['source_sha256'].update({'experiments/loader_contract/run.py': '0' * 64}))
        self.change('regressions', lambda data: data['loader'].update(receipt_sha256=self.role('loader')['sha256']))
        with self.assertRaisesRegex(ValueError, 'standalone/archived evidence'):
            self.verify()

    def test_rehashed_archive_and_inventory_cannot_greenwash_failing_xml(self):
        item = self.role('regressions', 'archive')
        with tarfile.open(self.root / item['path']) as bundle:
            members = {row.name: bundle.extractfile(row).read() for row in bundle}
        xml = ET.fromstring(members['regressions.xml'])
        ET.SubElement(xml.find('testsuite/testcase'), 'failure').text = 'unexpected failure'
        members['regressions.xml'] = ET.tostring(xml)
        # Do not rely on failure to update the archive index: make all hashes consistent.
        inventory = json.loads(members['inventory.json'])
        inventory['regressions.xml'] = dict(bytes=len(members['regressions.xml']), sha256=hashlib.sha256(members['regressions.xml']).hexdigest())
        members['inventory.json'] = json.dumps(inventory).encode()
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode='w:gz') as bundle:
            for name, data in members.items():
                entry = tarfile.TarInfo(name); entry.size = len(data)
                bundle.addfile(entry, io.BytesIO(data))
        self.replace(item, buffer.getvalue())
        self.change('regressions', lambda data: data['archive'].update(item))
        with self.assertRaisesRegex(ValueError, 'inventory digest differs'):
            self.verify()

    def test_isa_mutation_cannot_be_reported_as_success(self):
        packet = followup.Packet(ROOT / 'results/checker_followup_regressions.tar.gz', 56,
                                 followup.REGRESSION_INVENTORY)
        report = copy.deepcopy(packet.json['isa-regression-01/report.json'])
        report['runs'][1]['returncode'] = 0
        with self.assertRaisesRegex(ValueError, 'ISA mutation rejection'):
            followup.isa_result(report, packet)


if __name__ == '__main__':
    unittest.main()
