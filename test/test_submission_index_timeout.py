"""Retained timeout results cannot be greenwashed by refreshing outer hashes."""
import hashlib
import io
import json
import os
from pathlib import Path
import tarfile
import tempfile
import unittest

from tools import check_firmware_timeout_index as timeout
from tools import check_submission_index as index
from tools.retained_source_versions import RETAINED

ROOT = Path(__file__).resolve().parents[1]


def encoded(value):
    return (json.dumps(value, indent=2) + '\n').encode()


class TimeoutEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.manifest = index.read_json(ROOT / 'docs/submission-evidence.json')
        self.record = self.manifest['firmware_timeout']
        keys = [self.record['summary'], self.record['archive']] + self.record['entrypoints']
        paths = {self.manifest['artifacts'][key]['path'] for key in keys} | set(self.record['documentation'])
        paths.update(path for path, _ in RETAINED.values())
        for name in paths:
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            os.link(ROOT / name, target)

    def artifact(self, key):
        item = self.manifest['artifacts'][key]
        index.check_identity(index.file_at(self.root, item['path']), item, key)
        return item

    def item(self, role):
        return self.manifest['artifacts'][self.record[role]]

    def replace(self, item, data):
        path = self.root / item['path']
        path.unlink()  # Do not modify the tracked file through its hard link.
        path.write_bytes(data)
        item.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())

    def summary(self, change):
        item = self.item('summary')
        value = index.read_json(self.root / item['path'])
        change(value)
        self.replace(item, encoded(value))

    def packet(self, change, summary_change=None):
        item = self.item('archive')
        with tarfile.open(self.root / item['path']) as archive:
            files = {member.name: archive.extractfile(member).read() for member in archive}
        files.pop('inventory.json')
        change(files)
        inventory = {name: dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest()) for name, data in files.items()}
        files['inventory.json'] = encoded(inventory)
        output = io.BytesIO()
        with tarfile.open(fileobj=output, mode='w:gz') as archive:
            for name, data in files.items():
                member = tarfile.TarInfo(name)
                member.size = len(data)
                archive.addfile(member, io.BytesIO(data))
        self.replace(item, output.getvalue())

        def update(value):
            value['archive'].update(item, files=len(inventory), inventory_sha256=hashlib.sha256(files['inventory.json']).hexdigest())
            if summary_change:
                summary_change(value, files)
        self.summary(update)

    def verify(self):
        return timeout.check(self.root, self.record, self.artifact)

    def test_retained_evidence_without_simulator_or_history(self):
        result = self.verify()
        self.assertEqual((result['recorded_rtl_cases'], result['recorded_proven'], result['recorded_not_proven']), (22, 12, 10))
        self.assertEqual(result['recorded_unit_tests'], 29)
        self.assertFalse(result['simulation_rerun'])
        self.assertFalse(result['analyzer_reexecuted'])
        self.assertFalse((self.root / '.git').exists())
        self.assertFalse(result['historical_execution_is_current'])
        self.assertEqual({row['path'] for row in result['source_versions']},
                         {'tools/firmware_timeout.py', 'tools/protocol_program.py',
                          'tools/hardware_profile.py', 'src/flex_core.v',
                          'experiments/stalled_host/flex_program.py'})
        core = next(row for row in result['source_versions'] if row['path'] == 'src/flex_core.v')
        self.assertFalse(core['current_implementation_qualified'])
        self.assertEqual(core['retained_sha256'], index.RTL['src/flex_core.v'])

    def test_summary_count_is_not_actual_coverage(self):
        self.summary(lambda row: row['rtl'].update(cases=23))
        with self.assertRaisesRegex(ValueError, 'summary coverage'):
            self.verify()

    def test_missing_declared_case_rejected_after_rehash(self):
        def change(files):
            row = json.loads(files['rtl/declaration.json'])
            row['cases'].pop()
            files['rtl/declaration.json'] = encoded(row)
        self.packet(change)
        with self.assertRaisesRegex(ValueError, 'requested case coverage'):
            self.verify()

    def test_partial_execution_cannot_pass(self):
        def change(files):
            row = json.loads(files['rtl/result.json'])
            row['completed'] = 21
            files['rtl/result.json'] = encoded(row)
        self.packet(change)
        with self.assertRaisesRegex(ValueError, 'completed case coverage'):
            self.verify()

    def test_shortened_negative_observation_rejected(self):
        def change(files):
            row = json.loads(files['rtl/declaration.json'])
            for case in row['cases']:
                if case['name'] == 'generated-spi-master-disabled-limit':
                    case['observation_cycles'] = 600
            files['rtl/declaration.json'] = encoded(row)
        self.packet(change)
        with self.assertRaisesRegex(ValueError, 'declared outcome differs'):
            self.verify()

    def test_unproven_certificate_cannot_become_proven(self):
        def change(files):
            path = 'rtl/disabled-limit/certificate.json'
            row = json.loads(files[path])
            row.update(proven=True, status='proven', finite_bound_proven=True, bound_cycles=258)
            files[path] = encoded(row)
        self.packet(change)
        with self.assertRaisesRegex(ValueError, 'actual certificate differs'):
            self.verify()

    def test_raw_failure_cannot_be_hidden_by_overall_pass(self):
        def change(files):
            path = 'rtl/bounded-pause/check.json'
            row = json.loads(files[path])
            row['checker_errors'] = ['unexpected failure']
            files[path] = encoded(row)
            aggregate = json.loads(files['rtl/result.json'])
            aggregate['checks'] = [row if check['name'] == row['name'] else check for check in aggregate['checks']]
            files['rtl/result.json'] = encoded(aggregate)
        self.packet(change)
        with self.assertRaisesRegex(ValueError, 'raw check/verdict'):
            self.verify()

    def test_unreleased_trace_rejected_even_with_matching_hashes(self):
        def change(files):
            prefix = 'rtl/bounded-waitpin/'
            lines = files[prefix + 'trace.csv'].decode().splitlines()
            fields = lines[259].split(',')  # Header plus cycle 258, the expiration edge.
            fields[3] = '1'
            lines[259] = ','.join(fields)
            files[prefix + 'trace.csv'] = ('\n'.join(lines) + '\n').encode()
            row = json.loads(files[prefix + 'check.json'])
            row['trace_sha256'] = hashlib.sha256(files[prefix + 'trace.csv']).hexdigest()
            files[prefix + 'check.json'] = encoded(row)
            aggregate = json.loads(files['rtl/result.json'])
            aggregate['checks'][0] = row
            files['rtl/result.json'] = encoded(aggregate)
        self.packet(change)
        with self.assertRaisesRegex(ValueError, 'raw trace did not remain stopped/released'):
            self.verify()

    def test_modified_retained_source_cannot_inherit_historical_result(self):
        item = next(row for row in self.manifest['artifacts'].values()
                    if index.artifact_source_path(row) == 'tools/firmware_timeout.py')
        self.replace(item, (self.root / item['path']).read_bytes() + b'\n# changed after run\n')
        with self.assertRaisesRegex(ValueError, 'retained source differs'):
            self.verify()

    def test_changed_archived_helper_cannot_claim_current_execution_after_rehash(self):
        def change(files):
            name = 'tools/protocol_program.py'
            files['rtl/source/' + name] = (ROOT / name).read_bytes()
            row = json.loads(files['rtl/declaration.json'])
            row['source_sha256'][name] = hashlib.sha256(files['rtl/source/' + name]).hexdigest()
            files['rtl/declaration.json'] = encoded(row)
        self.packet(change)
        with self.assertRaisesRegex(ValueError, 'retained source differs'):
            self.verify()

    def test_new_core_in_archived_proof_rejected_after_all_outer_rehashes(self):
        def change(files):
            name = 'src/flex_core.v'
            files['rtl/source/' + name] = (ROOT / name).read_bytes()
            row = json.loads(files['rtl/declaration.json'])
            row['source_sha256'][name] = hashlib.sha256(files['rtl/source/' + name]).hexdigest()
            files['rtl/declaration.json'] = encoded(row)
        self.packet(change)
        with self.assertRaisesRegex(ValueError, 'timeout source coverage/baseline differs'):
            self.verify()

    def test_archived_source_binding_is_checked(self):
        def change(files):
            files['rtl/source/experiments/firmware_timeout/testbench.v'] += b'\n// changed after run\n'
        self.packet(change)
        with self.assertRaisesRegex(ValueError, 'current/retained source differs'):
            self.verify()

    def test_unit_failure_cannot_be_greenwashed(self):
        def change(files):
            row = json.loads(files['unit/result.json'])
            row['returncode'] = 1
            files['unit/result.json'] = encoded(row)
        self.packet(change, lambda summary, files: summary.update(unit=json.loads(files['unit/result.json'])))
        with self.assertRaisesRegex(ValueError, 'unit count/verdict'):
            self.verify()

    def test_functional_evidence_cannot_claim_sdf(self):
        self.summary(lambda row: row.update(sdf_annotated=True))
        with self.assertRaisesRegex(ValueError, 'evidence scope/verdict'):
            self.verify()

    def test_unsafe_archive_member_rejected(self):
        self.packet(lambda files: files.update({'../escape.txt': b'not allowed'}))
        with self.assertRaisesRegex(ValueError, 'unsafe relative path'):
            self.verify()


if __name__ == '__main__':
    unittest.main()
