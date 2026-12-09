"""Reviewer acceptance tests using temporary evidence and committed summaries.

No simulations, Docker, prior build products or mocked acceptance functions.
Passing these tests checks the reviewer gates, not the hardware experiments.
"""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ReviewerRunnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location(
            'reviewer_runner_under_test', ROOT / 'demo/reviewer/run.py')
        cls.runner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.runner)
        cls.spi = json.loads((ROOT / 'results/spi_g6_capability.json').read_text())['report']
        cls.uart = json.loads((ROOT / 'results/uart_ft232r.json').read_text())['report']

    def audit_fixture(self, mutate=None):
        """Exercise real file reads, containment and hashes on a small manifest."""
        digest = lambda data: hashlib.sha256(data).hexdigest()
        with tempfile.TemporaryDirectory(prefix='reviewer-acceptance-') as temporary:
            directory = Path(temporary) / 'demo'
            directory.mkdir()
            (directory / 'child').mkdir()
            files = {'index.html': b'<html>fixture</html>\n',
                     'observations.jsonl': b'{"fixture":true}\n',
                     'child/report.json': b'{"fixture":"child"}\n'}
            for name, data in files.items():
                (directory / name).write_bytes(data)
            sources = {'src/project.v': digest(b'synthetic source\n')}
            report = dict(status='complete', source_hashes=copy.deepcopy(sources),
                          source_hashes_after_run=copy.deepcopy(sources),
                          artifacts={name: digest(data) for name, data in files.items()
                                     if name != 'child/report.json'},
                          child_reports={'child/report.json': digest(files['child/report.json'])})
            if mutate:
                mutate(directory, report, sources)
            (directory / 'report.json').write_text(json.dumps(report))
            return self.runner.audit_child(directory, sources)

    def test_positive_manifest_and_recorded_demonstration_summaries(self):
        report, counts = self.audit_fixture()
        self.assertEqual(report['status'], 'complete')
        self.assertEqual(counts, {'artifacts': 2, 'child_reports': 1})
        self.assertIsNone(self.runner.assess(copy.deepcopy(self.spi), copy.deepcopy(self.uart)))

    def test_changed_artifact_or_child_report_is_rejected(self):
        for name in ('observations.jsonl', 'child/report.json'):
            with self.subTest(name=name):
                def mutate(directory, report, sources):
                    (directory / name).write_bytes(b'changed after hashing\n')
                with self.assertRaisesRegex(ValueError, 'Evidence digest mismatch'):
                    self.audit_fixture(mutate)

    def test_wrong_source_identity_or_changed_source_is_rejected(self):
        for changed_during_run in (False, True):
            with self.subTest(changed_during_run=changed_during_run):
                def mutate(directory, report, sources):
                    report['source_hashes_after_run']['src/project.v'] = '0' * 64
                    if not changed_during_run:
                        report['source_hashes']['src/project.v'] = '0' * 64
                message = 'source changed' if changed_during_run else 'Source does not match'
                with self.assertRaisesRegex(ValueError, message):
                    self.audit_fixture(mutate)

    def test_incomplete_status_or_manifest_is_rejected(self):
        for defect in ('inconclusive', 'error', 'artifacts', 'child_reports', 'page'):
            with self.subTest(defect=defect):
                def mutate(directory, report, sources):
                    if defect in ('inconclusive', 'error'):
                        report['status'] = defect
                    elif defect == 'page':
                        del report['artifacts']['index.html']
                    else:
                        report[defect] = {}
                with self.assertRaises(ValueError):
                    self.audit_fixture(mutate)

    def test_matching_hash_does_not_allow_an_escaping_evidence_path(self):
        for form in ('parent', 'absolute', 'symlink'):
            with self.subTest(form=form):
                def mutate(directory, report, sources):
                    outside = directory.parent / 'outside.json'
                    outside.write_bytes(b'valid bytes outside the evidence directory\n')
                    if form == 'parent':
                        name = '../outside.json'
                    elif form == 'absolute':
                        name = str(outside)
                    else:
                        name = 'linked.json'
                        (directory / name).symlink_to(outside)
                    report['artifacts'][name] = hashlib.sha256(outside.read_bytes()).hexdigest()
                with self.assertRaisesRegex(ValueError, 'Evidence path escapes'):
                    self.audit_fixture(mutate)

    def test_spi_unknown_answer_and_missing_controls_are_rejected(self):
        for defect in ('unknown_bound', 'positive_coverage', 'shifted_coverage',
                       'altered_write_rejected', 'altered_input_rejected', 'undetected_mutant'):
            with self.subTest(defect=defect):
                spi, uart = copy.deepcopy(self.spi), copy.deepcopy(self.uart)
                if defect == 'unknown_bound':
                    next(a for a in spi['answers'] if a['gap_ns'] == 150)['verdict'] = 'unknown'
                elif defect == 'positive_coverage':
                    spi['agreement']['positive_control_cases'] -= 1
                elif defect == 'shifted_coverage':
                    spi['agreement']['altered_input_control_cases'] -= 1
                elif defect == 'undetected_mutant':
                    spi['groups']['mutated_write']['passed'] = 2048
                else:
                    spi['agreement'][defect] = False
                with self.assertRaises(ValueError):
                    self.runner.assess(spi, uart)

    def test_uart_incomplete_coverage_or_mutation_failure_is_rejected(self):
        for defect in ('matrix', 'valid', 'bad_stop', 'short_start', 'mutant_valid',
                       'mutant_bad_stop', 'controls_verified', 'baseline_short_start_verified',
                       'shifted_input_rejected', 'analytical_window_fit'):
            with self.subTest(defect=defect):
                spi, uart = copy.deepcopy(self.spi), copy.deepcopy(self.uart)
                if defect == 'matrix':
                    uart['agreement']['cases'] -= 1
                elif defect in ('valid', 'bad_stop', 'short_start'):
                    # Leave the acceptance flags true to test the independent count gate.
                    group = uart['groups']['aligned7_repair'][defect]
                    group['cases'] -= 1
                    group['passed'] -= 1
                elif defect == 'mutant_valid':
                    uart['groups']['mutated_stop_check']['valid']['passed'] -= 1
                elif defect == 'mutant_bad_stop':
                    uart['groups']['mutated_stop_check']['bad_stop']['passed'] = 1
                else:
                    uart[defect] = False
                with self.assertRaises(ValueError):
                    self.runner.assess(spi, uart)


class EepromReviewerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location(
            'eeprom_reviewer_under_test', ROOT / 'demo/reviewer/run.py')
        cls.runner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.runner)
        cls.record = json.loads((ROOT/'results/eeprom_breakpoint.json').read_text())

    def summaries(self):
        report = copy.deepcopy(self.record)
        # Audit fixtures exercise acceptance and binding only. They are not
        # substituted for the real auditors in a reviewer run.
        native = dict(schema='eeprom-native-source-audit-v1', status='passed',
                      experiment_status='passed', checks=[dict(passed=True) for _ in range(68)])
        trace = dict(schema='protocol-eeprom-independent-trace-audit-v1', status='passed',
                     failures=[], cases=[dict(id=c['id'], status='passed') for c in report['cases']],
                     comparisons=copy.deepcopy(report['comparisons']))
        return report, native, trace

    def fixture(self, mutate=None):
        with tempfile.TemporaryDirectory(prefix='eeprom-reviewer-gate-') as folder:
            directory = Path(folder)
            report, native, trace = self.summaries()
            sources = dict(report['source_sha256'])
            sources.update({p: hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in
                            ('tools/audit_eeprom_driver_source.py', 'tools/audit_eeprom_breakpoint_traces.py')})
            report['drivers']['source_input'] = dict(mode='offline', directory='/explicit/cache')
            (directory/'payload.json').write_bytes(b'synthetic evidence\n')
            report['artifacts'] = {'payload.json': self.runner.sha(directory/'payload.json')}
            (directory/'report.json').write_text(json.dumps(report))
            digest = self.runner.sha(directory/'report.json')
            native.update(report_sha256=digest, experiment_source_revision=report['source_revision'],
                          auditor_sha256=sources['tools/audit_eeprom_driver_source.py'])
            trace.update(report_sha256=digest, source_revision=report['source_revision'],
                         audit_source_sha256=sources['tools/audit_eeprom_breakpoint_traces.py'],
                         artifact_hashes_verified=1)
            if mutate:
                mutate(directory, report, native, trace, sources)
            (directory/'native-source-audit.json').write_text(json.dumps(native))
            (directory/'trace-audit.json').write_text(json.dumps(trace))
            (directory/'index.html').write_text('<html>synthetic viewer fixture</html>')
            return self.runner.audit_eeprom(directory, sources, self.record['source_revision'])

    def test_complete_recorded_matrix_and_bound_audits_are_accepted(self):
        self.assertIsNone(self.runner.assess_eeprom(*self.summaries()))
        report, audit = self.fixture()
        self.assertEqual(audit['independently_decoded_cases'], 18)
        self.assertEqual(audit['native_source_checks'], 68)
        self.assertEqual(set(audit['supplemental_sha256']),
                         {'native-source-audit.json', 'trace-audit.json', 'index.html', 'firmware.json'})

    def test_missing_or_duplicate_primary_control_and_comparison_are_rejected(self):
        for defect in ('missing_primary', 'duplicate', 'missing_stale', 'baseline', 'decoded_case', 'decoded_pair'):
            with self.subTest(defect=defect):
                report, native, trace = self.summaries()
                if defect == 'missing_primary':
                    report['cases'].pop(0)
                elif defect == 'duplicate':
                    report['cases'][-1] = copy.deepcopy(report['cases'][0])
                elif defect == 'missing_stale':
                    report['cases'] = [c for c in report['cases'] if c['id'] != 'stale_choice_rejected']
                elif defect == 'baseline':
                    report['comparisons'].pop()
                elif defect == 'decoded_case':
                    trace['cases'].pop()
                else:
                    trace['comparisons'].pop()
                with self.assertRaises(ValueError):
                    self.runner.assess_eeprom(report, native, trace)

    def test_failed_or_incomplete_audit_cannot_be_masked_by_passed_experiment(self):
        for defect in ('native_status', 'native_checks', 'trace_status', 'trace_failures',
                       'decoded_status', 'case_status', 'xml', 'timeout'):
            with self.subTest(defect=defect):
                report, native, trace = self.summaries()
                if defect == 'native_status': native['status'] = 'failed'
                elif defect == 'native_checks': native['checks'][0]['passed'] = False
                elif defect == 'trace_status': trace['status'] = 'failed'
                elif defect == 'trace_failures': trace['failures'] = ['mismatch']
                elif defect == 'decoded_status': trace['cases'][0]['status'] = 'failed'
                elif defect == 'case_status': report['cases'][0]['passed'] = False
                elif defect == 'xml': report['xml_passed'] = False
                else: report['timed_out'] = True
                with self.assertRaises(ValueError):
                    self.runner.assess_eeprom(report, native, trace)

    def test_audits_and_artifacts_must_bind_this_report_and_source(self):
        for defect in ('native_report', 'trace_report', 'auditor', 'source', 'payload', 'artifact_count'):
            with self.subTest(defect=defect):
                def mutate(directory, report, native, trace, sources):
                    if defect == 'native_report': native['report_sha256'] = '0'*64
                    elif defect == 'trace_report': trace['report_sha256'] = '0'*64
                    elif defect == 'auditor': trace['audit_source_sha256'] = '0'*64
                    elif defect == 'source': sources['src/project.v'] = '0'*64
                    elif defect == 'payload': (directory/'payload.json').write_bytes(b'changed')
                    else: trace['artifact_hashes_verified'] = 0
                with self.assertRaises(ValueError):
                    self.fixture(mutate)


class Mcp23017ReviewerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location(
            'mcp_reviewer_under_test', ROOT/'demo/reviewer/run.py')
        cls.runner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.runner)
        cls.record = json.loads((ROOT/'results/mcp23017_effect_breakpoint.json').read_text())
        cls.inputs, cls.plan, cls.mutations = cls.runner.mcp_contract()

    def summaries(self):
        cases = [dict(spec=copy.deepcopy(row['spec']), final=copy.deepcopy(row['native_final']),
                      failure=row['failure'], expected_rejection=row['expected_rejection'],
                      trace='traces/'+row['spec']['id']+'.json')
                 for row in self.record['integration']['outcomes']]
        report = dict(schema='mcp23017-public-effect-v1', status='passed', process_returncode=0,
                      comparative_advantage_established=False, cases=cases,
                      firmware=dict(word_count=63, words=list(range(63)), labels={}),
                      checks=[dict(name=n, passed=True) for n in ('complete_frozen_workload',
                          'source_unchanged_during_run', 'native_artifacts_unchanged', 'simulation_completed')])
        audit = dict(schema='mcp23017-receipt-adversarial-audit-v1', status='passed',
                     originals_unchanged=True, mutations=copy.deepcopy(self.record['receipt_audit']['mutations']),
                     positive_checks=[dict(name=n, passed=True) for n in ('complete_workload',
                         'completed_original_report', 'report_observations_binding', 'input_manifest_binding')])
        return report, audit

    def baseline_trace(self, row):
        """Synthetic transport receipt for real binding/mutation functions.

        This is a small acceptance fixture, not RTL evidence. It avoids prior
        build products, simulation, and mocking the acceptance implementation.
        """
        trace = dict(native_final=copy.deepcopy(row['final']), native_ipc=[],
                     transfers=[], wire_violations=[], responses=[],
                     effect_edges=[dict(cycle=100, effect=dict(irq_before=True, irq_after=False))],
                     irq_edges=[dict(cycle=1, level=0, initializing=True),
                                dict(cycle=109, level=1, initializing=False)])
        for phase, reg, byte, irq in [('dump', 14, 1, 1), ('dump', 16, 1, 0),
                                     ('handler', 14, 0, 0), ('handler', 16, 1, 0), ('handler', 18, 1, 0)]:
            request = dict(kind='bus_read_request', phase=phase, register=reg, count=2)
            read = dict(kind='bus_read', phase=phase, register=reg, value=byte,
                        bytes=[byte, 0], irq_after=irq)
            trace['transfers'].append(dict(request=copy.deepcopy(request), sampled_bytes=[byte, 0], irq_pending=irq))
            trace['native_ipc'] += [dict(direction='request', payload=request),
                                    dict(direction='reply', payload=[byte, 0, irq]),
                                    dict(direction='request', payload=read)]
        trace['native_ipc'].append(dict(direction='request', payload=copy.deepcopy(row['final'])))
        return trace

    def fixture(self, mutate=None):
        from tools.audit_mcp23017_effect import mutate as corrupt
        from tools.check_mcp23017_effect import assess
        with tempfile.TemporaryDirectory(prefix='mcp-reviewer-gate-') as folder:
            directory, audit_dir = Path(folder)/'mcp23017', Path(folder)/'audit'
            directory.mkdir(); audit_dir.mkdir()
            def write(path, data):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(data))
            report, audit = self.summaries()
            sources = {name: self.runner.sha(ROOT/name) for name in self.inputs}
            sources['tools/audit_mcp23017_effect.py'] = self.runner.sha(ROOT/'tools/audit_mcp23017_effect.py')
            report['input_sha256'] = dict(sources)
            del report['input_sha256']['tools/audit_mcp23017_effect.py']
            for name in self.inputs:
                path = directory/'source'/name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes((ROOT/name).read_bytes())
            write(directory/'source_hashes.json', report['input_sha256'])
            write(directory/'plan.json', self.plan)
            report['plan_sha256'] = self.runner.sha(directory/'plan.json')
            write(directory/'observations.json', report['cases'])
            (directory/'results.xml').write_text('<fixture/>')
            native = directory/'native'; native.mkdir()
            (native/'native_debugfs').write_bytes(b'synthetic native binary fixture')
            (native/'LICENSE.GPL-2.0').write_bytes(b'synthetic license fixture')
            (native/'shim.c').write_bytes((ROOT/'experiments/mcp23017_debugfs_shim.c').read_bytes())
            (native/'launcher.py').write_bytes((ROOT/'experiments/mcp23017_debugfs_source.py').read_bytes())
            report['native_manifest'] = dict(binary_sha256=self.runner.sha(native/'native_debugfs'),
                shim_sha256=sources['experiments/mcp23017_debugfs_shim.c'],
                launcher_sha256=sources['experiments/mcp23017_debugfs_source.py'])
            write(native/'manifest.json', report['native_manifest'])
            baseline = report['cases'][0]
            trace = self.baseline_trace(baseline)
            for row in report['cases']:
                write(directory/row['trace'], trace if row is baseline else dict(effect_edges=[], irq_edges=[]))
            report['artifacts'] = {str(p.relative_to(directory)): self.runner.sha(p)
                                   for p in directory.rglob('*') if p.is_file()}
            write(directory/'report.json', report)
            originals = [directory/'report.json', directory/'observations.json']
            originals += [directory/row['trace'] for row in report['cases']]
            audit['original_sha256'] = {str(p): self.runner.sha(p) for p in originals}
            audit['code_sha256'] = {name: sources[name] for name in
                                   ('tools/audit_mcp23017_effect.py', 'tools/check_mcp23017_effect.py')}
            audit['positive_checks'] += [dict(name=prefix+name, passed=True)
                for name in report['input_sha256'] for prefix in ('source_snapshot:', 'current_source:')]
            audit['positive_checks'] += [dict(name='artifact_hash:'+name, passed=True)
                                         for name in report['artifacts']]
            audit['mutations'] = []
            for name, detector in self.mutations.items():
                row, changed = copy.deepcopy(baseline), copy.deepcopy(trace)
                corrupt(name, row, changed)
                case = audit_dir/'mutations'/name
                write(case/'observations.json', [row]); write(case/row['trace'], changed)
                checks = assess(case, [row])
                write(case/'checks.json', checks)
                failed = [c['name'] for c in checks if not c['passed']]
                expected = row['spec']['id']+':'+detector
                audit['mutations'].append(dict(name=name, expected_detector=expected,
                                               failed_checks=failed, rejected=expected in failed))
            (directory/'index.html').write_text('<html>recorded digital fixture</html>')
            if mutate:
                mutate(directory, audit_dir, report, audit, sources)
            write(audit_dir/'audit.json', audit)
            return self.runner.audit_mcp23017(directory, audit_dir, sources)

    def test_complete_case_matrix_and_source_bound_audit_are_accepted(self):
        self.assertIsNone(self.runner.assess_mcp23017(*self.summaries()))
        report, audit = self.fixture()
        self.assertEqual(len(report['cases']), 17)
        self.assertEqual(audit['mutations'], 16)
        self.assertEqual(audit['clear_delays_cycles'], [9])
        self.assertEqual(len(audit['mutation_artifact_sha256']), 48)
        self.assertEqual(set(audit['supplemental_sha256']), {'index.html', 'firmware.json'})

    def test_missing_case_control_or_expected_effect_is_rejected(self):
        for defect in ('missing_case', 'duplicate', 'stale', 'old_loss', 'fixed_delivery', 'mock_irq', 'locks', 'firmware'):
            with self.subTest(defect=defect):
                report, audit = self.summaries()
                if defect == 'missing_case': report['cases'].pop()
                elif defect == 'duplicate': report['cases'][-1] = copy.deepcopy(report['cases'][0])
                elif defect == 'stale': report['cases'][-1]['expected_rejection'] = False
                elif defect == 'old_loss': report['cases'][0]['final']['delivered'] = 1
                elif defect == 'fixed_delivery': report['cases'][6]['final']['delivered'] = 0
                elif defect == 'mock_irq': report['cases'][3]['final']['irq_pending'] = 0
                elif defect == 'locks': report['cases'][0]['final']['lock_held'][0] = 1
                else: report['firmware']['words'].pop()
                with self.assertRaises(ValueError): self.runner.assess_mcp23017(report, audit)

    def test_incomplete_failed_or_mislabeled_mutations_are_rejected(self):
        for defect in ('missing', 'duplicate', 'unrejected', 'wrong_detector', 'wrong_failures', 'positive', 'originals', 'advantage'):
            with self.subTest(defect=defect):
                report, audit = self.summaries()
                if defect == 'missing': audit['mutations'].pop()
                elif defect == 'duplicate': audit['mutations'][-1] = copy.deepcopy(audit['mutations'][0])
                elif defect == 'unrejected': audit['mutations'][0]['rejected'] = False
                elif defect == 'wrong_detector': audit['mutations'][0]['expected_detector'] = 'unrelated'
                elif defect == 'wrong_failures': audit['mutations'][0]['failed_checks'] = ['unrelated']
                elif defect == 'positive': audit['positive_checks'][0]['passed'] = False
                elif defect == 'originals': audit['originals_unchanged'] = False
                else: report['comparative_advantage_established'] = True
                with self.assertRaises(ValueError): self.runner.assess_mcp23017(report, audit)

    def test_original_report_source_and_mutation_files_are_bound(self):
        for defect in ('original_digest', 'omitted_original', 'auditor', 'source', 'artifact',
                       'mutation_checks', 'mutation_trace', 'omitted_artifact_check'):
            with self.subTest(defect=defect):
                def mutate(directory, audit_dir, report, audit, sources):
                    if defect == 'original_digest': audit['original_sha256'][str(directory/'report.json')] = '0'*64
                    elif defect == 'omitted_original': audit['original_sha256'].pop(str(directory/'observations.json'))
                    elif defect == 'auditor': audit['code_sha256']['tools/audit_mcp23017_effect.py'] = '0'*64
                    elif defect == 'source': sources['src/project.v'] = '0'*64
                    elif defect == 'artifact': (directory/'results.xml').write_text('<changed/>')
                    elif defect == 'mutation_checks':
                        path = audit_dir/'mutations/extra_irq_pulse/checks.json'
                        checks = json.loads(path.read_text()); checks[0]['passed'] = False
                        path.write_text(json.dumps(checks))
                    elif defect == 'mutation_trace':
                        path = audit_dir/'mutations/extra_irq_pulse'/report['cases'][0]['trace']
                        data = json.loads(path.read_text()); data['fixture_tampering'] = True
                        path.write_text(json.dumps(data))
                    else: audit['positive_checks'] = [c for c in audit['positive_checks'] if c['name'] != 'artifact_hash:results.xml']
                with self.assertRaises(ValueError): self.fixture(mutate)

    def test_native_binary_and_precise_manifest_are_bound(self):
        for defect in ('binary', 'input_missing', 'plan', 'native_manifest'):
            with self.subTest(defect=defect):
                def mutate(directory, audit_dir, report, audit, sources):
                    if defect == 'binary': (directory/'native/native_debugfs').write_bytes(b'changed')
                    elif defect == 'plan': (directory/'plan.json').write_text('{}')
                    else:
                        if defect == 'input_missing': report['input_sha256'].pop('src/project.v')
                        else: report['native_manifest']['binary_sha256'] = '0'*64
                        (directory/'report.json').write_text(json.dumps(report))
                with self.assertRaises(ValueError): self.fixture(mutate)

    def test_combined_page_preserves_all_demos_and_labels_recorded_evidence(self):
        eeprom = json.loads((ROOT/'results/eeprom_breakpoint.json').read_text())
        mcp, _ = self.summaries()
        report = dict(revision='a'*40, demos=dict(
            eeprom=dict(outcomes={c['id']: c['driver_final'] for c in eeprom['cases']
                                 if c['id'].startswith('fixed_')}),
            mcp23017_autonomous=dict(cases=36, decoded_register_reads=136, corruption_controls=6),
            mcp23017=dict(cases=17, firmware_words=63,
                outcomes={r['spec']['id']: r['final'] for r in mcp['cases']},
                audit=dict(mutations=16, clear_delays_cycles=[9]))))
        with tempfile.TemporaryDirectory(prefix='reviewer-page-') as folder:
            directory = Path(folder)
            self.runner.render(report, directory)
            text = (directory/'index.html').read_text()
            for link in ('mcp23017-autonomous/index.html', 'mcp23017-autonomous/audit.json',
                         'mcp23017-autonomous/plan.json', 'mcp23017-autonomous/observations.json',
                         'mcp23017/index.html', 'eeprom/index.html', 'spi/index.html',
                         'uart/index.html', 'mcp23017-audit/audit.json'):
                self.assertIn('href="'+link+'"', text)
            self.assertIn('Recorded digital evidence, not live physical control', text)
            self.assertIn('450 ns at the declared 20 MHz', text)
            self.assertIn('0 notifications before the upstream fix → 1 afterward', text)
            self.assertIn('Ordinary effect-aware callbacks reproduce the same outcomes', text)
            self.assertIn('No host commands after arming', text)
            self.assertLess(text.index('mcp23017/index.html'), text.index('mcp23017-autonomous/index.html'))
            self.assertIn('The chip does not compare models or execute Linux', text)
            self.assertIn('without delay annotation', text)



class AutonomousReviewerAcceptanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location(
            'autonomous_reviewer_under_test', ROOT/'demo/reviewer/run.py')
        cls.runner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.runner)
        cls.record = json.loads((ROOT/'results/mcp23017_autonomous.json').read_text())
        cls.plan = json.loads((ROOT/'experiments/mcp23017_autonomous/plan.json').read_text())

    def fixture(self):
        # Summary acceptance fixture, not newly executed hardware evidence.
        controls = ('host_mutation', 'wrong_delivery', 'event_outside_intfb',
                    'clock_high_extension', 'missing_irq_clear', 'native_value')
        return dict(schema='mcp23017-autonomous-independent-audit-v1', passed=True,
                    pin_and_native_gate_passed=True, cases=36, decoded_register_reads=136,
                    public_pin_rows=self.record['public_pin_states'],
                    results=copy.deepcopy(self.record['expected_results']),
                    corruption_controls={name: dict(rejected=True, reason='synthetic rejection fixture')
                                         for name in controls})

    def test_complete_frozen_summary_accepted(self):
        self.assertIsNone(self.runner.assess_autonomous(self.fixture(), self.plan))

    def test_failed_missing_or_duplicate_outcomes_rejected(self):
        for defect in ('failed', 'gate', 'missing', 'duplicate', 'reorder', 'read_count', 'pin_count'):
            with self.subTest(defect=defect):
                audit = self.fixture()
                if defect == 'failed': audit['passed'] = False
                elif defect == 'gate': audit['pin_and_native_gate_passed'] = False
                elif defect == 'missing': audit['results'].pop()
                elif defect == 'duplicate': audit['results'][-1] = copy.deepcopy(audit['results'][0])
                elif defect == 'reorder': audit['results'].reverse()
                elif defect == 'read_count': audit['decoded_register_reads'] -= 1
                else: audit['public_pin_rows'] -= 1
                with self.assertRaises(ValueError): self.runner.assess_autonomous(audit, self.plan)

    def test_old_loss_complete_repair_and_intermediate_lock_are_required(self):
        for variant, condition, field in (
            ('old', 'during_intfb', 'delivered'),
            ('complete_fix', 'during_intfb', 'delivered'),
            ('race_fix', 'during_intfb', 'final_irq'),
            ('race_fix', 'no_event', 'final_lock'),
            ('old', 'before_handler', 'delivered')):
            with self.subTest(variant=variant, condition=condition, field=field):
                audit = self.fixture()
                row = next(r for r in audit['results'] if r['variant'] == variant and r['condition'] == condition)
                row[field] ^= 1
                with self.assertRaises(ValueError): self.runner.assess_autonomous(audit, self.plan)

    def test_corruption_controls_cannot_be_omitted_renamed_or_unrejected(self):
        for defect in ('missing', 'renamed', 'accepted', 'unexplained'):
            with self.subTest(defect=defect):
                audit = self.fixture(); controls = audit['corruption_controls']
                if defect == 'missing': controls.pop('host_mutation')
                elif defect == 'renamed': controls['unrelated'] = controls.pop('host_mutation')
                elif defect == 'accepted': controls['host_mutation']['rejected'] = False
                else: controls['host_mutation']['reason'] = ''
                with self.assertRaises(ValueError): self.runner.assess_autonomous(audit, self.plan)

    def test_runtime_locks_exact_native_sources_and_license(self):
        from experiments.mcp23017_autonomous.native import SOURCES, LICENSE_HASH
        lock = json.loads((ROOT/'demo/reviewer/runtime-manifest.json').read_text())
        cache = lock['mcp23017_autonomous_sources']
        expected = {name: digest for name, revision, digest in SOURCES.values()}
        expected['Linux-GPL-2.0.txt'] = LICENSE_HASH
        self.assertEqual({name: item['sha256'] for name, item in cache['files'].items()}, expected)
        for name, revision, digest in SOURCES.values():
            self.assertIn('/'+revision+'/', cache['files'][name]['url'])


if __name__ == '__main__':
    unittest.main()
