"""Bounded controls for release packaging, source binding and local execution.

These use disposable synthetic receipts. They test rejection paths and export
classification, not simulation outcomes or successful fabrication.
"""
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from demo.reviewer import linux_bringup_page as viewer
from demo.submission import run as runner
from tools import package_consolidated_release as package


COMMIT = 'a' * 40


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value) + '\n')


class ExportControls(unittest.TestCase):
    def test_source_notices_and_observations_are_retained(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for name in ('sdk/LICENSE', 'sdk/pins.py', 'native/source.c',
                         'raw/observations.json', 'raw/console.log', 'raw/trace.vcd'):
                with self.subTest(name=name):
                    path = base / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text('ordinary source, license or observation\n')
                    self.assertIsNone(package.export_reason(name, path))

    def test_compiled_products_are_omitted_even_without_an_extension(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            entries = {'module.ko': b'compiled', 'sim.vvp': b'#!vvp\n',
                       'race-fix-disassembly.txt': b'generated module disassembly',
                       'initramfs.cpio.gz': b'archive', 'tree.dtbo': b'dtb',
                       'native/renamed.data': b'\x7fELFrest', 'kernel/Image': b'kernel',
                       'rootfs/init': b'#!/bin/sh\n', 'tools/runtime/notice': b'cache'}
            for name, content in entries.items():
                with self.subTest(name=name):
                    path = base / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(content)
                    self.assertIsNotNone(package.export_reason(name, path))

    def test_symlink_is_omitted_without_reading_its_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'external.py'
            path.symlink_to(Path(tmp) / 'absent-target')
            with patch.object(Path, 'open', side_effect=AssertionError('must not follow symlink')):
                self.assertIsNotNone(package.export_reason('external.py', path))

    @unittest.skipUnless(hasattr(os, 'mkfifo'), 'POSIX FIFO control')
    def test_fifo_with_compiled_suffix_is_rejected_before_hashing(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp); source = base / 'source'; source.mkdir()
            (source / 'input.py').write_text('source\n')
            renderer = source / 'demo/reviewer/linux_bringup_page.py'
            renderer.parent.mkdir(parents=True); renderer.write_text('renderer fixture\n')
            run = base / 'run'; (run / 'linux-build').mkdir(parents=True)
            prepared = run / 'linux-build/linux-release-inputs.json'
            write(prepared, {'phases': []})
            write(run / 'linux-chapter.log', {'renderer_sha256': viewer.sha(renderer),
                  'report_sha256': 'synthetic-report-digest', 'historical_layout_preview': False,
                  'sha256': 'synthetic-page-digest'})
            supplement = {'artifact_sha256': {}, 'prepared_inputs_sha256': viewer.sha(prepared)}
            completion = {'linux_report_sha256': 'synthetic-report-digest'}
            os.mkfifo(run / 'linux-build/unexpected.ko')
            out = base / 'export'

            def git(*args, **kwargs):
                if args[0] == 'status': return b''
                if args[0] == 'rev-parse': return (COMMIT + '\n').encode()
                if args[0] == 'ls-files': return b'input.py\0demo/reviewer/linux_bringup_page.py\0'
                raise AssertionError(args)

            def legacy_stage(*args, **kwargs):
                stage = out / 'legacy-validation/release'
                stage.mkdir(parents=True)
                write(stage / 'MANIFEST.json', {})
                return SimpleNamespace(returncode=0)

            original_sha = package.sha
            def no_fifo_hash(path):
                self.assertNotEqual(path.name, 'unexpected.ko', 'FIFO reached hashing')
                return original_sha(path)

            with patch.object(package, 'ROOT', source), patch.object(package.legacy, 'git', side_effect=git), \
                 patch.object(package.legacy, 'validate_run'), patch.object(package, 'validate_supplement', return_value=(completion, supplement)), \
                 patch.object(package.subprocess, 'run', side_effect=legacy_stage), patch.object(package, 'sha', side_effect=no_fifo_hash):
                with self.assertRaisesRegex(ValueError, 'Nonregular evidence'):
                    package.package(SimpleNamespace(run=run, output=out, physical_supplement=base / 'physical.zip'))
            self.assertFalse(list(out.glob('*.zip')))


class WrapperPreflightControls(unittest.TestCase):
    def test_dirty_source_refused_before_docker(self):
        with patch('sys.argv', ['run.py', '--fresh-runtime']), \
             patch.object(runner, 'git', return_value=' M source.py'), patch.object(runner, 'capture') as docker:
            with self.assertRaisesRegex(RuntimeError, 'Commit source changes'):
                runner.main()
            docker.assert_not_called()

    def test_missing_fresh_option_refused_before_side_effects(self):
        with patch('sys.argv', ['run.py']), patch.object(runner, 'git') as git, \
             contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as error:
                runner.main()
            self.assertEqual(error.exception.code, 2)
            git.assert_not_called()

    def test_remote_docker_context_is_refused(self):
        def git(*args, **kwargs):
            return '' if args[0] == 'status' else COMMIT
        def capture(command, **kwargs):
            if command[:3] == ['docker', 'context', 'show']: return 'remote'
            if command[:3] == ['docker', 'context', 'inspect']: return 'ssh://unavailable.invalid'
            raise AssertionError('Unexpected command after remote-context detection')
        with patch('sys.argv', ['run.py', '--fresh-runtime']), patch.object(runner, 'git', side_effect=git), \
             patch.object(runner, 'capture', side_effect=capture), patch.object(runner.subprocess, 'run') as process:
            with self.assertRaisesRegex(RuntimeError, 'local Unix-socket'):
                runner.main()
            process.assert_not_called()


class RendererSourceControls(unittest.TestCase):
    def reports(self, base, linux_commit=COMMIT):
        old = base / 'reviewer/result/report.json'
        new = base / 'linux-build/linux-release-01/report.json'
        repair = dict(status='passed', rtl_routed_traces_identical=True,
                      physical_binding={'sdf_annotated': False},
                      cases={f'{variant}-{implementation}': [{'status': 'qualified'}, {'status': 'rejected'}]
                             for variant in ('original_control', 'repaired') for implementation in ('rtl', 'routed')},
                      trace_comparisons=[{'byte_identical': True}] * 4)
        demos = {name: {} for name in ('uart', 'spi', 'eeprom', 'mcp23017',
                 'recipe_preflight', 'trigger_repair', 'witness_reduction', 'mcp23017_autonomous')}
        demos['repair_routed'] = repair
        write(old, dict(schema='protocol-reviewer-v7', status='complete', revision=COMMIT,
                        demos=demos))
        write(new, dict(schema='linux-release-reproduction-v1', status='passed', source_commit=linux_commit))
        old.with_name('index.html').write_text('<!doctype html><title>fixture</title>')
        new.with_name('index.html').write_text('<!doctype html><title>fixture</title>')
        return old, new

    def test_mixed_linux_revision_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp); old, new = self.reports(base, 'b' * 40)
            with self.assertRaisesRegex(ValueError, 'Linux reviewer source revision differs'):
                viewer.generate_landing(base, old, new, COMMIT)
            self.assertFalse((base / 'index.html').exists())

    def test_same_revision_landing_uses_portable_relative_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp); old, new = self.reports(base)
            result = viewer.generate_landing(base, old, new, COMMIT)
            page = (base / 'index.html').read_text()
            self.assertIn('href="reviewer/result/index.html"', page)
            self.assertIn('href="linux-build/linux-release-01/index.html"', page)
            self.assertNotIn(str(base), page)
            self.assertEqual(result['sha256'], viewer.sha(base / 'index.html'))
            self.assertIn('href="reviewer/result/uart/index.html"', page)
            self.assertIn('<td>1 / 2</td><td>1 / 2</td>', page)
            self.assertIn('All 4 corresponding public-pin trace pairs', page)
            self.assertIn('does not establish routed coverage for every protocol', page)

    def test_changed_trace_agreement_is_rejected_before_landing(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp); old, new = self.reports(base)
            report = json.loads(old.read_text())
            report['demos']['repair_routed']['trace_comparisons'][0]['byte_identical'] = False
            write(old, report)
            with self.assertRaisesRegex(ValueError, 'Routed trace comparison differs'):
                viewer.generate_landing(base, old, new, COMMIT)
            self.assertFalse((base / 'index.html').exists())

    def test_changed_copied_report_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp); child = base / 'linux/audit.json'
            write(child, {'status': 'passed'})
            write(base / 'report.json', dict(schema='linux-release-reproduction-v1', status='passed',
                  child_reports={'linux/audit.json': viewer.sha(child)}))
            write(child, {'status': 'passed', 'changed': True})
            with self.assertRaisesRegex(ValueError, 'Child report hash differs'):
                viewer.generate(base)
            self.assertFalse((base / 'index.html').exists())

    def test_historical_layout_preview_cannot_become_release_landing(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp); old, new = self.reports(base)
            report = json.loads(new.read_text()); report['historical_preview'] = True; write(new, report)
            with self.assertRaisesRegex(ValueError, 'Historical preview'):
                viewer.generate_landing(base, old, new, COMMIT)
            self.assertFalse((base / 'index.html').exists())


if __name__ == '__main__':
    unittest.main()
