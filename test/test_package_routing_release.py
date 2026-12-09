# SPDX-License-Identifier: Apache-2.0
"""Release-boundary controls: stale runs, changed logs and unsafe archives fail."""
import hashlib
import json
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from tools.package_routing_release import ROOT, bind_sources, load, sha, validate_release_checks, verify_archive
from tools.check_routing_submission import verify as submission_binding
from frozen_routing_fixture import copy_frozen_routing


class RoutingReleaseBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.frozen_temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.frozen_temp.cleanup)
        self.frozen_root = copy_frozen_routing(self.frozen_temp.name)

    def tearDown(self):
        self.temporary.cleanup()

    def checks(self):
        binding = submission_binding(self.frozen_root)
        self.hashes = {**binding['rtl_sha256'], 'src/config.json': binding['source_config_sha256'],
                       'info.yaml': binding['metadata_sha256'],
                       'demo/reviewer/runtime-manifest.json': sha(ROOT / 'demo/reviewer/runtime-manifest.json')}
        from tools.check_routing_release import expected_cell_models
        physical = dict(netlist_sha256=load(ROOT / 'results/pin_routing_evidence/physical_qualification.json')['exports']['nl']['sha256'],
                        cell_model_sha256=expected_cell_models())
        environment = dict(image_id='sha256:' + '0'*64, execution_network='none', source_readonly=True,
                           endpoint='unix:///fixture-only', runtime_manifest_sha256=self.hashes['demo/reviewer/runtime-manifest.json'])
        (self.root / 'image-inspect.json').write_text(json.dumps([dict(Id=environment['image_id'], Os='linux', Architecture='arm64')]))
        (self.root / 'physical-binding.json').write_text(json.dumps(physical))
        rows, artifacts = [], {}
        for name in ('runtime-preflight', 'promoted-source-binding', 'official-rtl', 'official-gates'):
            filename = name + '.log'
            data = (json.dumps(binding) if name == 'promoted-source-binding' else
                    json.dumps(dict(runtime_manifest_sha256=environment['runtime_manifest_sha256'])) if name == 'runtime-preflight'
                    else 'passed ' + name).encode()
            (self.root / filename).write_bytes(data)
            digest = hashlib.sha256(data).hexdigest(); artifacts[filename] = digest
            row = dict(name=name, command=['fixture-only', name], returncode=0, log=filename, log_sha256=digest)
            if name.startswith('official-'):
                kind = name.removeprefix('official-'); (self.root / kind).mkdir()
                tests = ['both_engines_reach_upper_half_and_final_word', 'stopped_clock_reset_invalidates_both_programs',
                         'peer_loading_pause_and_fault_do_not_change_running_trace',
                         'routes_permissions_and_conflict_preserve_peer', 'stopped_clock_reset_restores_default_routes']
                xml = self.root / kind / 'results.xml'
                xml.write_text('<testsuite>' + ''.join('<testcase classname="'+('test_routing_submission' if test in tests[-2:] else 'test_flex_submission')+'" name="'+test+'"/>' for test in tests) + '</testsuite>')
                row.update(results_xml=kind+'/results.xml', results_xml_sha256=sha(xml), tests=tests)
                row['command'] = ['make','-f','/work/test/Makefile','PROJECT_ROOT=/work','HARDWARE_PROFILE=flex-v3','SIM_BUILD=/checks/'+kind+'/sim_build',
                                  'COCOTB_RESULTS_FILE=/checks/'+kind+'/results.xml','CMD=/opt/oss-cad-suite/bin/iverilog',
                                  'ICARUS_BIN_DIR=/opt/reviewer/icarus-bin']
                if kind == 'gates':
                    row['command'] += ['GATES=yes','NETLIST=/physical/final/nl/tt_um_stephen_ebert_flex.nl.v','PDK_ROOT=/pdk']
            rows.append(row)
        artifacts = {path.relative_to(self.root).as_posix(): sha(path) for path in self.root.rglob('*') if path.is_file()}
        report = dict(schema='routing-release-checks-v1', status='passed', source_commit='test-commit',
                      source_tree='test-tree', source_sha256=self.hashes, sources_unchanged=True,
                      environment=environment, physical_binding=physical, checks=rows, artifacts=artifacts)
        self.write_report(report)
        return report

    def write_report(self, report):
        (self.root / 'report.json').write_text(json.dumps(report))

    def validate(self):
        return validate_release_checks(self.root, 'test-commit', 'test-tree', self.hashes)

    def test_wrong_xml_names_rejected_despite_fresh_hashes(self):
        report = self.checks(); path = self.root / 'rtl/results.xml'
        path.write_text(path.read_text().replace('stopped_clock_reset_invalidates_both_programs', 'unrelated_test'))
        report['artifacts']['rtl/results.xml'] = sha(path)
        report['checks'][2]['results_xml_sha256'] = sha(path)
        self.write_report(report)
        with self.assertRaisesRegex(ValueError, 'raw XML'):
            self.validate()

    def test_skipped_xml_rejected_despite_zero_exit(self):
        report = self.checks(); path = self.root / 'gates/results.xml'
        path.write_text(path.read_text().replace('/>', '><skipped/></testcase>', 1))
        report['artifacts']['gates/results.xml'] = sha(path)
        report['checks'][3]['results_xml_sha256'] = sha(path)
        self.write_report(report)
        with self.assertRaisesRegex(ValueError, 'raw XML'):
            self.validate()

    def test_wrong_gate_netlist_command_rejected(self):
        report = self.checks()
        report['checks'][3]['command'][-2] = 'NETLIST=/physical/another.v'
        self.write_report(report)
        with self.assertRaisesRegex(ValueError, 'compile command'):
            self.validate()

    def test_matching_release_checks(self):
        self.checks()
        self.assertEqual(self.validate()['status'], 'passed')

    def test_stale_source_revision_rejected(self):
        report = self.checks(); report['source_commit'] = 'earlier-release'; self.write_report(report)
        with self.assertRaisesRegex(ValueError, 'source or status'):
            self.validate()

    def test_changed_log_rejected(self):
        self.checks(); (self.root / 'official-gates.log').write_text('changed observations')
        with self.assertRaisesRegex(ValueError, 'digest mismatch'):
            self.validate()

    def test_omitted_required_check_rejected(self):
        report = self.checks(); report['checks'].pop(); self.write_report(report)
        with self.assertRaisesRegex(ValueError, 'missing or duplicated'):
            self.validate()

    def test_failed_check_rejected_even_with_passed_summary(self):
        report = self.checks(); report['checks'][0]['returncode'] = 1; self.write_report(report)
        with self.assertRaisesRegex(ValueError, 'Release check failed'):
            self.validate()

    def test_unlisted_evidence_rejected(self):
        self.checks(); (self.root / 'unlisted.log').write_text('unbound')
        with self.assertRaisesRegex(ValueError, 'inventory differs'):
            self.validate()

    def test_wrong_child_source_rejected(self):
        with self.assertRaisesRegex(ValueError, 'source differs'):
            bind_sources({'/work/src/flex_top.v': 'old'}, {'src/flex_top.v': 'new'})

    def archive(self, name='item.txt', data=b'original', mode=stat.S_IFREG | 0o644, manifest_data=None):
        archive = self.root / 'packet.zip'
        record = dict(sha256=hashlib.sha256(data).hexdigest(), bytes=len(data), mode=0o644)
        manifest = dict(schema='routing-release-files-v1', source_commit='fixture-only', files={name: record})
        if manifest_data is not None:
            manifest['files'][name]['sha256'] = hashlib.sha256(manifest_data).hexdigest()
        with zipfile.ZipFile(archive, 'x') as zipped:
            for filename, content, attributes in [(name, data, mode), ('MANIFEST.json', json.dumps(manifest).encode(), stat.S_IFREG | 0o644)]:
                info = zipfile.ZipInfo(filename); info.external_attr = attributes << 16
                zipped.writestr(info, content)
        return archive

    def test_unsafe_archive_path_rejected_before_extraction(self):
        archive = self.archive(name='../escape.txt')
        with self.assertRaisesRegex(ValueError, 'Unsafe member'):
            verify_archive(archive, self.root / 'restore')
        self.assertFalse((self.root / 'restore').exists())
        self.assertFalse((self.root.parent / 'escape.txt').exists())

    def test_archive_link_rejected_before_extraction(self):
        archive = self.archive(data=b'/etc/passwd', mode=stat.S_IFLNK | 0o644)
        with self.assertRaisesRegex(ValueError, 'Nonregular ZIP entry'):
            verify_archive(archive, self.root / 'restore')
        self.assertFalse((self.root / 'restore').exists())

    def test_archive_changed_bytes_rejected_before_extraction(self):
        archive = self.archive(manifest_data=b'promised')
        with self.assertRaisesRegex(ValueError, 'bytes or mode differ'):
            verify_archive(archive, self.root / 'restore')
        self.assertFalse((self.root / 'restore').exists())

    def test_archive_changed_executable_mode_rejected(self):
        archive = self.archive(mode=stat.S_IFREG | 0o755)
        with self.assertRaisesRegex(ValueError, 'bytes or mode differ'):
            verify_archive(archive, self.root / 'restore')
        self.assertFalse((self.root / 'restore').exists())


class RoutingControlSourceTests(unittest.TestCase):
    """Copied-source boundary fixtures follow the actual frozen child reports.

    The waveform auditor is excluded here; real retained captures are audited
    separately. These tests exercise coherent metadata edits with fresh hashes.
    """
    @staticmethod
    def source_path(name):
        if name == 'src/flex_core.v':
            return ROOT / 'experiments/flexibility/rtl/flex_core.v'
        return ROOT / name

    def setUp(self):
        from tools.package_routing_release import save
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name) / 'routing-controls'; self.root.mkdir()
        self.prefix = '/work/build/reviewer-output/result/routing-controls/'
        sources = ['src/flex_core.v', 'experiments/pin_routing/rtl/flex_loader.v',
            'experiments/pin_routing/rtl/flex_top.v', 'experiments/pin_routing/run.py',
            'experiments/pin_routing/testbench.v', 'experiments/pin_routing/plan.md',
            'experiments/pin_routing/check.py']
        compatibility = ['src/project.v', 'src/programmable_output.v',
            'experiments/flexibility/testbench.v', 'experiments/flexibility/run.py',
            'experiments/flexibility/plan.md', 'experiments/flexibility/firmware.py',
            'tools/uart_program.py', 'tools/hardware_profile.py', 'tools/protocol_program.py',
            'experiments/transaction_lifetime/program.py', 'experiments/robust_trigger/program.py']
        self.source_root = Path(self.temporary.name) / 'frozen-sources'
        for name in sources + compatibility:
            target = self.source_root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(self.source_path(name).read_bytes())
        self.hashes = {name: sha(self.source_path(name)) for name in sources + compatibility}
        self.report = dict(status='pass', inputs_unchanged=True, baseline_files_unchanged=True,
            source_hashes={name: self.hashes[name] for name in sources},
            compatibility_source_hashes={name: self.hashes[name] for name in compatibility}, controls=[])
        before = 'reset_all;frame(0,3,2);status(0,8);pass("invalid_readback_selector_rejected");'
        after = before.replace('frame(0,3,2)', 'frame(0,3,6)')
        for name in compatibility:
            destination = self.root / 'compatibility_sources' / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes((ROOT / name).read_bytes())
        fixture = self.root / 'compatibility_sources/experiments/flexibility/testbench.v'
        fixture.write_text(fixture.read_text().replace(before, after))
        self.report['compatibility_adjustment'] = dict(before=before, after=after, modified_fixture_sha256=sha(fixture))
        (self.root / 'candidate.v').write_text('\n'.join(self.source_path(name).read_text() for name in sources[:3]))
        copied = [self.prefix + 'compatibility_sources/' + name for name in compatibility]
        child = self.child('compatibility', copied[:3] + [self.prefix + 'candidate.v'] + copied[3:], 'flexibility_tb')
        self.report['compatibility'] = child
        save(self.root / 'compatibility/report.json', child)
        for name, before, after, marker in [
            ('ownership_validation_disabled',
             'assign route_conflict[0] = has_conflict(route_shadow[15:0], route_active[31:16]);',
             "assign route_conflict[0] = 1'b0;", 'FAIL status'),
            ('ownership_mask_disabled', 'descriptor[logical_bit*4 + 3] &&', "1'b1 &&", 'FAIL mapped OUT level')]:
            rtl = self.root / name / 'rtl'; rtl.mkdir(parents=True)
            (rtl / 'flex_loader.v').write_bytes((ROOT / sources[1]).read_bytes())
            (rtl / 'flex_top.v').write_text((ROOT / sources[2]).read_text().replace(before, after))
            child_sources = ['/work/src/flex_core.v', self.prefix + name + '/rtl/flex_loader.v',
                self.prefix + name + '/rtl/flex_top.v'] + ['/work/' + source for source in (
                'experiments/pin_routing/testbench.v', 'experiments/pin_routing/run.py',
                'experiments/pin_routing/plan.md', 'tools/uart_program.py',
                'tools/protocol_program.py', 'tools/hardware_profile.py')]
            child = self.child(name + '/run', child_sources, 'pin_routing_tb'); child['status'] = 'fail'
            save(self.root / name / 'run/report.json', child)
            (self.root / name / 'run/simulation.log').write_text(marker + '\n')
            self.report['controls'].append(dict(name=name, marker=marker, rejected=True,
                mutated_top_sha256=sha(rtl / 'flex_top.v'), report_sha256=sha(self.root / name / 'run/report.json')))

    def tearDown(self):
        self.temporary.cleanup()

    def child(self, folder, sources, module):
        directory = self.root / folder; (directory / 'sources').mkdir(parents=True)
        child = dict(source_hashes={}, source_snapshots={}, status='pass',
                     inputs_unchanged=True, compiled_from_snapshots=True)
        for index, name in enumerate(sources):
            source = (self.root / name[len(self.prefix):] if name.startswith(self.prefix)
                      else self.source_path(name.removeprefix('/work/')))
            snapshot = 'sources/%02d-%s' % (index, Path(name).name)
            (directory / snapshot).write_bytes(source.read_bytes())
            child['source_hashes'][name] = sha(source)
            child['source_snapshots'][name] = self.prefix + folder + '/' + snapshot
        child['compile_command'] = ['/opt/oss-cad-suite/bin/iverilog', '-g2012', '-s', module,
            '-o', self.prefix + folder + '/test.vvp'] + [child['source_snapshots'][name] for name in sources[:4]]
        return child

    def validate(self):
        from tools.package_routing_release import audit_routing_controls
        with patch('tools.package_routing_release.audit_architecture_observations'):
            audit_routing_controls(self.root, self.report, self.hashes, root=self.source_root)

    def update_compatibility(self):
        (self.root / 'compatibility/report.json').write_text(json.dumps(self.report['compatibility']))

    def test_complete_frozen_child_sources_and_commands(self):
        self.validate()

    def test_omitted_compatibility_rtl_rejected_with_coherent_child(self):
        child = self.report['compatibility']; name = self.prefix + 'compatibility_sources/src/project.v'
        del child['source_hashes'][name]; del child['source_snapshots'][name]
        self.update_compatibility()
        with self.assertRaisesRegex(ValueError, 'snapshot source inventory'):
            self.validate()

    def test_omitted_parent_source_rejected(self):
        del self.report['compatibility_source_hashes']['src/project.v']
        with self.assertRaisesRegex(ValueError, 'control source inventory'):
            self.validate()

    def test_omitted_mutation_testbench_rejected_with_fresh_hash(self):
        row = self.report['controls'][0]; path = self.root / row['name'] / 'run/report.json'
        child = load(path); name = '/work/experiments/pin_routing/testbench.v'
        del child['source_hashes'][name]; del child['source_snapshots'][name]
        path.write_text(json.dumps(child)); row['report_sha256'] = sha(path)
        with self.assertRaisesRegex(ValueError, 'snapshot source inventory'):
            self.validate()

    def test_compatibility_compile_unbound_source_rejected(self):
        self.report['compatibility']['compile_command'][-1] = '/work/other-candidate.v'
        self.update_compatibility()
        with self.assertRaisesRegex(ValueError, 'Control compile command'):
            self.validate()

    def test_mutation_compile_unbound_source_rejected_with_fresh_hash(self):
        row = self.report['controls'][1]; path = self.root / row['name'] / 'run/report.json'
        child = load(path); child['compile_command'][-1] = '/work/other-testbench.v'
        path.write_text(json.dumps(child)); row['report_sha256'] = sha(path)
        with self.assertRaisesRegex(ValueError, 'Control compile command'):
            self.validate()


class RoutingTimingEvidenceTests(unittest.TestCase):
    """Synthetic records exercise the auditor; these are not RTL evidence."""
    def setUp(self):
        import copy
        from tools.check_flex_timing_migration import execution_cases, LostJpinTargetBit
        from tools.package_routing_release import save
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        baseline = execution_cases(hardware_profile='flex-v3')
        wrong = copy.deepcopy(baseline)
        for case in wrong:
            case['pin_mapping'][0], case['pin_mapping'][2] = case['pin_mapping'][2], case['pin_mapping'][0]
        self.report = {'rtl_pin_observation_cycles': 5974}
        for folder, key, predicted in [('isa', 'isa', baseline),
            ('lost-jpin-bit-control', 'lost_jpin_bit_control', execution_cases(LostJpinTargetBit, 'flex-v3')),
            ('wrong-physical-pin-control', 'wrong_physical_pin_control', wrong)]:
            place = self.root / folder; place.mkdir()
            observed = dict(status='passed' if key == 'isa' else 'failed', cases=[], mismatches=[])
            for original, expected in zip(baseline, predicted):
                actual = dict(id=original['id'], received=original['received'], observations=copy.deepcopy(original['expected']))
                if key == 'wrong_physical_pin_control':
                    actual['observations'][0]['physical_output'] ^= 1
                observed['cases'].append(actual)
                for cycle, (seen, wanted) in enumerate(zip(actual['observations'], expected['expected'])):
                    if seen != wanted:
                        observed['mismatches'].append(dict(id=expected['id'], cycle=cycle, expected=wanted, actual=seen))
                if actual['received'] != expected['received']:
                    observed['mismatches'].append(dict(id=expected['id'], expected_rx=expected['received'], actual_rx=actual['received']))
            save(place/'cases.json',predicted); save(place/'metrics.json',observed)
            (place/'results.xml').write_text('<testsuite><testcase name="extended_timing_semantics">'+
                ('' if key == 'isa' else '<failure/>')+'</testcase></testsuite>')
            (place/'simulation.log').write_text('synthetic boundary fixture')
            self.report[key] = dict(passed=key=='isa',rejected=key!='isa',returncode=0 if key=='isa' else 2,
                cases=22,observed_cases=22,mismatch_count=len(observed['mismatches']))
            self.refresh(folder,key)

    def tearDown(self):
        self.temporary.cleanup()

    def refresh(self,folder,key):
        self.report[key]['artifacts']={p.name:sha(p) for p in (self.root/folder).iterdir()}

    def validate(self):
        from tools.package_routing_release import audit_timing_isa
        audit_timing_isa(self.root,self.report)

    def test_matching_routing_matrix(self):
        self.validate()

    def test_duplicate_isa_case_rejected_even_with_new_hash(self):
        from tools.package_routing_release import save
        path=self.root/'isa/cases.json'; cases=load(path); cases[-1]=cases[-2]; save(path,cases)
        self.refresh('isa','isa')
        with self.assertRaisesRegex(ValueError,'coverage differs'):
            self.validate()

    def test_physical_observation_cannot_be_omitted(self):
        from tools.package_routing_release import save
        for filename,field in [('cases.json','expected'),('metrics.json','observations')]:
            path=self.root/'isa'/filename; data=load(path)
            case=data[0] if isinstance(data,list) else data['cases'][0]
            del case[field][0]['physical_output'];save(path,data)
        self.refresh('isa','isa')
        with self.assertRaisesRegex(ValueError,'physical observations missing'):
            self.validate()

    def test_skipped_control_is_not_a_detected_failure(self):
        path=self.root/'wrong-physical-pin-control/results.xml'
        path.write_text(path.read_text().replace('<failure/>','<skipped/>'))
        self.refresh('wrong-physical-pin-control','wrong_physical_pin_control')
        with self.assertRaisesRegex(ValueError,'did not fail its assertion'):
            self.validate()

    def test_control_cannot_claim_unrecorded_mismatches(self):
        self.report['lost_jpin_bit_control']['mismatch_count']+=1
        with self.assertRaisesRegex(ValueError,'mismatch accounting'):
            self.validate()

    def test_nondefault_mapping_cannot_be_replaced_by_fixed_bank(self):
        from tools.package_routing_release import save
        path=self.root/'isa/cases.json';cases=load(path);cases[0]['pin_mapping']=[0,1,2,3];save(path,cases)
        self.refresh('isa','isa')
        with self.assertRaisesRegex(ValueError,'physical descriptor differs'):
            self.validate()


if __name__ == '__main__':
    unittest.main()
