"""Aggregate control-flow tests with synthetic evidence; no UART simulations.

Only child execution and Git metadata are mocked. The real parser, comparison,
acceptance gates, source hashing and HTML renderer operate on temporary files.
"""
import contextlib
import copy
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


RUNNER = Path(__file__).resolve().parents[1] / 'demo/uart-ft232r/run.py'
REPAIR, BASELINE, MUTANT = 'aligned7_repair', 'integer7', 'mutated_stop_check'


class UartFt232rRunnerControlFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location('uart_ft232r_runner_under_test', RUNNER)
        cls.runner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.runner)

    def exercise(self, mutation=None, fail_child=None, change_source=False):
        """An eight-case fixture exercises all groups without simulation artifacts."""
        contract = dict(phase_sixteenths=[0], launch_offsets_clocks=[32], rates={'nominal': {}},
                        primary_images=[BASELINE, REPAIR], valid_bytes=[165],
                        bad_stop_images=[BASELINE, REPAIR, MUTANT], control_bytes=[165],
                        short_start_images=[BASELINE, REPAIR], expected_rtl_cases=8,
                        mutation_positive=dict(image=MUTANT, rate='nominal', phase_sixteenths=0),
                        stimulus_mutation=dict(image=REPAIR, kind='valid', command=165,
                                               rate='nominal', phase_sixteenths=0,
                                               launch_offset_clocks=32))
        rows = []
        for image, kind, command, rate, phase, offset in sorted(self.runner.identities(contract)):
            accepted = kind == 'valid' or image == MUTANT
            row = dict(image=image, kind=kind, command=command, rate=rate, phase=phase, offset=offset,
                       result=dict(readback=command if accepted else 0, paused=accepted,
                                   running=accepted, fault=not accepted, done=False,
                                   released=True, ownership=True),
                       events=[[1600000, 14], [1933333, 15]],
                       transitions=[[1600000, 14], [1933333, 15]],
                       violations=['framing'] if image == MUTANT and kind == 'bad_stop' else [],
                       waveform_ok=True, error=0)
            # Ordinary baseline failures are evidence, not aggregate failures.
            if image == BASELINE and kind == 'valid':
                row['result']['readback'] ^= 128
                row['violations'] = ['data']
            rows.append(row)
        shifted = copy.deepcopy(next(r for r in rows if r['image'] == REPAIR and r['kind'] == 'valid'))
        shifted.update(waveform_ok=False, violations=['waveform'])
        evidence = {'model': copy.deepcopy(rows), 'rtl': copy.deepcopy(rows), 'shifted': [shifted]}
        reports = {'model': dict(status='complete', all_event_rounding_audits_pass=True),
                   'rtl': dict(status='complete', rounding_audit={'passed': True}),
                   'shifted': dict(status='waveform_error'),
                   'margins': dict(status='complete', images={
                       REPAIR: {'classification': 'analytical_constant_baud_window_fit'},
                       MUTANT: {'classification': 'missing_stop_validation'}})}
        if mutation:
            mutation(evidence, reports)
        with tempfile.TemporaryDirectory(prefix='uart-aggregate-control-flow-') as temporary:
            root = Path(temporary).resolve()
            output = root / 'run'
            sources = ['demo/uart-ft232r/run.py', 'experiments/uart_ft232r_probe.py',
                       'experiments/uart_ft232r_validate.py', 'experiments/rtl/uart_ft232r_tb.v',
                       'experiments/uart_ft232r_margins.py', 'docs/uart-ft232r-plan.md',
                       'src/project.v', 'src/programmable_output.v', 'tools/program_timing.py',
                       'tools/spi_timing_contract.py', 'tools/protocol_program.py']
            for source in sources:
                path = root / source
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('Synthetic control-flow source fixture\n')
            for name, data in (('contract', contract), ('programs', {}), ('source', {})):
                (root / f'experiments/uart_ft232r_{name}.json').write_text(json.dumps(data))

            real_check_output = self.runner.subprocess.check_output

            def fake_git(command, **kwargs):
                if command[0] != 'git':
                    return real_check_output(command, **kwargs)
                if command[1] == 'show':
                    return (root / command[2].split(':', 1)[1]).read_bytes()
                return 'synthetic-revision\n'

            def fake_run(script, directory, label, arguments=(), allowed=(0,)):
                child = directory / label
                child.mkdir()
                (child / 'report.json').write_text(json.dumps(reports[label]))
                if label in evidence:
                    (child / 'observations.jsonl').write_text(''.join(
                        json.dumps(row) + '\n' for row in evidence[label]))
                if label == fail_child:
                    raise RuntimeError(label + ' child failed (synthetic fixture)')
                if change_source and label == 'shifted':
                    (root / 'src/project.v').write_text('Changed during synthetic child execution\n')
                return {'exit_code': 2 if label == 'shifted' else 0}

            returned, failure = None, None
            with patch.object(self.runner, 'ROOT', root), \
                 patch.object(self.runner, 'run', side_effect=fake_run), \
                 patch.object(self.runner.subprocess, 'check_output', side_effect=fake_git), \
                 patch.object(sys, 'argv', [str(RUNNER), '--output', str(output)]), \
                 contextlib.redirect_stdout(io.StringIO()):
                try:
                    returned = self.runner.main()
                except Exception as error:
                    failure = error
            self.assertTrue((output / 'report.json').is_file(), repr(failure))
            report = json.loads((output / 'report.json').read_text())
            return returned, failure, report, (output / 'index.html').exists()

    def assert_refused(self, outcome, status='error', message=None):
        returned, failure, report, html_exists = outcome
        self.assertEqual(report['status'], status)
        self.assertFalse(html_exists, 'Refused evidence must not produce a successful HTML report')
        if status == 'rejected':
            self.assertEqual(returned, 2)
            self.assertIsNone(failure)
        else:
            self.assertIsNotNone(failure)
            self.assertIn(message, str(failure))
        return report

    @staticmethod
    def alter_both(evidence, image, kind, change):
        for label in ('model', 'rtl'):
            change(next(r for r in evidence[label] if r['image'] == image and r['kind'] == kind))

    def test_control_flow_only_positive_fixture_reaches_real_html(self):
        returned, failure, report, html_exists = self.exercise()
        self.assertEqual((returned, failure, report['status'], html_exists), (0, None, 'complete', True))
        self.assertTrue(report['repair_verified'] and report['controls_verified'])
        self.assertEqual(report['agreement']['cases'], 8)

    def test_control_flow_only_missing_and_duplicate_observations(self):
        for duplicate, message in ((False, 'Incomplete or misidentified'), (True, 'Duplicate observation')):
            with self.subTest(duplicate=duplicate):
                def mutate(evidence, reports):
                    if duplicate:
                        evidence['rtl'].append(copy.deepcopy(evidence['rtl'][0]))
                    else:
                        evidence['rtl'].pop()
                self.assert_refused(self.exercise(mutate), message=message)

    def test_control_flow_only_independent_observation_disagreements(self):
        for field, message in (('result', 'Public-observation'), ('events', 'Independent waveform'),
                               ('transitions', 'Independent waveform'), ('violations', 'Requirement-verdict')):
            with self.subTest(field=field):
                def mutate(evidence, reports):
                    row = evidence['rtl'][0]
                    if field == 'result':
                        row[field]['readback'] ^= 1
                    elif field == 'violations':
                        row[field].append('ownership')
                    else:
                        row[field][0][0] += 1
                self.assert_refused(self.exercise(mutate), message=message)

    def test_control_flow_only_required_repair_and_baseline_start_checks(self):
        for image, kind in ((REPAIR, 'valid'), (REPAIR, 'bad_stop'),
                            (REPAIR, 'short_start'), (BASELINE, 'short_start')):
            with self.subTest(image=image, kind=kind):
                def mutate(evidence, reports):
                    self.alter_both(evidence, image, kind,
                                    lambda row: row.update(violations=['data' if kind == 'valid' else 'framing']))
                report = self.assert_refused(self.exercise(mutate), status='rejected')
                self.assertFalse(report['repair_verified'] if image == REPAIR else report['baseline_short_start_verified'])

    def test_control_flow_only_mutant_requires_precise_failure_and_actual_acceptance(self):
        for defect in ('valid_failure', 'bad_stop_passes', 'extra_violation', 'not_accepted', 'wrong_readback'):
            with self.subTest(defect=defect):
                def mutate(evidence, reports):
                    def change(row):
                        if defect == 'valid_failure':
                            row['violations'] = ['data']
                        elif defect == 'bad_stop_passes':
                            row['violations'] = []
                        elif defect == 'extra_violation':
                            row['violations'].append('ownership')
                        elif defect == 'not_accepted':
                            row['result']['paused'] = False
                        else:
                            row['result']['readback'] ^= 1
                    self.alter_both(evidence, MUTANT, 'valid' if defect == 'valid_failure' else 'bad_stop', change)
                report = self.assert_refused(self.exercise(mutate), status='rejected')
                self.assertFalse(report['controls_verified'])

    def test_control_flow_only_shifted_control_needs_identified_waveform_rejection(self):
        for defect in ('status', 'identity', 'waveform_ok', 'violations'):
            with self.subTest(defect=defect):
                def mutate(evidence, reports):
                    if defect == 'status':
                        reports['shifted']['status'] = 'error'
                    elif defect == 'identity':
                        evidence['shifted'][0]['command'] ^= 1
                    else:
                        evidence['shifted'][0][defect] = True if defect == 'waveform_ok' else []
                self.assert_refused(self.exercise(mutate), message='Input mutation lacks an identified waveform rejection')

    def test_control_flow_only_child_errors_and_changed_sources_never_render(self):
        self.assert_refused(self.exercise(fail_child='rtl'), message='rtl child failed')
        report = self.assert_refused(self.exercise(change_source=True), message='Source changed during the experiment')
        self.assertNotEqual(report['source_hashes'], report['source_hashes_after_run'])
        for defect in ('status', 'rounding'):
            with self.subTest(defect=defect):
                def mutate(evidence, reports):
                    if defect == 'status':
                        reports['rtl']['status'] = 'error'
                    else:
                        reports['rtl']['rounding_audit']['passed'] = False
                self.assert_refused(self.exercise(mutate), message='complete report' if defect == 'status' else 'capture-order audit')


if __name__ == '__main__':
    unittest.main()
