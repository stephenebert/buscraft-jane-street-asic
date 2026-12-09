"""Hardware-limit links cannot be removed or greenwashed by rehashing the index."""
import copy
import errno
import hashlib
import io
import json
import os
import shutil
from pathlib import Path
import tarfile
import tempfile
import unittest

from tools import check_submission_index as index
from tools import check_hardware_limits_index as hardware
from tools.retained_source_versions import RETAINED

ROOT = Path(__file__).resolve().parents[1]


class HardwareLimitIndexTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = index.read_json(ROOT / 'docs/submission-evidence.json')
        paths = {item['path'] for item in cls.manifest['artifacts'].values()}
        paths.update(path for path, _ in RETAINED.values())
        for record in cls.manifest['records'].values():
            paths.update(record['documentation'])
        paths.update(cls.manifest['clean_rehearsal']['documentation'])
        paths.update(cls.manifest.get('checker_followup', {}).get('documentation', []))
        paths.update(cls.manifest.get('firmware_timeout', {}).get('documentation', []))
        paths.update(index.read_json(ROOT / 'results/checker_followup_regressions.json')['protected_sha256'])
        paths.update(value for key,value in cls.manifest['current_workflow'].items() if key.endswith('document'))
        with tarfile.open(ROOT / 'results/io_timing_envelope_followup_evidence.tar.gz') as archive:
            paths.update(member.name[len('source/'):] for member in archive if member.name.startswith('source/'))
        sdf = index.read_json(ROOT / 'results/sdf_inventory_followup.json')
        paths.update('experiments/sdf_inventory/' + name for name in sdf['auditor_sources'])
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

    def role(self, family, role):
        key = self.manifest['hardware_limits']['families'][family][role]
        return self.manifest['artifacts'][key]

    def replace(self, item, data):
        path = self.root / item['path']
        path.unlink()  # Do not change the original hard-linked evidence.
        path.write_bytes(data)
        item.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())

    def change_json(self, item, change):
        data = index.read_json(self.root / item['path'])
        change(data)
        self.replace(item, (json.dumps(data, indent=2) + '\n').encode())

    def verify(self):
        return index.verify(self.root, self.manifest)

    def test_no_git_or_external_tools_needed(self):
        result = self.verify()
        self.assertEqual(result['status'], 'passed')
        self.assertFalse((self.root / '.git').exists())
        self.assertEqual(result['hardware_limits']['io_observations'], 15)
        self.assertFalse(result['hardware_limits']['solver_executed'])
        self.assertFalse(result['hardware_limits']['historical_checkout_is_current_execution'])
        self.assertFalse(result['current_hardware_qualified'])
        self.assertEqual(result['baseline_rtl_locations']['src/flex_core.v'],
                         'experiments/flexibility/rtl/flex_core.v')

    def test_original_manifest_paths_remain_accepted_with_original_bytes(self):
        for item in self.manifest['artifacts'].values():
            if 'source_path' not in item:
                continue
            source = item.pop('source_path')
            target = self.root / source
            data = (self.root / item['path']).read_bytes()
            if target.exists():
                target.unlink()  # Do not overwrite a hard-linked current source.
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            item['path'] = source
        self.assertEqual(self.verify()['status'], 'passed')

    def test_relocated_core_cannot_claim_a_different_logical_source(self):
        self.manifest['artifacts']['flex_core']['source_path'] = 'src/flex_top.v'
        with self.assertRaisesRegex(ValueError, 'retained artifact source binding differs'):
            self.verify()

    def test_new_core_cannot_inherit_baseline_after_rehashing_relocated_file(self):
        item = self.manifest['artifacts']['flex_core']
        self.replace(item, (ROOT / 'src/flex_core.v').read_bytes())
        with self.assertRaisesRegex(ValueError, 'retained artifact source binding differs'):
            self.verify()

    def change_current_source(self, name, suffix=b'\n# local review change\n'):
        path = self.root / name
        data = path.read_bytes() + suffix
        path.unlink()  # Fixture sources are hard links to the working checkout.
        path.write_bytes(data)
        # Rebinding the outer file index must not bypass the archived executable
        # snapshot. Prose files need no outer identity in the current manifest.
        for item in self.manifest['artifacts'].values():
            if item['path'] == name:
                item.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())

    def test_live_prose_edits_are_reported_without_replacing_archived_prose(self):
        for name in hardware.DOCUMENTATION_SOURCES:
            self.change_current_source(name, b'\nEditorial correction.\n')
        result = self.verify()
        self.assertEqual(result['status'], 'passed')
        drift = result['hardware_limits']['documentation_drift']
        self.assertEqual({item['path'] for item in drift}, hardware.DOCUMENTATION_SOURCES)
        for item in drift:
            self.assertNotEqual(item['archived_sha256'], item['current_sha256'])
            self.assertEqual(item['current_sha256'], index.digest(self.root / item['path']))

    def test_io_executable_edit_is_rejected_even_when_outer_index_is_rehashed(self):
        self.change_current_source('experiments/io_timing_envelope/audit.py')
        with self.assertRaisesRegex(ValueError, 'current hardware-limit checker/source differs'):
            self.verify()

    def test_sdf_executable_edit_is_rejected_even_when_outer_index_is_rehashed(self):
        self.change_current_source('experiments/sdf_inventory/audit.py')
        with self.assertRaisesRegex(ValueError, 'current hardware-limit checker/source differs'):
            self.verify()

    def test_every_retained_sdf_entry_count_is_anchored(self):
        # Keep report/input hashes self-consistent: this exercises coverage after
        # the archive identity checks, rather than merely detecting edited bytes.
        for family, corrected in [('sdf', False), ('sdf_followup', True)]:
            report = index.read_json(self.root / self.role(family, 'report')['path'])
            rows = report['inventories']
            packet = type('RecordedInputs', (), {})()
            packet.files = {'inputs/' + name + '.sdf': {'bytes': row['bytes'], 'sha256': row['sha256']}
                            for name, row in rows.items()}
            packet.hash = lambda name: packet.files[name]['sha256']
            hardware.sdf_report(report, packet, correction=corrected)
            first = next(iter(rows.values()))
            for entry in hardware.SDF_ENTRIES:
                with self.subTest(family=family, entry=entry):
                    changed = copy.deepcopy(report)
                    next(iter(changed['inventories'].values()))['entries'][entry] += 1
                    with self.assertRaisesRegex(ValueError, 'recorded structural coverage differs'):
                        hardware.sdf_report(changed, packet, correction=corrected)
            for replacement in (dict(first['entries'], unsupported_count=1),
                                {name: value for name, value in first['entries'].items() if name != 'WIDTH'},
                                dict(first['entries'], WIDTH=float(first['entries']['WIDTH']))):
                changed = copy.deepcopy(report)
                next(iter(changed['inventories'].values()))['entries'] = replacement
                with self.assertRaisesRegex(ValueError, 'recorded structural coverage differs'):
                    hardware.sdf_report(changed, packet, correction=corrected)

    def test_source_policy_cannot_be_omitted(self):
        del self.manifest['hardware_limits']['source_policy']
        with self.assertRaisesRegex(ValueError, 'required hardware-limit source policy missing'):
            self.verify()

    def test_hardware_family_cannot_be_omitted(self):
        del self.manifest['hardware_limits']
        with self.assertRaisesRegex(ValueError, 'required hardware_limits'):
            self.verify()

    def test_corrected_family_cannot_be_omitted(self):
        del self.manifest['hardware_limits']['families']['io_followup']
        with self.assertRaisesRegex(ValueError, 'required hardware-limit family'):
            self.verify()

    def test_rehashed_sdf_standalone_report_cannot_drop_a_corner(self):
        self.change_json(self.role('sdf_followup', 'report'), lambda data: data['inventories'].pop(next(iter(data['inventories']))))
        with self.assertRaisesRegex(ValueError, 'standalone/archived evidence differs'):
            self.verify()

    def test_rehashed_original_sdf_report_is_bound(self):
        self.change_json(self.role('sdf', 'report'), lambda data: data.update(timing_validation=True))
        with self.assertRaisesRegex(ValueError, 'standalone/archived evidence differs'):
            self.verify()

    def test_rehashed_sdf_restoration_count_is_bound(self):
        self.change_json(self.role('sdf_followup', 'receipt'), lambda data: data.update(inventory_cases=5))
        with self.assertRaisesRegex(ValueError, 'SDF corrected restoration binding'):
            self.verify()

    def test_rehashed_io_verdict_and_receipt_cannot_claim_pass(self):
        self.change_json(self.role('io_followup', 'summary'), lambda data: data['engineering_verdict'].update(status='failed'))
        with self.assertRaisesRegex(ValueError, 'engineering verdict differs'):
            self.verify()

    def test_rehashed_io_receipt_cannot_claim_solver_execution(self):
        self.change_json(self.role('io_followup', 'receipt'), lambda data: data.update(solver_executed=True))
        with self.assertRaisesRegex(ValueError, 'standalone/archived evidence differs'):
            self.verify()

    def test_historical_checkout_cannot_be_relabeled_current(self):
        item = self.manifest['artifacts'][self.manifest['hardware_limits']['historical_checkout']]
        self.change_json(item, lambda data: data.update(verified_source_commit='4f6be70829f0c18d479b0c724cd2fe81853b6e31'))
        with self.assertRaisesRegex(ValueError, 'historical hardware checkout scope'):
            self.verify()

    def test_rehashed_archive_inventory_cannot_omit_a_member(self):
        item = self.role('io_followup', 'archive')
        with tarfile.open(self.root / item['path']) as archive:
            members = {member.name: archive.extractfile(member).read() for member in archive}
        inventory = json.loads(members['inventory.json'])
        inventory.pop('tests.json')
        members['inventory.json'] = json.dumps(inventory).encode()
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode='w:gz') as archive:
            for name, data in members.items():
                member = tarfile.TarInfo(name); member.size = len(data)
                archive.addfile(member, io.BytesIO(data))
        self.replace(item, buffer.getvalue())
        def rebind(data):
            data['evidence'].update(bytes=item['bytes'], sha256=item['sha256'], files=len(inventory),
                                    inventory_sha256=hashlib.sha256(members['inventory.json']).hexdigest())
        self.change_json(self.role('io_followup', 'summary'), rebind)
        with self.assertRaisesRegex(ValueError, 'retained policy archive differs'):
            self.verify()
        # The immutable archive anchor rejects this first. The inventory checker
        # must also reject the omitted member when tested beyond that boundary.
        with self.assertRaisesRegex(ValueError, 'archive inventory differs'):
            hardware.Archive(self.root / item['path'],
                             inventory_sha256=hashlib.sha256(members['inventory.json']).hexdigest(),
                             count=len(inventory))

    def test_metric_verdict_rejects_internally_greenwashed_failure(self):
        # Exercise the outcome check beyond archive hashing: a self-consistent
        # negative margin cannot carry a passing main-case flag.
        with tarfile.open(ROOT / 'results/io_timing_envelope_evidence.tar.gz') as archive:
            audit = json.loads(archive.extractfile('audit.json').read())
            plan = json.loads(archive.extractfile('source/experiments/io_timing_envelope/plan.json').read())
            jobs = json.loads(archive.extractfile('result.json').read())['jobs']
        row = audit['rows'][0]
        row['setup_worst_slack_ns'] = -1
        jobs[0]['metrics']['timing__setup__ws__corner:' + row['corner']] = -1
        with self.assertRaisesRegex(ValueError, 'main engineering verdict differs'):
            hardware.io_rows(audit, plan, jobs)
        audit['rows'].pop()
        with self.assertRaisesRegex(ValueError, 'case/corner coverage differs'):
            hardware.io_rows(audit, plan, jobs)


if __name__ == '__main__':
    unittest.main()
