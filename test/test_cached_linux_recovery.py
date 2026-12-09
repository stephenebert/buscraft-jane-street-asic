# SPDX-License-Identifier: Apache-2.0
"""Cached acquisition cannot impersonate fresh sources or omit qualification."""
import copy
import hashlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from experiments.release_integration.source_cache import acquire, policy, KERNEL_SHA, MODE
from experiments.release_integration.run import validate_shape, PHASES, REPORT_NAMES


class CachedSourceTests(unittest.TestCase):
    def test_exact_cache_copy_is_reported_without_network(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); cache = root / 'cache'; cache.mkdir()
            data = b'pinned source'; digest = hashlib.sha256(data).hexdigest()
            (cache / digest).write_bytes(data)
            with patch('urllib.request.urlopen', side_effect=AssertionError('network used')):
                result = acquire('https://example.invalid/source', root / 'copy', digest, cache)
            self.assertEqual((root / 'copy').read_bytes(), data)
            self.assertEqual(result['acquisition'], 'verified-cache')
            self.assertEqual(result['sha256'], digest)
            with self.assertRaises(FileExistsError):
                acquire('https://example.invalid/source', root / 'copy', digest, cache)

    def test_corrupted_cache_rejected_without_download_fallback(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); digest = hashlib.sha256(b'expected').hexdigest()
            (root / digest).write_bytes(b'wrong source')
            with patch('urllib.request.urlopen', side_effect=AssertionError('network used')):
                with self.assertRaisesRegex(ValueError, 'hash mismatch'):
                    acquire('https://example.invalid/source', root / 'copy', digest, root)
            self.assertEqual((root / 'copy').read_bytes(), b'wrong source')

    def test_cache_miss_records_download_and_still_checks_hash(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); data = b'fresh bytes'; digest = hashlib.sha256(data).hexdigest()
            with patch('urllib.request.urlopen', return_value=io.BytesIO(data)):
                result = acquire('https://example.invalid/source', root / 'copy', digest, root)
            self.assertEqual(result['acquisition'], 'download')
            with patch('urllib.request.urlopen', return_value=io.BytesIO(b'wrong')):
                with self.assertRaisesRegex(ValueError, 'hash mismatch'):
                    acquire('https://example.invalid/source', root / 'bad', digest, root)

    def test_fresh_and_cached_policies_are_distinct(self):
        acquisition = dict(mode=MODE, kernel_archive_sha256=KERNEL_SHA)
        for prefix in ('linux-release-inputs', 'linux-release-reproduction'):
            policy(prefix + '-v1', True)
            policy(prefix + '-v2', False, acquisition)
            for schema, fresh, origin in ((prefix + '-v1', False, acquisition),
                    (prefix + '-v1', True, acquisition), (prefix + '-v2', True, acquisition), (prefix + '-v2', False, None),
                    (prefix + '-v2', False, dict(mode=MODE, kernel_archive_sha256='0' * 64))):
                with self.subTest(schema=schema, fresh=fresh), self.assertRaises(RuntimeError):
                    policy(schema, fresh, origin)

    def cached_report(self):
        children = {name: {'status': 'passed'} for name in REPORT_NAMES}
        children['linux_matrix']['cases'] = [dict(variant=v, condition=c) for v in ('old', 'race_fix', 'complete_fix') for c in ('none', 'before', 'late')]
        children['physical_profile']['cases'] = [dict(variant=v, iodir=0x7f7f, olat=0, iocon=8) for v in ('old', 'race_fix', 'complete_fix')]
        children['host_kernel']['checks'] = {str(i): True for i in range(20)}
        children['host_bridge'].update(physical_execution=False, device_tree={'host': 'Raspberry Pi 4 Model B'})
        children['manual_loader'].update(loaded_images=[64, 3, 3, 1], actual_acknowledged_commands=161)
        children['continuous_board'].update(loaded_images=4, public_pin_event_count=2, delayed_host_clock_edges=1200000, continuous_intervals_checked=1001)
        children['board_envelope'].update(cases_executed=252, cases=[{}] * 252, positive_cases_accepted=210, expected_rejection_cases=42, rtl_routed_traces_identical=True)
        children['binary_provenance'].update(cases=[{}] * 12, physical_execution=False)
        for name, count in [('linux_controls', 6), ('physical_controls', 5), ('manual_controls', 4), ('continuous_controls', 5), ('board_controls', 8)]:
            children[name]['controls'] = [dict(rejected=True) for _ in range(count)]
        report = dict(schema='linux-release-reproduction-v2', status='passed', fresh_source_downloads=False,
            source_acquisition=dict(mode=MODE, kernel_archive_sha256=KERNEL_SHA), sources_unchanged=True,
            fresh_kernel_volume=True, phases=[dict(name=name, returncode=0) for name in PHASES],
            reports={name: {'summary': child} for name, child in children.items()})
        return report

    def test_all_engineering_phases_remain_required_in_cached_mode(self):
        report = self.cached_report()
        self.assertEqual(len(PHASES), 25)
        validate_shape(report)
        for index, phase in enumerate(PHASES):
            broken = copy.deepcopy(report); broken['phases'].pop(index)
            with self.subTest(missing=phase), self.assertRaisesRegex(RuntimeError, 'execution phase'):
                validate_shape(broken)
        for key in ('fresh_kernel_volume', 'sources_unchanged'):
            broken = copy.deepcopy(report); broken[key] = False
            with self.subTest(claim=key), self.assertRaises(RuntimeError):
                validate_shape(broken)
        broken = copy.deepcopy(report); broken['reports']['binary_provenance']['summary']['cases'].pop()
        with self.assertRaisesRegex(RuntimeError, 'binary provenance'):
            validate_shape(broken)

    def test_downstream_recovery_binding_and_mutations(self):
        from tools.check_race_window_dependencies import validate_completion_report
        report = self.cached_report()
        image = 'sha256:' + '1' * 64
        report.update(source_commit='a' * 40, source_tree='b' * 40, runtime_image=image)
        completion = dict(schema='linux-dependency-recovery-completion-v1', status='passed',
            fresh_source_downloads=False, source_acquisition=report['source_acquisition'],
            source_commit=report['source_commit'], source_tree=report['source_tree'], linux_image=image,
            scope='Linux dependency qualification only; previous reviewer run retained separately')
        validate_completion_report(completion, report, image)
        for key, value in [('fresh_source_downloads', True), ('source_acquisition', {}),
                           ('scope', 'complete fresh reviewer run'), ('source_commit', 'c' * 40),
                           ('source_tree', 'd' * 40), ('status', 'failed')]:
            changed = copy.deepcopy(completion); changed[key] = value
            with self.subTest(field=key), self.assertRaises((RuntimeError, ValueError)):
                validate_completion_report(changed, report, image)
        changed = copy.deepcopy(report); changed['phases'].pop()
        with self.assertRaisesRegex(RuntimeError, 'execution phase'):
            validate_completion_report(completion, changed, image)
        changed = copy.deepcopy(completion); changed['schema'] = 'consolidated-reviewer-completion-v1'
        with self.assertRaisesRegex(ValueError, 'source acquisition'):
            validate_completion_report(changed, report, image)

    def test_downstream_original_receipt_rejects_cached_claims(self):
        from tools.check_race_window_dependencies import validate_completion_report
        report = self.cached_report()
        image = 'sha256:' + '1' * 64
        report.update(schema='linux-release-reproduction-v1', fresh_source_downloads=True,
                      source_commit='a' * 40, source_tree='b' * 40, runtime_image=image)
        del report['source_acquisition']
        completion = dict(schema='consolidated-reviewer-completion-v1', status='passed',
            source_commit=report['source_commit'], source_tree=report['source_tree'], linux_image=image)
        validate_completion_report(completion, report, image)
        for target in ('report', 'completion'):
            for key, value in [('fresh_source_downloads', False),
                               ('source_acquisition', dict(mode=MODE, kernel_archive_sha256=KERNEL_SHA))]:
                changed_report, changed_completion = copy.deepcopy(report), copy.deepcopy(completion)
                (changed_report if target == 'report' else changed_completion)[key] = value
                with self.subTest(target=target, field=key), self.assertRaises((RuntimeError, ValueError)):
                    validate_completion_report(changed_completion, changed_report, image)

    def test_frozen_checker_includes_imported_validators(self):
        from tools.check_race_window_dependencies import checker_source_manifest, freeze_checker_sources
        manifest = checker_source_manifest()
        self.assertEqual(set(manifest), {'tools/check_race_window_dependencies.py',
            'experiments/release_integration/run.py', 'experiments/release_integration/source_cache.py'})
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / 'checker'
            wrong = dict(manifest); wrong['experiments/release_integration/source_cache.py'] = '0' * 64
            with self.assertRaisesRegex(ValueError, 'sources changed'):
                freeze_checker_sources(destination, wrong)
            self.assertFalse(destination.exists())
            freeze_checker_sources(destination, manifest)
            for name, digest in manifest.items():
                self.assertEqual(hashlib.sha256((destination / name).read_bytes()).hexdigest(), digest)
            code = "from tools.check_race_window_dependencies import validate_completion_report; from experiments.release_integration.run import PHASES; assert len(PHASES)==25"
            result = subprocess.run([sys.executable, '-B', '-c', code], cwd=destination,
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            with self.assertRaises(FileExistsError):
                freeze_checker_sources(destination, manifest)
