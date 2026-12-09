"""Packaging integrity tests with synthetic saved files; no DUT or Docker run."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('final_release_packager', ROOT/'tools/package_final_release.py')
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)


class PackageAcceptance(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='release-package-check-')
        self.addCleanup(self.temp.cleanup)
        self.run = Path(self.temp.name)/'run'
        self.result = self.run/'result'
        self.result.mkdir(parents=True)
        self.commit = '1'*40
        self.sources = {'src/project.v': hashlib.sha256(b'source').hexdigest()}
        self.demos = {}
        self.put(self.run/'source-revision.txt', self.commit+'\n')
        self.put(self.run/'host-status.txt', 'status=complete\nexit_code=0\nsource_revision='+self.commit+'\n')
        self.put(self.run/'host-runtime.txt', 'fresh_runtime=1\n')
        self.image = 'sha256:'+'2'*64
        self.json(self.run/'container-image.json', [{'Id': self.image}])
        self.json(self.run/'container-config.json', [{'Image': self.image,
            'HostConfig': {'NetworkMode': 'none', 'ReadonlyRootfs': True}}])
        for name in ('container-image.json', 'container-config.json'):
            self.put(self.result/name, (self.run/name).read_bytes())
        self.json(self.result/'runtime-manifest.json', {'mcp23017_sources': {'files':
            {'linux.c': {}, 'LICENSE.GPL-2.0': {}}}})
        self.sources['demo/reviewer/runtime-manifest.json'] = M.sha(self.result/'runtime-manifest.json')
        self.put(self.result/'index.html', 'main page')
        self.physical = {'physical_audit': {'results': {'status': 'passed',
            'tested_commit': '3'*40, 'run_url': 'https://example.invalid/recorded-run',
            'inputs': [{'path': 'src/project.v', 'tested_sha256': self.sources['src/project.v']}]}}}
        self.json(self.result/'current-physical-evidence.json', self.physical)
        self.sources['results/hosted_ci_retry_20261001.json'] = M.sha(self.result/'current-physical-evidence.json')
        self.json(self.result/'source-manifest.json', self.sources)
        self.binding = dict(schema='release-physical-input-binding-v1', status='matched',
            current_revision=self.commit, tested_commit='3'*40, run_url='https://example.invalid/recorded-run',
            record_sha256=M.sha(self.result/'current-physical-evidence.json'), physical_flow_rerun=False,
            inputs=[dict(path='src/project.v', sha256=self.sources['src/project.v'], matches_tested_input=True)])
        self.make_children()
        self.make_added_children()
        self.make_walkthrough()
        self.fresh_children = copy.deepcopy({key:self.demos[key] for key in ('recipe_preflight', 'repair_routed')})
        self.fresh_walkthrough = copy.deepcopy(self.walkthrough)
        self.chapter_mock = patch.object(M, 'independent_chapter', side_effect=lambda key, directory: self.fresh_children[key])
        self.walkthrough_mock = patch.object(M, 'independent_walkthrough', side_effect=lambda directory, mcp: self.fresh_walkthrough)
        self.chapter_audit = self.chapter_mock.start()
        self.walkthrough_audit = self.walkthrough_mock.start()
        self.addCleanup(self.chapter_mock.stop)
        self.addCleanup(self.walkthrough_mock.stop)
        self.finish()

    def put(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value if isinstance(value, bytes) else value.encode())

    def json(self, path, value):
        self.put(path, json.dumps(value, sort_keys=True)+'\n')

    def hashes(self, directory):
        return {str(p.relative_to(directory)): M.sha(p) for p in directory.rglob('*') if p.is_file()}

    def files(self, directory, names):
        for name in names:
            self.put(directory/name, 'recorded '+name)

    def snapshot(self, directory):
        self.put(directory/'source/src/project.v', b'source')
        self.put(directory/'source/demo/reviewer/runtime-manifest.json', (self.result/'runtime-manifest.json').read_bytes())
        self.put(directory/'source/results/hosted_ci_retry_20261001.json', (self.result/'current-physical-evidence.json').read_bytes())
        self.json(directory/'source-manifest.json', self.sources)

    def make_children(self):
        for key, folder in (('trigger_repair', 'trigger-repair'), ('witness_reduction', 'witness-reduction')):
            d = self.result/folder
            self.files(d, ('index.html', 'raw/pins.csv'))
            child = dict(schema='release-'+folder+'-v1', status='passed', source_sha256=copy.deepcopy(self.sources))
            if key == 'trigger_repair':
                self.files(d, M.handler_members('native/native/'))
                self.files(d, (s+'/audit.json' for s in ('qualification', 'lifetime', 'native')))
                child.update(qualification_cases=112, lifetime_cases=24, native_cases=84, firmware_words=64)
            else:
                child['algorithms'] = {n: dict(status='accepted', one_minimal=True,
                    initial_size=dict(clocked_bits=81), final_size=dict(clocked_bits=45))
                    for n in ('ordinary', 'event_priority')}
            child['artifact_sha256'] = self.hashes(d)
            self.json(d/'report.json', child)
            self.demos[key] = child

        d = self.result/'mcp23017-autonomous'
        self.files(d, M.handler_members())
        self.snapshot(d)
        self.files(d, ('raw/pins.csv',))
        artifacts = self.hashes(d)
        audit = dict(passed=True, pin_and_native_gate_passed=True, cases=36, artifacts=artifacts)
        self.json(d/'audit.json', audit)
        self.put(d/'index.html', 'viewer')
        self.demos['mcp23017_autonomous'] = dict(cases=36, audit_sha256=M.sha(d/'audit.json'),
            artifact_sha256=artifacts, source_sha256=copy.deepcopy(self.sources), viewer_sha256=M.sha(d/'index.html'))

        for key in ('eeprom', 'mcp23017', 'spi', 'uart'):
            d = self.result/key
            self.files(d, ('raw/pins.csv',))
            child = dict(status='complete' if key in ('spi', 'uart') else 'passed')
            if key in ('spi', 'uart'):
                self.files(d, ('index.html',))
                child.update(source_hashes=copy.deepcopy(self.sources), source_hashes_after_run=copy.deepcopy(self.sources))
                child['artifacts'] = self.hashes(d)
                self.json(d/'child/report.json', {'status': 'complete'})
                child['child_reports'] = {'child/report.json': M.sha(d/'child/report.json')}
            elif key == 'eeprom':
                self.files(d, ('drivers/LICENSE.Apache-2.0', 'drivers/ATTRIBUTION.txt',
                    'drivers/at24_driver_shim.c', 'drivers/manifest.json'))
                self.files(d, ('drivers/'+v+'/'+n for v in ('old', 'fixed')
                    for n in ('eeprom_at2x.c', 'at24_driver_extracted.inc', 'at24-driver')))
                child['source_sha256'] = copy.deepcopy(self.sources)
                child['artifacts'] = self.hashes(d)
            else:
                self.snapshot(d)
                self.files(d, ('native/'+n for n in ('manifest.json', 'LICENSE.GPL-2.0', 'ATTRIBUTION.txt',
                    'shim.c', 'launcher.py', 'native_debugfs', 'declarations.inc', 'regmap.inc', 'debugfs.inc', 'driver.inc')))
                self.files(d, ('native/upstream/linux.c',))
                child['input_sha256'] = copy.deepcopy(self.sources)
                child['artifacts'] = self.hashes(d)
            self.json(d/'report.json', child)
            summary = dict(report_sha256=M.sha(d/'report.json'))
            if key in ('eeprom', 'mcp23017'):
                self.files(d, ('index.html', 'firmware.json'))
                supplemental = {n: M.sha(d/n) for n in ('index.html', 'firmware.json')}
                if key == 'eeprom':
                    for n in ('native-source-audit.json', 'trace-audit.json'):
                        self.json(d/n, dict(report_sha256=summary['report_sha256']))
                        supplemental[n] = M.sha(d/n)
                    summary['audit'] = dict(supplemental_sha256=supplemental)
                else:
                    a = self.result/'mcp23017-audit'
                    self.json(a/'audit.json', {'status': 'passed'})
                    self.files(a, ('mutations/example/trace.json',))
                    summary['audit'] = dict(supplemental_sha256=supplemental,
                        original_artifact_manifest=child['artifacts'], audit_sha256=M.sha(a/'audit.json'),
                        mutation_artifact_sha256={'mutations/example/trace.json': M.sha(a/'mutations/example/trace.json')})
            self.demos[key] = summary

    def make_added_children(self):
        for key, folder, schema in (
            ('recipe_preflight', 'recipe-preflight', 'recipe-preflight-reviewer-v1'),
            ('repair_routed', 'repair-routed', 'repair-routed-independent-audit-v1')):
            d = self.result/folder
            self.files(d, ('index.html', 'raw/pins.csv'))
            self.put(d/'source/src/project.v', b'source')
            sources = {'src/project.v': self.sources['src/project.v']}
            self.json(d/'source-manifest.json', sources)
            child = dict(schema=schema, status='passed', source_sha256=sources)
            if key == 'recipe_preflight':
                child.update(qualified_recipes=5, adaptation_recipes=4, negative_controls_rejected=2,
                             external_candidate_qualified=True, simulated_cases=960)
                self.files(d, ('audit.json', 'viewer.json', 'requests.json', 'launches.json',
                    'runtime-binding.json', 'container-config.json', 'image.json', 'runtime.json',
                    'controls/original_short_read.hex', 'controls/wrong_pointer.hex'))
            else:
                physical = {}
                for name in ('netlist.v','sg13cmos5l_stdcell.v','sg13cmos5l_udp.v','sg13cmos5l_io.v',
                             'physical-audit.json','LICENSE-IHP','manifest.json'):
                    self.put(d/'physical'/name, 'synthetic physical '+name)
                    physical[name] = M.sha(d/'physical'/name)
                    self.sources['experiments/repair_routed/physical_inputs/'+name] = physical[name]
                binding = dict(physical_sha256=physical, netlist_sha256=physical['netlist.v'],
                    sdf_annotated=False, clock_period_ns=50, physical_audit_status='passed')
                self.json(d/'physical-binding.json', binding)
                self.files(d, ('repaired-firmware.json', 'original_control-firmware.json'))
                child.update(cases_executed=480, repaired_routed_passed=120, negative_control_rejected=24,
                             rtl_routed_traces_identical=True, physical_binding=binding)
            child['artifact_sha256'] = self.hashes(d)
            self.json(d/'report.json', child)
            self.demos[key] = child

    def make_walkthrough(self):
        d = self.result/'walkthrough'
        self.files(d, ('index.html', 'evidence.json', 'captions.vtt'))
        sources = {'demo/judge_walkthrough/'+name:hashlib.sha256(('synthetic '+name).encode()).hexdigest()
                   for name in ('build_page.py','template.html','style.css','player.js')}
        self.sources.update(sources)
        validator = hashlib.sha256(b'synthetic preserved validator').hexdigest()
        self.sources['demo/mcp23017-effect/build_page.py'] = validator
        self.walkthrough = dict(schema='judge-walkthrough-receipt-v1', status='generated_from_validated_evidence',
            duration_seconds=108, cases=17, acceptance_checks=469, source_sha256=sources,
            experiment_source_sha256=M.load(self.result/'mcp23017/report.json')['input_sha256'],
            validator_sha256=validator, report_sha256=M.sha(self.result/'mcp23017/report.json'),
            audit_sha256=M.sha(self.result/'mcp23017-audit/audit.json'), artifact_sha256=self.hashes(d))
        self.json(d/'receipt.json', self.walkthrough)

    def finish(self):
        self.json(self.result/'current-physical-binding.json', self.binding)
        self.json(self.result/'source-manifest.json', self.sources)
        self.report = dict(schema='protocol-reviewer-v7', status='complete', revision=self.commit,
            environment=dict(image_id=self.image),
            sources_unchanged=True, demos=self.demos, walkthrough=self.walkthrough, current_physical_binding=self.binding,
            artifacts={p.name: M.sha(p) for p in self.result.iterdir() if p.is_file() and p.name != 'report.json'})
        self.json(self.result/'report.json', self.report)

    def validate(self):
        return M.validate_run(self.run, self.commit, self.sources)

    def test_complete_bound_fixture_accepts_actual_physical_row_schema(self):
        report, image = self.validate()
        self.assertEqual(image, self.image)
        self.assertEqual(set(report['demos']), M.DEMOS)
        self.assertEqual(set(self.binding['inputs'][0]), {'path', 'sha256', 'matches_tested_input'})

    def test_changed_nested_evidence_in_each_demo_is_rejected(self):
        for folder in ('trigger-repair', 'witness-reduction', 'mcp23017-autonomous', 'eeprom', 'mcp23017', 'spi', 'uart', 'recipe-preflight', 'repair-routed'):
            with self.subTest(folder=folder):
                path = self.result/folder/'raw/pins.csv'
                original = path.read_bytes()
                path.write_bytes(b'changed after accepted run')
                with self.assertRaisesRegex(ValueError, 'Evidence digest mismatch'):
                    self.validate()
                path.write_bytes(original)

    def test_missing_native_notices_and_sources_are_rejected(self):
        for name in ('trigger-repair/native/native/old/LICENSE.GPL-2.0',
                     'mcp23017-autonomous/native/complete_fix/NOTICE.txt',
                     'eeprom/drivers/old/eeprom_at2x.c', 'mcp23017/native/ATTRIBUTION.txt'):
            with self.subTest(name=name):
                path = self.result/name
                original = path.read_bytes()
                path.unlink()
                with self.assertRaisesRegex(ValueError, 'Missing or escaping evidence'):
                    self.validate()
                path.write_bytes(original)

    def test_changed_child_report_or_supplement_is_rejected(self):
        for name in ('spi/child/report.json', 'eeprom/trace-audit.json',
                     'mcp23017-audit/mutations/example/trace.json', 'trigger-repair/report.json'):
            with self.subTest(name=name):
                path = self.result/name
                original = path.read_bytes()
                self.json(path, {'altered': True})
                with self.assertRaises(ValueError):
                    self.validate()
                path.write_bytes(original)

    def test_child_source_claim_must_match_release(self):
        child = self.demos['witness_reduction']
        child['source_sha256']['src/project.v'] = '0'*64
        self.json(self.result/'witness-reduction/report.json', child)
        self.finish()
        with self.assertRaisesRegex(ValueError, 'Child source differs'):
            self.validate()

    def test_empty_or_altered_physical_binding_rejected(self):
        original = copy.deepcopy(self.binding)
        for inputs in ([], [dict(path='src/project.v', sha256='0'*64, matches_tested_input=True)]):
            self.binding['inputs'] = inputs
            self.finish()
            with self.assertRaisesRegex(ValueError, 'Physical input inventory mismatch'):
                self.validate()
        self.binding = original

    def test_cached_runtime_or_failed_wrapper_rejected(self):
        self.put(self.run/'host-runtime.txt', 'fresh_runtime=0\n')
        with self.assertRaisesRegex(ValueError, 'fresh-runtime'):
            self.validate()
        self.put(self.run/'host-runtime.txt', 'fresh_runtime=1\n')
        self.put(self.run/'host-status.txt', 'status=error\nexit_code=2\nsource_revision='+self.commit+'\n')
        with self.assertRaisesRegex(ValueError, 'Wrapper did not complete'):
            self.validate()

    def test_missing_new_chapters_and_walkthrough_are_rejected(self):
        for name in ('recipe-preflight/report.json', 'repair-routed/report.json',
                     'walkthrough/receipt.json', 'walkthrough/captions.vtt'):
            with self.subTest(name=name):
                path = self.result/name
                original = path.read_bytes()
                path.unlink()
                with self.assertRaises(ValueError):
                    self.validate()
                path.write_bytes(original)

    def test_new_audits_and_walkthrough_are_independently_reconstructed(self):
        self.validate()
        self.assertEqual({call.args[0] for call in self.chapter_audit.call_args_list},
                         {'recipe_preflight', 'repair_routed'})
        self.walkthrough_audit.assert_called_once_with(self.result/'walkthrough', self.result/'mcp23017')
        for key, folder in (('recipe_preflight','recipe-preflight'), ('repair_routed','repair-routed')):
            original = copy.deepcopy(self.demos[key])
            self.demos[key]['invented'] = True
            self.json(self.result/folder/'report.json', self.demos[key])
            self.finish()
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'fresh independent audit'):
                self.validate()
            self.demos[key] = original
            self.json(self.result/folder/'report.json', original)
        self.finish()

    def test_walkthrough_forgery_rejected_with_refreshed_hashes(self):
        path = self.result/'walkthrough/index.html'
        self.put(path, 'invented instead of recorded behavior')
        self.walkthrough['artifact_sha256']['index.html'] = M.sha(path)
        self.json(self.result/'walkthrough/receipt.json', self.walkthrough)
        self.finish()
        with self.assertRaisesRegex(ValueError, 'independently reconstructed evidence'):
            self.validate()

    def test_routed_model_and_new_chapter_inventory_cannot_be_substituted(self):
        path = self.result/'repair-routed/physical/netlist.v'
        original = path.read_bytes()
        self.put(path, 'different circuit')
        child = self.demos['repair_routed']
        child['artifact_sha256']['physical/netlist.v'] = M.sha(path)
        self.json(self.result/'repair-routed/report.json', child)
        self.finish()
        with self.assertRaisesRegex(ValueError, 'Evidence digest mismatch'):
            self.validate()
        path.write_bytes(original)
        child['artifact_sha256']['physical/netlist.v'] = M.sha(path)
        self.json(self.result/'repair-routed/report.json', child)
        self.put(self.result/'recipe-preflight/unbound-extra.txt', 'unbound')
        self.finish()
        with self.assertRaisesRegex(ValueError, 'Release child inventory differs'):
            self.validate()

    def test_generated_handoff_names_new_evidence_and_limits(self):
        text = M.readme(self.commit, 'review-release', self.image, 'physical.zip')
        self.assertIn('108-second MCP23017 walkthrough', text)
        self.assertIn('all nine demonstrations', text)
        self.assertIn('without SDF delay annotation', text)
        self.assertIn('No SDF timing', text)
        self.assertNotIn('not newly qualified on a routed netlist', text)

    def test_escaping_or_symlinked_artifact_rejected(self):
        for name in ('../escape', '/absolute', './alias', 'a//b', 'a\\b'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                M.safe(name)
        path = self.result/'spi/raw/pins.csv'
        outside = self.run/'outside'
        outside.write_bytes(path.read_bytes())
        path.unlink()
        path.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, 'Symlink evidence'):
            self.validate()


if __name__ == '__main__':
    unittest.main()
