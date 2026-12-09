# SPDX-License-Identifier: Apache-2.0
"""Negative controls for offline hosted evidence review; synthetic metadata only."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from tools import audit_hosted_candidate as audit


class LogRecords(unittest.TestCase):
    def test_one_timestamped_record(self):
        self.assertEqual(audit.record(b'2026-10-29T10:00:00.123Z RESULT {"a":1}\n', 'RESULT '), {'a': 1})

    def test_missing_duplicate_and_duplicate_json_keys_reject(self):
        for data in (b'', b'RESULT {}\nRESULT {}\n', b'RESULT {"status":"failed","status":"passed"}\n'):
            with self.assertRaises(ValueError):
                audit.record(data, 'RESULT ')

    def test_final_record_requires_exact_framing(self):
        data = b'BUSCRAFT_CANDIDATE_RESULT_BEGIN\n{"status":"passed"}\nBUSCRAFT_CANDIDATE_RESULT_END\n'
        self.assertEqual(audit.final_record(data)['status'], 'passed')
        for broken in (data+data, data.replace(b'_END', b'_OTHER'), data.replace(b'\n{', b'\nextra\n{')):
            with self.assertRaises(ValueError):
                audit.final_record(broken)


class SoftwareEvidence(unittest.TestCase):
    def setUp(self):
        self.ids = ['test.example.Case.test_%03d' % i for i in range(120)]
        self.plan = dict(schema='hosted-candidate-tests-v1', modules=['test.example'], expected_test_ids=self.ids)
        names = {audit.CANDIDATE, audit.MANIFEST, audit.WORKFLOW, 'tools/hosted_candidate_smoke.py',
                 'test/test_hosted_candidate_smoke.py', 'test/requirements.txt', 'test/example.py', *audit.RTL_FILES}
        self.value = dict(status='passed', errors=[], tests_run=120,
                          cases=[dict(id=name, status='passed') for name in self.ids],
                          source_hashes={name: audit.sha(self.blob('a'*40, name)) for name in names})
        collection = dict(status='passed', expected_count=120, actual_count=120, missing=[], unexpected=[],
                          duplicates=[], loader_errors=[], source_errors=[],
                          bound_test_path='/home/runner/work/buscraft/buscraft/test',
                          module_sources={'test.example': '/home/runner/work/buscraft/buscraft/test/example.py'})
        self.value.update(collection=collection, collection_sha256=audit.sha((json.dumps(collection, indent=2)+'\n').encode()))

    def blob(self, head, name):
        return json.dumps(self.plan).encode() if name == audit.MANIFEST else b'unchanged source'

    def test_complete_identity_set_passes(self):
        with patch.object(audit, 'blob', side_effect=self.blob):
            self.assertEqual(audit.software(self.value, 'a'*40)['tests'], 120)

    def test_skip_failure_duplicate_or_forged_source_reject(self):
        variants = []
        for status in ('skipped', 'failed', 'error', 'incomplete'):
            changed = copy.deepcopy(self.value); changed['cases'][0]['status'] = status; variants.append(changed)
        changed = copy.deepcopy(self.value); changed['cases'][0] = changed['cases'][1]; variants.append(changed)
        changed = copy.deepcopy(self.value); changed['source_hashes'][audit.CANDIDATE] = '0'*64; variants.append(changed)
        with patch.object(audit, 'blob', side_effect=self.blob):
            for changed in variants:
                with self.assertRaises(ValueError):
                    audit.software(changed, 'a'*40)

    def test_coherent_new_manifest_cannot_drop_original_test(self):
        old = copy.deepcopy(self.plan); self.plan['expected_test_ids'] = self.ids[:-1]
        def source(head, name):
            if name == audit.MANIFEST and head == audit.FIRST_HEAD:
                return json.dumps(old).encode()
            return self.blob(head, name)
        with patch.object(audit, 'blob', side_effect=source), self.assertRaisesRegex(ValueError, 'dropped'):
            audit.software(self.value, 'a'*40)

    def test_coherent_collection_receipt_from_foreign_module_rejects(self):
        changed = copy.deepcopy(self.value)
        changed['collection']['module_sources']['test.example'] = '/usr/lib/python3.11/test/example.py'
        changed['collection_sha256'] = audit.sha((json.dumps(changed['collection'], indent=2)+'\n').encode())
        with patch.object(audit, 'blob', side_effect=self.blob), self.assertRaisesRegex(ValueError, 'tested repository'):
            audit.software(changed, 'a'*40)


class RunMetadata(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name); self.head = 'a'*40
        self.branch = 'buscraft-hardware-exploration'
        self.run = dict(id=1, html_url='https://github.com/stephenebert/buscraft/actions/runs/1',
            head_sha=self.head, head_branch=self.branch, event='workflow_dispatch', path=audit.WORKFLOW,
            repository=dict(full_name=audit.REPO, private=True), status='completed', conclusion='success', run_attempt=1)
        self.job = dict(run_id=1, id=2, head_sha=self.head, run_attempt=1, status='completed', conclusion='success',
            name='check', steps=[dict(name=name, status='completed', conclusion='success') for name in audit.STEPS])
        self.workflow = '\n'.join(('on:', '  workflow_dispatch:', 'timeout-minutes: 20', 'contents: read',
                                    'persist-credentials: false',
                                    'test "$GITHUB_REF" = refs/heads/'+self.branch)).encode()
        self.runner = ('REF = '+repr('refs/heads/'+self.branch)+'\n').encode()
        with zipfile.ZipFile(self.root/'logs.zip', 'w') as archive:
            archive.writestr('0_check.txt', 'BUSCRAFT_CANDIDATE_RTL {"status":"passed"}\n')

    def run_audit(self):
        for name, value in [('run.json', self.run), ('jobs.json', dict(total_count=1, jobs=[self.job])),
                            ('artifacts.json', dict(total_count=0, artifacts=[]))]:
            (self.root/name).write_text(json.dumps(value))
        with patch.object(audit, 'blob', side_effect=self.blob):
            return audit.audit(self.root, self.head, [])

    def blob(self, head, name):
        self.assertEqual(head, self.head)
        return {audit.WORKFLOW: self.workflow, audit.RUNNER: self.runner}.get(name, b'')

    def test_combined_log_cannot_substitute_for_individual_step_receipt(self):
        value = self.run_audit()
        self.assertEqual(value['checks']['run_identity_and_completion']['status'], 'passed')
        self.assertEqual(value['status'], 'failed')
        self.assertIn('individual step log', value['checks']['rtl']['error'])

    def test_green_workflow_with_skipped_required_step_rejects(self):
        self.job['steps'][6]['conclusion'] = 'skipped'
        value = self.run_audit()
        self.assertIn('nonpassing job step', value['checks']['run_identity_and_completion']['error'])

    def test_public_repo_or_wrong_source_rejects(self):
        self.run['repository']['private'] = False
        self.assertIn('public repository', self.run_audit()['checks']['run_identity_and_completion']['error'])
        self.run['repository']['private'] = True; self.run['head_sha'] = 'b'*40
        self.assertIn('source, branch or trigger', self.run_audit()['checks']['run_identity_and_completion']['error'])

    def test_historical_and_current_branch_names_bind_to_the_tested_source(self):
        for branch in (self.branch, 'historical/'+self.branch):
            with self.subTest(branch=branch):
                ref = 'refs/heads/'+branch
                self.runner = ('REF = '+repr(ref)+'\n').encode()
                self.workflow = self.workflow[:self.workflow.index(b'test "$GITHUB_REF"')]+('test "$GITHUB_REF" = '+ref).encode()
                self.run['head_branch'] = branch
                result = self.run_audit()['checks']['run_identity_and_completion']
                self.assertEqual(result['status'], 'passed')
                self.assertEqual(result['details']['ref'], ref)
                self.run['head_branch'] = 'other/'+self.branch
                self.assertIn('source, branch or trigger', self.run_audit()['checks']['run_identity_and_completion']['error'])

    def test_missing_dynamic_duplicate_or_non_candidate_ref_rejects(self):
        original = self.runner
        variants = [b'', original+original, b'REF = make_ref()\n',
                    original+b'if enabled:\n    REF = "other"\n',
                    b'REF = "refs/heads/main"\n', b'REF = "refs/heads/other"\n',
                    b'REF = "refs/heads/../buscraft-hardware-exploration"\n']
        for source in variants:
            with self.subTest(source=source):
                self.runner = source
                self.assertEqual(self.run_audit()['checks']['run_identity_and_completion']['status'], 'failed')

    def test_missing_duplicate_or_mismatched_workflow_ref_guard_rejects(self):
        original = self.workflow
        guard = ('test "$GITHUB_REF" = refs/heads/'+self.branch).encode()
        for source in (original.replace(guard, b''), original+b'\n'+guard,
                       original.replace(guard, b'test "$GITHUB_REF" = refs/heads/main'),
                       original.replace(guard, b'test "$GITHUB_REF" = "$BRANCH"'),
                       original.replace(guard, b'# '+guard)):
            with self.subTest(source=source):
                self.workflow = source
                self.assertIn('matching literal ref guard', self.run_audit()['checks']['run_identity_and_completion']['error'])

    def complete_logs(self, ref):
        software = dict(collection={}, source_hashes={})
        summary = dict(status='passed', errors=[], expected_sha=self.head, source_head=self.head,
                       repository=audit.REPO, ref=ref, software=software, rtl={}, source_hashes={},
                       totals=dict(software=120, software_skips=0, core_cases=7428, application_cases=45),
                       runtime=dict(packages={}, python='3.11.9'), limits=['No full Linux, SDF or silicon evidence.'])
        with zipfile.ZipFile(self.root/'logs.zip', 'w') as archive:
            archive.writestr('check/7_software.txt', 'BUSCRAFT_CANDIDATE_COLLECTION {}\n'+
                             'BUSCRAFT_CANDIDATE_SOFTWARE '+json.dumps(software)+'\n')
            archive.writestr('check/8_rtl.txt', 'BUSCRAFT_CANDIDATE_RTL {}\n')
            archive.writestr('check/9_summary.txt', 'BUSCRAFT_CANDIDATE_RESULT_BEGIN\n'+json.dumps(summary)+
                             '\nBUSCRAFT_CANDIDATE_RESULT_END\n')

    def test_final_summary_must_use_the_same_source_bound_ref(self):
        for ref, expected in [('refs/heads/'+self.branch, 'passed'),
                              ('refs/heads/historical/'+self.branch, 'failed'),
                              ('refs/heads/main', 'failed')]:
            with self.subTest(ref=ref):
                self.complete_logs(ref)
                with patch.object(audit, 'software', return_value=dict(tests=120)), patch.object(audit, 'rtl', return_value={}):
                    value = self.run_audit()
                self.assertEqual(value['checks']['summary_consistency']['status'], expected)
                self.assertEqual(value['status'], expected)
                if expected == 'failed':
                    self.assertIn('summary source identity differs', value['checks']['summary_consistency']['error'])


if __name__ == '__main__':
    unittest.main()
