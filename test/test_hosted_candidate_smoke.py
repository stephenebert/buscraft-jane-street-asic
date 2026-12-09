# SPDX-License-Identifier: Apache-2.0
"""Fail-closed guards for the candidate-only hosted job; synthetic receipts only."""
import copy
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import hosted_candidate_smoke as smoke


class CollectionTests(unittest.TestCase):
    def probe(self, mode):
        code = '''
import importlib.util,json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from tools import hosted_candidate_smoke as smoke
with tempfile.TemporaryDirectory() as temporary:
    base=Path(temporary);root=base/'project';other=base/'stdlib'
    (root/'test').mkdir(parents=True);(other/'test').mkdir(parents=True)
    source='import unittest\\nclass One(unittest.TestCase):\\n def test_ok(self): pass\\n'
    (root/'test/example_suite.py').write_text(source)
    (other/'test/__init__.py').write_text('# Regular external test package.\\n')
    sys.path[:0]=[str(root),str(other)]
    plan=dict(modules=['test.example_suite'],expected_test_ids=['test.example_suite.One.test_ok'])
    mode=sys.argv[2]
    if mode=='missing':
        (root/'test/example_suite.py').unlink()
    if mode=='foreign_child':
        foreign=other/'test/example_suite.py';foreign.write_text(source)
        spec=importlib.util.spec_from_file_location('test.example_suite',foreign)
        module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module;spec.loader.exec_module(module)
    before=unittest.TestLoader();before.loadTestsFromNames(plan['modules'])
    suite,diagnostics=smoke.collect_tests(plan,root)
    result=dict(before_errors=before.errors,diagnostics=diagnostics)
    if mode=='collision':
        run=unittest.TestResult();suite.run(run)
        _,again=smoke.collect_tests(plan,root)
        result.update(run_count=run.testsRun,run_ok=run.wasSuccessful(),repeat_collection_status=again['status'])
    print(json.dumps(result))
'''
        result=subprocess.run([sys.executable,'-B','-c',code,str(smoke.ROOT),mode],
                              text=True,capture_output=True,check=True,cwd=smoke.ROOT)
        return json.loads(result.stdout)

    def test_regular_test_package_cannot_shadow_repository_cases(self):
        result=self.probe('collision');diagnostics=result['diagnostics']
        self.assertTrue(result['before_errors'])
        self.assertTrue(diagnostics['prior_test_package']['origin'].endswith('/stdlib/test/__init__.py'))
        self.assertEqual(diagnostics['status'],'passed')
        self.assertEqual(diagnostics['actual_count'],1)
        self.assertEqual(result['run_count'],1);self.assertTrue(result['run_ok'])
        self.assertEqual(result['repeat_collection_status'],'passed')

    def test_missing_module_reports_exact_ids_and_import_errors(self):
        diagnostics=self.probe('missing')['diagnostics']
        self.assertEqual(diagnostics['status'],'failed')
        self.assertEqual(diagnostics['missing'],['test.example_suite.One.test_ok'])
        self.assertTrue(diagnostics['unexpected']);self.assertTrue(diagnostics['loader_errors'])
        self.assertTrue(diagnostics['source_errors'])

    def test_preloaded_foreign_module_cannot_supply_same_test_identity(self):
        diagnostics=self.probe('foreign_child')['diagnostics']
        self.assertEqual(diagnostics['status'],'failed')
        self.assertEqual(diagnostics['source_errors'][0]['module'],'test.example_suite')


class FixtureDerivationTests(unittest.TestCase):
    def test_core_copy_gets25ns_clock_without_changing_original(self):
        path=smoke.ROOT/'experiments/hardware_extension/core_tb.v'
        original=path.read_text();derived=smoke.derive_fixture(original,'core_tb.v')
        self.assertIn(' always #25 clk=~clk;',original)
        self.assertNotIn(' always #25 clk=~clk;',derived)
        self.assertIn(' always #12.5 clk=~clk;',derived)
        self.assertIn('$realtime-hosted_last_rise != 25.0',derived)
        self.assertEqual(path.read_text(),original)
    def test_application_derivation_adds_real_edge_guard(self):
        original=(smoke.ROOT/'experiments/hardware_extension/application_tb.v').read_text()
        derived=smoke.derive_fixture(original,'application_tb.v')
        self.assertEqual(derived.replace(smoke.CLOCK_MONITOR,''),original)
        self.assertIn('$fatal(1,"HOSTED_CLOCK wrong actual period")',derived)
    def test_changed_clock_or_module_patterns_fail_closed(self):
        for name in smoke.FIXTURES:
            original=(smoke.ROOT/'experiments/hardware_extension'/name).read_text()
            altered=original.replace(' always #25 clk=~clk;',' always #20 clk=~clk;') if name=='core_tb.v' else original.replace('HALF_PERIOD_NS=25.0','HALF_PERIOD_NS=12.5')
            with self.assertRaises(ValueError):smoke.derive_fixture(altered,name)
            with self.assertRaises(ValueError):smoke.derive_fixture(original+'\nendmodule',name)
    def test_clock_receipt_requires_one_actual25ns_observation(self):
        self.assertEqual(smoke.clock_receipt('HOSTED_CLOCK period_ps=25000 edges=8000\n')['edges'],8000)
        for text in ('','HOSTED_CLOCK period_ps=50000 edges=8000\n',
                     'HOSTED_CLOCK period_ps=25000 edges=1\n',
                     'HOSTED_CLOCK period_ps=25000 edges=8000\n'*2):
            with self.assertRaises(ValueError):smoke.clock_receipt(text)


class SoftwareReceiptTests(unittest.TestCase):
    def receipt(self):
        return dict(status='passed',tests_run=2,errors=[],cases=[dict(id='a.test_one',status='passed'),dict(id='a.test_two',status='passed')])
    def test_exact_success_identities_pass(self):
        smoke.check_software(self.receipt(),['a.test_one','a.test_two'])
    def test_missing_duplicate_extra_and_nonpassing_cases_reject(self):
        original=self.receipt()
        for status in ('failed','error','skipped','incomplete','expected_failure','unexpected_success'):
            changed=copy.deepcopy(original);changed['cases'][0]['status']=status
            with self.assertRaises(ValueError):smoke.check_software(changed,['a.test_one','a.test_two'])
        for changed in (dict(original,cases=original['cases'][:1]),
                        dict(original,cases=[original['cases'][0]]*2),
                        dict(original,tests_run=1),dict(original,errors=['failure'])):
            with self.assertRaises(ValueError):smoke.check_software(changed,['a.test_one','a.test_two'])
    def test_actual_unittest_skip_cannot_be_counted_as_success(self):
        class Cases(unittest.TestCase):
            def test_good(self):pass
            @unittest.skip('explicit guard probe')
            def test_skip(self):pass
        run=unittest.TextTestRunner(stream=io.StringIO(),resultclass=smoke.ObservedResult).run(unittest.defaultTestLoader.loadTestsFromTestCase(Cases))
        self.assertTrue(run.wasSuccessful()) # Standard unittest permits a skip.
        receipt=dict(status='passed',tests_run=run.testsRun,errors=[],cases=run.records)
        with self.assertRaises(ValueError):smoke.check_software(receipt,[r['id'] for r in run.records])
    def test_actual_subtest_failure_is_recorded(self):
        class Cases(unittest.TestCase):
            def test_failure(self):
                with self.subTest(value=1):self.assertEqual(1,2)
        run=unittest.TextTestRunner(stream=io.StringIO(),resultclass=smoke.ObservedResult).run(unittest.defaultTestLoader.loadTestsFromTestCase(Cases))
        self.assertFalse(run.wasSuccessful());self.assertEqual(run.records[0]['status'],'failed')


class ProductionBindingTests(unittest.TestCase):
    def setUp(self):
        from experiments.hardware_extension import run
        self.runner = run
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.baseline = {name: smoke.git(smoke.ROOT, 'show', smoke.BASELINE + ':' + name)
                         for name in smoke.BASE_FILES}
        for name, data in self.baseline.items():
            path = self.root / name; path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        self.patch = patch.object(run.subprocess, 'check_output', side_effect=self.git)
        self.patch.start(); self.addCleanup(self.patch.stop)

    def git(self, command, cwd):
        self.assertEqual(Path(cwd), self.root)
        self.assertEqual(command[:2], ['git', 'show'])
        self.assertTrue(command[2].startswith(smoke.BASELINE + ':'))
        return self.baseline[command[2].split(':', 1)[1]]

    def adopt(self):
        (self.root / 'src/flex_core.v').write_bytes((smoke.ROOT / smoke.CANDIDATE).read_bytes())

    def test_adoption_records_actual_source_separately_from_frozen_git(self):
        old = self.runner.production_source_binding(self.root)
        self.assertEqual(old['production_rtl_hashes'], old['frozen_rtl_hashes'])
        self.adopt()
        current = self.runner.production_source_binding(self.root)
        self.assertEqual(current['frozen_rtl_hashes'], old['frozen_rtl_hashes'])
        self.assertEqual(current['production_rtl_hashes']['src/flex_core.v'], smoke.CANDIDATE_SHA)
        self.assertNotEqual(current['production_rtl_hashes'], current['frozen_rtl_hashes'])
        self.assertEqual(smoke.check_production_sources(self.root, current), current)

    def test_unknown_core_and_modified_noncore_sources_are_rejected(self):
        for name in smoke.BASE_FILES:
            path = self.root / name; original = path.read_bytes()
            path.write_bytes(original + b'\n// unqualified change\n')
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'neither frozen nor qualified'):
                self.runner.production_source_binding(self.root)
            path.write_bytes(original)

    def test_forged_frozen_actual_and_missing_source_receipts_are_rejected(self):
        self.adopt()
        valid = self.runner.production_source_binding(self.root)
        for field in ('frozen_rtl_hashes', 'production_rtl_hashes'):
            forged = copy.deepcopy(valid)
            forged[field]['src/flex_core.v'] = '0' * 64
            with self.subTest(field=field), self.assertRaises(ValueError):
                smoke.check_production_sources(self.root, forged)
            omitted = copy.deepcopy(valid); omitted[field].pop('src/project.v')
            with self.subTest(omitted=field), self.assertRaises(ValueError):
                smoke.check_production_sources(self.root, omitted)

    def test_legacy_receipt_only_applies_to_actual_frozen_production(self):
        legacy = self.runner.production_source_binding(self.root)
        del legacy['production_rtl_hashes']
        smoke.check_production_sources(self.root, legacy)
        self.adopt()
        with self.assertRaisesRegex(ValueError, 'actual production'):
            smoke.check_production_sources(self.root, legacy)
        forged = self.runner.production_source_binding(self.root)
        forged['frozen_rtl_hashes'] = dict(forged['production_rtl_hashes'])
        with self.assertRaisesRegex(ValueError, 'frozen git'):
            smoke.check_production_sources(self.root, forged)

    def test_linked_or_missing_production_source_is_rejected(self):
        path = self.root / 'src/flex_core.v'; path.unlink()
        with self.assertRaisesRegex(ValueError, 'missing or linked'):
            self.runner.production_source_binding(self.root)
        path.symlink_to(smoke.ROOT / smoke.CANDIDATE)
        with self.assertRaisesRegex(ValueError, 'missing or linked'):
            self.runner.production_source_binding(self.root)


class SourceAndWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.head='a'*40
        for name in smoke.REQUIRED:
            path=self.root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('source '+name)
        self.sources={name:smoke.digest(self.root/name) for name in smoke.REQUIRED}
        self.env=dict(GITHUB_REPOSITORY=smoke.REPOSITORY,GITHUB_REF=smoke.REF,GITHUB_SHA=self.head,BUSCRAFT_PRIVATE_REPOSITORY_VERIFIED='true')
    def git(self,root,*args):
        if args==('rev-parse','HEAD'):return (self.head+'\n').encode()
        if args==('diff','--name-only','HEAD'):return b''
        if args[0]=='show':return (self.root/args[1].split(':',1)[1]).read_bytes()
        raise AssertionError(args)
    def test_exact_private_candidate_source_identity(self):
        with patch.dict(smoke.os.environ,self.env,clear=True),patch.object(smoke,'git',side_effect=self.git):
            self.assertEqual(smoke.source_identity(self.root,self.head,self.sources),self.head)
            for wrong in ('','a'*39,'A'*40,'b'*40):
                with self.assertRaises(ValueError):smoke.source_identity(self.root,wrong,self.sources)
    def test_main_other_repo_and_missing_private_guard_reject(self):
        for key,value in [('GITHUB_REF','refs/heads/main'),('GITHUB_REPOSITORY','other/repo'),('BUSCRAFT_PRIVATE_REPOSITORY_VERIFIED','false'),('GITHUB_SHA','b'*40)]:
            env=dict(self.env);env[key]=value
            with self.subTest(key=key),patch.dict(smoke.os.environ,env,clear=True),patch.object(smoke,'git',side_effect=self.git):
                with self.assertRaises(ValueError):smoke.source_identity(self.root,self.head,self.sources)
    def test_source_change_or_missing_binding_rejects(self):
        with patch.dict(smoke.os.environ,self.env,clear=True),patch.object(smoke,'git',side_effect=self.git):
            for missing in (smoke.CANDIDATE, 'tools/protocol_program.py',
                            'tools/firmware_timeout.py', 'tools/program_upload.py',
                            'demo/asic-bringup/flex_host.py', 'demo/asic-bringup/hardware_identity.py'):
                changed=dict(self.sources);changed.pop(missing)
                with self.subTest(missing=missing),self.assertRaises(ValueError):
                    smoke.source_identity(self.root,self.head,changed)
            (self.root/smoke.CANDIDATE).write_text('changed')
            with self.assertRaises(ValueError):smoke.source_identity(self.root,self.head,self.sources)
    def test_file_read_and_subprocess_inputs_are_captured(self):
        plan=smoke.selected_tests();sources=smoke.software_source_hashes(plan)
        for name in (*smoke.SOFTWARE_FILE_INPUTS, 'tools/program_upload.py',
                     'demo/asic-bringup/flex_host.py', 'demo/asic-bringup/hardware_identity.py',
                     'experiments/application_recovery_paths/tb.v',
                     'experiments/application_recovery_paths/plan.json',
                     'experiments/application_recovery_paths/bench.py',
                     'experiments/application_recovery_paths/verify.py'):
            self.assertEqual(sources[name],smoke.digest(smoke.ROOT/name))
        for module in plan['modules']:
            name=str(Path(*module.split('.')).with_suffix('.py'))
            self.assertEqual(sources[name],smoke.digest(smoke.ROOT/name))
    def test_missing_software_receipt_makes_summary_fail(self):
        plan=dict(schema='hosted-candidate-tests-v1',modules=['test.example'],expected_test_ids=['test.example.One.test_ok'])
        smoke.save(self.root/smoke.MANIFEST,plan)
        result=smoke.summarize(self.root,self.root/'missing',self.head)
        self.assertEqual(result['status'],'failed');self.assertTrue(result['errors'])
    def test_workflow_is_manual_bounded_candidate_only_and_upload_free(self):
        text=(smoke.ROOT/smoke.WORKFLOW).read_text()
        self.assertIn('on:\n  workflow_dispatch:',text)
        self.assertEqual(text.count('workflow_dispatch:'),1)
        for trigger in ('push:', 'pull_request:', 'schedule:', 'workflow_run:'):
            self.assertNotIn(trigger,text)
        for required in ('runs-on: ubuntu-24.04','timeout-minutes: 20','contents: read',
                         'persist-credentials: false','fetch-depth: 0',"python-version: '3.11'",
                         'refs/heads/buscraft-hardware-exploration','stephenebert/buscraft',
                         'gh api "repos/$GITHUB_REPOSITORY" --jq .private',
                         '--no-cache-dir -r test/requirements.txt'):
            self.assertIn(required,text)
        for prohibited in ('actions/upload-artifact','actions/download-artifact','actions/cache','cache:','contents: write'):
            self.assertNotIn(prohibited,text)


if __name__=='__main__':unittest.main()
