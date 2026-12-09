# SPDX-License-Identifier: Apache-2.0
"""Focused preflight/retention controls; no Docker, kernel build or DUT run."""
import contextlib
import copy
import io
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from experiments.stalled_host_linux.reproduce import (
    DEPENDENCY_COMMIT, checkout_identity, dependency_inputs, local_endpoint,
    output_path, report_text, reproduce, same_dependency, sha,
)


def write_json(path, value):
    path.write_text(json.dumps(value) + '\n')


class ReviewerEntryControls(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='stalled-entry-controls-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()

    def repository(self):
        def git(*args):
            return subprocess.check_output(['git', '-c', 'user.name=Test Fixture',
                '-c', 'user.email=fixture@example.invalid', '-c', 'core.hooksPath=/dev/null',
                *args], cwd=self.root, stderr=subprocess.DEVNULL)
        git('init', '-q')
        (self.root / '.gitignore').write_text('/build/\n')
        (self.root / 'source.txt').write_text('committed source\n')
        git('add', '.gitignore', 'source.txt')
        git('commit', '-qm', 'Temporary test fixture')
        return git

    def dependency(self):
        path = self.root / 'dependency'
        path.mkdir()
        (path / 'linux-build/linux-integration-01').mkdir(parents=True)
        image = 'sha256:' + 'a' * 64
        completion = dict(schema='consolidated-reviewer-completion-v1', status='passed',
            source_commit=DEPENDENCY_COMMIT, source_tree='b' * 40,
            linux_image=image, base_image='sha256:' + 'c' * 64)
        write_json(path / 'completion.json', completion)
        write_json(path / 'runtime-binding.json', dict(linux_image=image,
            base_image=completion['base_image'], base_fresh_runtime=True, linux_build_cache_disabled=True))
        write_json(path / 'declaration.json', dict(schema='consolidated-reviewer-declaration-v1',
            source_commit=DEPENDENCY_COMMIT, source_tree=completion['source_tree'],
            fresh_runtime=True, no_preexisting_build_inputs=True))
        write_json(path / 'lifecycle.json', dict(kernel_volume='qualified-kernel',
            kernel_volume_retained=True, failure=None))
        write_json(path / 'kernel-volume.json', [dict(Name='qualified-kernel')])
        return path

    def test_discovery_binds_runtime_volume_and_historical_source(self):
        path = self.dependency()
        inputs = dependency_inputs(path)
        self.assertEqual(inputs['runtime_image'], 'sha256:' + 'a' * 64)
        self.assertEqual(inputs['kernel_volume'], 'qualified-kernel')
        self.assertEqual(inputs['artifacts'], path / 'linux-build/linux-integration-01')
        original = json.loads((path / 'completion.json').read_text())
        for key, value in (('status', 'failed'), ('linux_image', 'sha256:' + 'd' * 64),
                           ('source_commit', 'e' * 40)):
            with self.subTest(key=key):
                changed = dict(original, **{key: value})
                write_json(path / 'completion.json', changed)
                with self.assertRaises(ValueError):
                    dependency_inputs(path)
        write_json(path / 'completion.json', original)
        write_json(path / 'kernel-volume.json', [dict(Name='unrelated-kernel')])
        with self.assertRaisesRegex(ValueError, 'volume creation record'):
            dependency_inputs(path)

    def test_discovery_rejects_incomplete_fresh_build_and_relative_directory(self):
        path = self.dependency()
        write_json(path / 'lifecycle.json', dict(kernel_volume='qualified-kernel',
            kernel_volume_retained=True, failure='interrupted'))
        with self.assertRaisesRegex(ValueError, 'retained kernel volume'):
            dependency_inputs(path)
        with self.assertRaisesRegex(ValueError, 'absolute directory'):
            dependency_inputs(Path('dependency'))

    def recovery(self):
        # Synthetic acquisition/shape controls only, not DUT observations.
        fixture = Path(__file__).resolve().parents[2] / 'test/test_cached_linux_recovery.py'
        spec = importlib.util.spec_from_file_location('cached_linux_fixture', fixture)
        cached = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cached)
        path = self.root / 'recovery'
        path.mkdir()
        (path / 'linux-build/linux-integration-01').mkdir(parents=True)
        (path / 'linux-build/linux-release-01').mkdir()
        image = 'sha256:' + 'a' * 64
        volume = 'recovery-kernel'
        report = cached.CachedSourceTests().cached_report()
        report.update(source_commit='b' * 40, source_tree='c' * 40, runtime_image=image)
        report_path = path / 'linux-build/linux-release-01/report.json'
        write_json(report_path, report)
        write_json(path / 'prior-runtime-binding.json', dict(linux_image=image,
                   base_fresh_runtime=True, linux_build_cache_disabled=True))
        write_json(path / 'prior-commands.json', [dict(name=name, returncode=0)
                   for name in ('reviewer', 'linux-runtime-build')])
        write_json(path / 'prior-failure.json', dict(error='HTTP 429'))
        prior = {key: sha(path / ('prior-' + name)) for name, key in
                 [('runtime-binding.json', 'runtime_binding_sha256'),
                  ('commands.json', 'commands_sha256'), ('failure.json', 'failed_attempt_sha256')]}
        completion = dict(schema='linux-dependency-recovery-completion-v1', status='passed',
            source_commit=report['source_commit'], source_tree=report['source_tree'],
            linux_image=image, linux_report_sha256=sha(report_path),
            fresh_source_downloads=False, source_acquisition=report['source_acquisition'],
            runtime_reused=True, kernel_volume=volume, prior_attempt=prior,
            scope='Linux dependency qualification only; previous reviewer run retained separately')
        write_json(path / 'completion.json', completion)
        write_json(path / 'declaration.json', dict(schema='linux-dependency-recovery-declaration-v1',
            source_commit=report['source_commit'], source_tree=report['source_tree'],
            linux_image=image, kernel_volume=volume, runtime_reused=True,
            fresh_runtime_in_this_recovery=False, fresh_source_downloads=False,
            fresh_kernel_volume=True, prior_attempt=prior, scope=completion['scope']))
        write_json(path / 'runtime-image.json', dict(Id=image, Os='linux', Architecture='arm64'))
        write_json(path / 'kernel-volume.json', [dict(Name=volume)])
        write_json(path / 'cleanup.json', dict(kernel_volume_retained=volume,
            containers=[dict(container=volume + '-' + phase, returncode=0) for phase in ('prepare', 'linux')]))
        return path

    def test_cached_recovery_requires_explicit_opt_in_and_separate_receipts(self):
        path = self.recovery()
        with self.assertRaisesRegex(ValueError, 'allow-verified-source-cache'):
            dependency_inputs(path)
        inputs = dependency_inputs(path, allow_verified_source_cache=True)
        self.assertEqual(inputs['completion_schema'], 'linux-dependency-recovery-completion-v1')
        self.assertIn('cached-source', inputs['dependency_mode'])
        self.assertIn('prior-failure.json', inputs['receipt_files'])
        self.assertIn('linux-build/linux-release-01/report.json', inputs['receipt_files'])
        self.assertNotIn('runtime-binding.json', inputs['receipt_files'])
        self.assertNotIn('lifecycle.json', inputs['receipt_files'])

    def test_cached_recovery_discovery_works_under_isolated_python(self):
        from experiments.stalled_host_linux import reproduce as entry
        path = self.recovery()
        program = ('import importlib.util, sys; from pathlib import Path; '
                   'spec=importlib.util.spec_from_file_location("entry", sys.argv[1]); '
                   'entry=importlib.util.module_from_spec(spec); spec.loader.exec_module(entry); '
                   'entry.dependency_inputs(Path(sys.argv[2]), True)')
        subprocess.run([sys.executable, '-I', '-B', '-c', program, entry.__file__, str(path)],
                       check=True, capture_output=True)

    def test_cached_recovery_rejects_changed_scope_source_runtime_and_volume(self):
        path = self.recovery()
        mutations = [('completion.json', 'status', 'failed'),
            ('completion.json', 'source_commit', 'd' * 40),
            ('completion.json', 'fresh_source_downloads', True),
            ('completion.json', 'source_acquisition', {}),
            ('completion.json', 'scope', 'complete fresh reviewer'),
            ('declaration.json', 'fresh_runtime_in_this_recovery', True),
            ('declaration.json', 'fresh_kernel_volume', False),
            ('declaration.json', 'kernel_volume', 'unrelated-volume'),
            ('runtime-image.json', 'Id', 'sha256:' + 'd' * 64),
            ('runtime-image.json', 'Architecture', 'amd64'),
            ('cleanup.json', 'kernel_volume_retained', 'unrelated-volume'),
            ('cleanup.json', 'containers', [])]
        for filename, key, value in mutations:
            original = (path / filename).read_bytes()
            changed = json.loads(original); changed[key] = value
            write_json(path / filename, changed)
            with self.subTest(file=filename, key=key), self.assertRaises((ValueError, RuntimeError)):
                dependency_inputs(path, allow_verified_source_cache=True)
            (path / filename).write_bytes(original)
        write_json(path / 'failure.json', dict(error='incomplete'))
        with self.assertRaisesRegex(ValueError, 'failed completion'):
            dependency_inputs(path, allow_verified_source_cache=True)

    def test_cached_recovery_rejects_changed_prior_receipt_and_missing_phase(self):
        path = self.recovery()
        original = (path / 'prior-failure.json').read_bytes()
        write_json(path / 'prior-failure.json', dict(error='changed failure'))
        with self.assertRaisesRegex(ValueError, 'Prior attempt receipt changed'):
            dependency_inputs(path, allow_verified_source_cache=True)
        (path / 'prior-failure.json').write_bytes(original)
        report_path = path / 'linux-build/linux-release-01/report.json'
        report = json.loads(report_path.read_text()); report['phases'].pop()
        write_json(report_path, report)
        completion = json.loads((path / 'completion.json').read_text())
        completion['linux_report_sha256'] = sha(report_path)
        write_json(path / 'completion.json', completion)
        with self.assertRaisesRegex(RuntimeError, 'execution phase'):
            dependency_inputs(path, allow_verified_source_cache=True)

    def test_cached_recovery_summary_does_not_claim_fresh_downloads(self):
        write_json(self.root / 'audit.json', dict(cases=[]))
        text = report_text(dict(status='passed', source_commit='a' * 40,
            dependency_mode='existing separately qualified cached-source Linux rebuild'), self.root)
        self.assertIn('verified cached source bytes', text)
        self.assertNotIn('completed historical clean build', text)

    def test_local_endpoint_cannot_be_overridden_by_remote_docker_host(self):
        endpoint = 'unix:///var/run/docker.sock'
        self.assertEqual(local_endpoint('default', endpoint), ['docker', '--host', endpoint])
        for bad in ('ssh://host', 'tcp://127.0.0.1:2375', 'unix://relative'):
            with self.subTest(endpoint=bad), self.assertRaises(ValueError):
                local_endpoint('default', bad)
        with self.assertRaisesRegex(ValueError, 'DOCKER_HOST differs'):
            local_endpoint('default', endpoint, 'tcp://remote:2375')

    def test_new_output_rejects_existing_broken_link_and_escape(self):
        build = self.root / 'build'
        build.mkdir()
        (build / 'used').mkdir()
        (build / 'broken').symlink_to(self.root / 'absent')
        (build / 'escape').symlink_to(self.root.parent)
        for value in ('build/used', 'build/broken', 'build/escape/new', 'build/../outside',
                      '/tmp/absolute', 'outside/new', 'build/bad,name'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                output_path(self.root, value)
        self.assertEqual(output_path(self.root, 'build/new'), build / 'new')

    def test_clean_checkout_checks_actual_bytes_even_if_index_hides_change(self):
        git = self.repository()
        before = checkout_identity(self.root)
        self.assertTrue(before['clean'])
        self.assertEqual(len(before['tracked_files']), 2)
        git('update-index', '--assume-unchanged', 'source.txt')
        (self.root / 'source.txt').write_text('hidden modified source\n')
        self.assertEqual(git('status', '--porcelain').strip(), b'')
        with self.assertRaisesRegex(ValueError, 'differs from committed bytes'):
            checkout_identity(self.root)

    def test_dirty_preflight_keeps_failure_receipt_and_does_not_reuse_output(self):
        self.repository()
        (self.root / 'source.txt').write_text('uncommitted modification\n')
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(reproduce(self.root / 'missing-dependency', 'build/failed', self.root), 1)
        out = self.root / 'build/failed'
        receipt = json.loads((out / 'receipt.json').read_text())
        self.assertEqual(receipt['status'], 'failed')
        self.assertIn('Commit source changes', receipt['failure'])
        self.assertIn('Keep this output directory', (out / 'report.md').read_text())
        original = (out / 'receipt.json').read_bytes()
        with self.assertRaisesRegex(ValueError, 'existing output'):
            reproduce(self.root / 'missing-dependency', 'build/failed', self.root)
        self.assertEqual((out / 'receipt.json').read_bytes(), original)

    def test_dependency_recheck_ignores_only_timestamp(self):
        before = dict(status='passed', checked_at_utc='before', kernel_build_volume_checked=True,
                      accepted_binary_identities=dict(kernel_sha256='a' * 64))
        after = dict(before, checked_at_utc='after')
        self.assertTrue(same_dependency(before, after))
        changed = copy.deepcopy(after)
        changed['accepted_binary_identities']['kernel_sha256'] = 'b' * 64
        self.assertFalse(same_dependency(before, changed))
        self.assertFalse(same_dependency(before, dict(after, kernel_build_volume_checked=False)))

    def test_human_summary_uses_real_observer_shape(self):
        cases = []
        for name, error in (('healthy', 0), ('lost-third', 5)):
            cases.append(dict(id=name, audit=dict(guest_results=[dict(errno=error), dict(errno=0)],
                release_latency_ps=16_000_050_000, uart=dict(complete_frames_lower_bound=779))))
        write_json(self.root / 'audit.json', dict(cases=cases))
        text = report_text(dict(status='passed', source_commit='a' * 40), self.root)
        self.assertIn('initial errno 5, retry errno 0', text)
        self.assertIn('16.000050 ms', text)
        self.assertIn('779 complete frames', text)
        self.assertIn('22 corrupted-evidence controls', text)


if __name__ == '__main__':
    unittest.main()
