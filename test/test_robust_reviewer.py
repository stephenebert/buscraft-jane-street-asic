"""Recoverable-trigger reviewer acceptance tests with synthetic unit fixtures.

No simulations or historical build outputs are consumed. Independent wire
observers and their evidence loader are mocked only to isolate the outer
acceptance/binding gate. These tests are not hardware or waveform evidence.
"""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value))


class RobustReviewerAcceptanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location('robust_reviewer_runner_under_test', ROOT/'demo/reviewer/run.py')
        cls.runner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.runner)
        from experiments.robust_trigger import reviewer, reviewer_audit, viewer
        cls.reviewer, cls.observer, cls.viewer = reviewer, reviewer_audit, viewer

    def fixture(self, mutate=None):
        with tempfile.TemporaryDirectory(prefix='robust-reviewer-unit-') as folder:
            directory = Path(folder)
            qualified = directory/'qualification'
            qualified.mkdir()
            sources = {}
            for child, names in ((directory, self.reviewer.NATIVE), (qualified, self.reviewer.COMMON)):
                manifest = {}
                for name in names:
                    path = child/'source'/name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    raw = ((ROOT/name).read_bytes() if name == 'experiments/robust_trigger/viewer.py' else
                           ('Synthetic unit fixture for ' + name + '\n').encode())
                    path.write_bytes(raw)
                    manifest[name] = sources[name] = digest(raw)
                write_json(child/'source-manifest.json', manifest)
            viewer_source = 'experiments/robust_trigger/viewer.py'
            sources[viewer_source] = digest((ROOT/viewer_source).read_bytes())
            native = dict(schema='robust-trigger-reviewer-native-audit-v1', status='passed',
                          implementation='ours', passed_cases=84, failed_cases=0,
                          decoded_register_reads=336, actual_native_edge_phase_residues_ps={'0':[2], '25000':[25002]},
                          artifact_sha256={}, results=[dict(unit_fixture=True)])
            qualification = dict(status='passed', passed_cases=112, failed_cases=0,
                                 artifact_sha256={})
            write_json(directory/'audit.json', native)
            write_json(qualified/'audit.json', qualification)
            write_json(directory/'qualification-firmware.json', {'mcp':{'engines':[{'words':[0]*61}]}})
            write_json(directory/'observations.json', {'unit_fixture':True})
            payload = {'unit_fixture':True, 'schema':'robust-trigger-recorded-viewer-v1', 'cases':[]}
            embedded = json.dumps(payload, separators=(',', ':'), ensure_ascii=True).replace('<', '\\u003c')
            page = '<!doctype html><title>Synthetic unit fixture</title><script type="application/json" id="evidence-data">'+embedded+'</script>'
            (directory/'index.html').write_text(page)
            receipt = dict(schema='robust-trigger-viewer-receipt-v1', cases=84, plotted_pin_rows=38940,
                           html_sha256=digest(page.encode()), embedded_evidence_sha256=digest(embedded.encode()),
                           observations_sha256=self.runner.sha(directory/'observations.json'),
                           audit_sha256=self.runner.sha(directory/'audit.json'),
                           generator_sha256=sources[viewer_source])
            write_json(directory/'viewer.json', receipt)
            state = dict(native=native, qualification=qualification, payload=payload, receipt=receipt, sources=sources)
            if mutate:
                mutate(directory, state)
            with patch.object(self.observer, 'audit_native', return_value=state['native']) as native_mock, \
                 patch.object(self.observer, 'audit_qualification', return_value=state['qualification']) as qualification_mock, \
                 patch.object(self.viewer, 'load_evidence', return_value=state['payload']) as loader_mock:
                result = self.runner.audit_robust(directory, sources)
                native_mock.assert_called_once_with(directory)
                qualification_mock.assert_called_once_with(qualified)
                loader_mock.assert_called_once_with(directory)
                return result

    def test_complete_bound_unit_fixture_is_accepted(self):
        result = self.fixture()
        self.assertEqual((result['qualification_cases'], result['cases'], result['decoded_register_reads'], result['firmware_words']), (112,84,336,61))
        self.assertEqual(result['outcomes'], [dict(unit_fixture=True)])

    def test_committed_source_drift_and_missing_manifest_entry_are_rejected(self):
        for defect in ('changed_snapshot','wrong_committed_hash','missing_name'):
            with self.subTest(defect=defect):
                def mutate(directory, state):
                    name = 'src/project.v'
                    if defect == 'changed_snapshot':
                        (directory/'source'/name).write_text('changed synthetic source\n')
                    elif defect == 'wrong_committed_hash':
                        state['sources'][name] = '0'*64
                    else:
                        path = directory/'qualification/source-manifest.json'
                        data = json.loads(path.read_text()); data.pop(name); write_json(path,data)
                with self.assertRaisesRegex(ValueError, 'source (manifest|differs)'):
                    self.fixture(mutate)

    def test_saved_native_or_qualification_audit_must_match_fresh_observer(self):
        for relative in ('audit.json','qualification/audit.json'):
            with self.subTest(relative=relative):
                def mutate(directory, state):
                    path = directory/relative; value=json.loads(path.read_text()); value['unit_tampering']=True; write_json(path,value)
                with self.assertRaisesRegex(ValueError, 'audit differs from saved wires'):
                    self.fixture(mutate)

    def test_incomplete_or_failed_matrix_cannot_be_masked_by_matching_saved_audit(self):
        for key, field, value in (('native','passed_cases',83),('qualification','passed_cases',111),
                                  ('native','failed_cases',1),('qualification','status','failed')):
            with self.subTest(key=key,field=field):
                def mutate(directory,state):
                    state[key][field]=value
                    write_json(directory/('audit.json' if key=='native' else 'qualification/audit.json'),state[key])
                with self.assertRaisesRegex(ValueError,'full matrices did not pass'):
                    self.fixture(mutate)

    def test_actual_clock_phase_and_register_read_coverage_are_required(self):
        for field,value in (('decoded_register_reads',335),('actual_native_edge_phase_residues_ps',{'0':[2],'25000':[2]})):
            with self.subTest(field=field):
                def mutate(directory,state):
                    state['native'][field]=value;write_json(directory/'audit.json',state['native'])
                with self.assertRaisesRegex(ValueError,'reads or observed phases'):
                    self.fixture(mutate)

    def test_changed_loaded_program_shape_is_rejected(self):
        for engines in ([{'words':[0]*60}],[{'words':[0]*61},{'words':[]}]):
            with self.subTest(engine_count=len(engines)):
                def mutate(directory,state):
                    write_json(directory/'qualification-firmware.json',{'mcp':{'engines':engines}})
                with self.assertRaisesRegex(ValueError,'loaded image changed'):
                    self.fixture(mutate)

    def test_viewer_identity_counts_and_all_digests_are_bound(self):
        defects = dict(schema='unknown-viewer', cases=83, plotted_pin_rows=38939,
                       html_sha256='0'*64, embedded_evidence_sha256='0'*64,
                       observations_sha256='0'*64,audit_sha256='0'*64,generator_sha256='0'*64)
        for field,value in defects.items():
            with self.subTest(field=field):
                def mutate(directory,state):
                    state['receipt'][field]=value;write_json(directory/'viewer.json',state['receipt'])
                with self.assertRaisesRegex(ValueError, 'viewer (coverage|binding|generator)|embedded evidence'):
                    self.fixture(mutate)

    def test_changed_html_is_rejected(self):
        def mutate(directory,state):
            with (directory/'index.html').open('a') as stream:stream.write('changed after binding')
        with self.assertRaisesRegex(ValueError, 'viewer binding changed: html_sha256'):self.fixture(mutate)

    def test_forged_embedded_payload_is_rejected_even_with_refreshed_html_and_data_hashes(self):
        def mutate(directory,state):
            forged = json.dumps({'unit_fixture':True,'invented_outcome':True},separators=(',',':'))
            page = '<script type="application/json" id="evidence-data">'+forged+'</script>'
            (directory/'index.html').write_text(page)
            state['receipt']['html_sha256']=digest(page.encode())
            state['receipt']['embedded_evidence_sha256']=digest(forged.encode())
            write_json(directory/'viewer.json',state['receipt'])
        with self.assertRaisesRegex(ValueError, 'embedded evidence changed|page embeds different evidence'):self.fixture(mutate)

    def test_missing_viewer_and_escaping_snapshot_are_rejected(self):
        for defect in ('missing_viewer','escaping_snapshot'):
            with self.subTest(defect=defect):
                def mutate(directory,state):
                    if defect=='missing_viewer':(directory/'index.html').unlink()
                    else:
                        original=directory/'source/src/project.v'
                        outside=directory.parent/(directory.name+'-outside')
                        outside.write_bytes(original.read_bytes())
                        self.addCleanup(lambda: outside.unlink(missing_ok=True))
                        original.unlink();original.symlink_to(outside)
                with self.assertRaisesRegex(ValueError, 'Missing evidence|Evidence path escapes'):self.fixture(mutate)

    def test_historical_robust_demo_remains_linked_beneath_current_application(self):
        # Only the fields consumed by render; this is explicitly synthetic.
        old = dict(read_ret=0, read_byte=0xCA, read_attempts=1)
        report = dict(revision='a'*40,demos=dict(
            robust_trigger=dict(qualification_cases=112,cases=84,decoded_register_reads=336),
            mcp23017_autonomous=dict(cases=36,decoded_register_reads=136,corruption_controls=6),
            mcp23017=dict(cases=17,firmware_words=63,audit=dict(mutations=16,clear_delays_cycles=[9]),
                          outcomes={'old_read_clears_irq_fixed_0':{'delivered':0},'fixed_read_clears_irq_fixed_0':{'delivered':1}}),
            eeprom=dict(outcomes={f'fixed_{driver}_{model}':copy.deepcopy(old) for driver in ('old','fixed') for model in ('instant','busy')})))
        with tempfile.TemporaryDirectory(prefix='robust-reviewer-render-') as folder:
            directory=Path(folder);self.runner.render(report,directory);page=(directory/'index.html').read_text()
        links=('robust-trigger/index.html','mcp23017-autonomous/index.html','mcp23017/index.html','eeprom/index.html','spi/index.html','uart/index.html')
        for link in links:self.assertIn('href="'+link+'"',page)
        self.assertLess(page.index('mcp23017/index.html'),page.index('robust-trigger/index.html'))
        for text in ('Historical 61-word trigger', 'superseded by the transaction-lifetime repair',
                     'Recorded digital evidence', 'Ordinary effect-aware callbacks reproduce the same outcomes',
                     'No host commands after arming', 'Original controls: repeat a missed input on an initially idle bus'):
            self.assertIn(text,page)



if __name__=='__main__':
    unittest.main()
