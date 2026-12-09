# SPDX-License-Identifier: Apache-2.0
"""Acquisition runtime selection must remain qualified, offline and portable."""
import copy
import json
from pathlib import Path
import shutil
import socket
import tempfile
import unittest
from unittest.mock import patch

from experiments.reply_sequence_acquisition import run, verify
import test_buscraft40_runtime as runtime_fixtures
from tools import build_buscraft40_runtime as runtime


class AcquisitionRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.fixture = runtime_fixtures.RuntimeTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.record = self.fixture.record
        self.receipt = self.fixture.root/'runtime.json'
        self.receipt.write_bytes(runtime.encode(self.record))
        (self.fixture.root/'progress.json').write_bytes(runtime.encode(self.record))
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.out = self.root/'evidence'
        self.out.mkdir()

    def capture(self):
        with patch.object(runtime, 'local_environment', return_value={}), \
             patch.object(runtime, 'inspect_image', return_value=self.record['images']['linux']) as inspect, \
             patch.object(runtime, 'probe_image', return_value=self.record['probe']) as probe:
            selected, binding = run.capture_runtime(self.receipt, self.out, 'unix:///live.sock')
        inspect.assert_called_once_with(selected, 'unix:///live.sock', {})
        probe.assert_called_once_with(selected, 'unix:///live.sock', {})
        return selected, binding

    def evidence(self):
        selected, binding = self.capture()
        for name in run.RUNTIME_SOURCES:
            target = self.out/'source'/name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(run.ROOT/name, target)
        run.save(self.out/'image-inspect.json', self.record['images']['linux'])
        launch = dict(runtime=selected, network='none', runtime_binding=binding,
                      source_hashes={n: run.sha(self.out/'source'/n) for n in run.RUNTIME_SOURCES},
                      image_inspect_sha256=run.sha(self.out/'image-inspect.json'), exit_code=0,
                      command=run.container_command(['docker', '--host', 'unix:///live.sock'],
                                                    self.out/'source', self.out, selected))
        return launch

    def test_fresh_receipt_is_live_checked_and_all_build_files_copied(self):
        selected, binding = self.capture()
        self.assertNotEqual(selected, run.IMAGE)
        expected = {'runtime.json', 'progress.json', 'reviewer.iid', 'linux.iid',
                    'reviewer-build.log', 'linux-build.log'}
        expected.update('recipes/'+n for n in runtime.RECIPES)
        self.assertEqual(set(binding['files']), expected)
        for name in expected:
            self.assertEqual((self.out/'runtime-build'/name).read_bytes(),
                             (self.fixture.root/name).read_bytes())

    def test_offline_verification_works_after_evidence_and_builder_move(self):
        launch = self.evidence()
        moved = self.root/'restored'
        self.out.rename(moved)
        self.fixture.root.rename(self.fixture.root.with_name(self.fixture.root.name+'-moved'))
        self.addCleanup(shutil.rmtree, self.fixture.root.with_name(self.fixture.root.name+'-moved'))
        with patch.object(runtime, 'local_environment', side_effect=AssertionError('must be offline')), \
             patch.object(runtime, 'inspect_image', side_effect=AssertionError('must be offline')), \
             patch.object(runtime, 'probe_image', side_effect=AssertionError('must be offline')):
            proof = verify.verify_runtime(moved, launch)
        self.assertEqual(proof['image'], self.record['linux_image'])
        self.assertTrue(proof['offline_receipt_check'])

    def test_mutated_receipt_recipe_or_build_log_rejected(self):
        launch = self.evidence()
        for name in ('runtime.json', 'recipes/demo/reviewer/Dockerfile', 'linux-build.log'):
            path = self.out/'runtime-build'/name
            before = path.read_bytes()
            path.write_bytes(before+b'\nchanged\n')
            with self.subTest(file=name), self.assertRaisesRegex(ValueError, 'runtime bundle file differs'):
                verify.verify_runtime(self.out, launch)
            path.write_bytes(before)

    def test_recipe_still_rejected_if_outer_manifest_is_rewritten(self):
        launch = self.evidence()
        name = 'recipes/demo/reviewer/Dockerfile'
        path = self.out/'runtime-build'/name
        path.write_text('FROM unqualified:latest\n')
        launch['runtime_binding']['files'][name] = run.sha(path)
        with self.assertRaisesRegex(ValueError, 'captured runtime recipe differs'):
            verify.verify_runtime(self.out, launch)

    def test_arbitrary_runtime_or_inspection_mismatch_rejected(self):
        launch = self.evidence()
        changed = copy.deepcopy(launch)
        changed['runtime'] = 'sha256:'+'f'*64
        with self.assertRaisesRegex(ValueError, 'selected runtime differs'):
            verify.verify_runtime(self.out, changed)
        image = copy.deepcopy(self.record['images']['linux'])
        image['RootFS']['Layers'].append('sha256:'+'f'*64)
        run.save(self.out/'image-inspect.json', image)
        launch['image_inspect_sha256'] = run.sha(self.out/'image-inspect.json')
        with self.assertRaisesRegex(ValueError, 'inspected runtime differs'):
            verify.verify_runtime(self.out, launch)

    def test_missing_or_altered_tool_snapshot_rejected(self):
        launch = self.evidence()
        for name in run.RUNTIME_SOURCES:
            changed = copy.deepcopy(launch)
            changed['source_hashes'].pop(name)
            with self.subTest(missing=name), self.assertRaisesRegex(ValueError, 'runtime verifier source differs'):
                verify.verify_runtime(self.out, changed)
        path = self.out/'source'/run.RUNTIME_SOURCES[0]
        path.write_text('unqualified helper\n')
        launch['source_hashes'][run.RUNTIME_SOURCES[0]] = run.sha(path)
        launch['runtime_binding']['verifier_sources'][run.RUNTIME_SOURCES[0]] = run.sha(path)
        with self.assertRaisesRegex(ValueError, 'runtime verifier source differs'):
            verify.verify_runtime(self.out, launch)

    def test_launch_requires_selected_image_offline_flags_and_readonly_source(self):
        launch = self.evidence()
        command = launch['command']
        self.assertNotIn(run.IMAGE, command)
        self.assertEqual(command[command.index('--entrypoint')+2], launch['runtime'])
        changes = [('never', 'always'), ('none', 'host'), ('linux/arm64', 'linux/amd64'),
                   (launch['runtime'], run.IMAGE), ('unix:///live.sock', 'tcp://remote:2375'),
                   (command[command.index('--mount')+1],
                    command[command.index('--mount')+1].removesuffix(',readonly'))]
        for before, after in changes:
            changed = copy.deepcopy(launch)
            changed['command'][changed['command'].index(before)] = after
            with self.subTest(before=before), self.assertRaises(ValueError):
                verify.verify_runtime(self.out, changed)
        changed = copy.deepcopy(launch)
        changed['command'].extend(['--network', 'host'])
        with self.assertRaisesRegex(ValueError, 'runtime launch command'):
            verify.verify_runtime(self.out, changed)

    def test_legacy_mode_still_requires_exact_cached_image(self):
        launch = dict(runtime=run.IMAGE, network='none')
        with patch.object(runtime, 'verify_receipt', side_effect=AssertionError('legacy uses no build receipt')):
            self.assertIsNone(verify.verify_runtime(self.out, launch))
            launch['runtime'] = self.record['linux_image']
            with self.assertRaisesRegex(ValueError, 'legacy runtime differs'):
                verify.verify_runtime(self.out, launch)

    def test_failed_live_qualification_retains_bundle_and_failed_launch(self):
        checkout = self.root/'checkout'
        output = checkout/'experiments/reply_sequence_acquisition/evidence/failed'
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(sock.close)
        socket_path = self.root/'docker.sock'
        sock.bind(str(socket_path))
        args = ['acquisition', '--output', str(output), '--dependencies', str(self.root/'dependencies'),
                '--runtime-receipt', str(self.receipt), '--socket', str(socket_path)]
        with patch.object(run, 'ROOT', checkout), patch('sys.argv', args), \
             patch.object(runtime, 'verify_receipt', side_effect=ValueError('live tools differ')), \
             patch.object(run.subprocess, 'run', side_effect=AssertionError('must not launch acquisition')):
            with self.assertRaisesRegex(ValueError, 'live tools differ'):
                run.main()
        failed = json.loads((output/'launch.json').read_text())
        self.assertEqual(failed['status'], 'failed')
        self.assertIsNone(failed['runtime'])
        self.assertNotIn('command', failed)
        self.assertTrue((output/'runtime-build/runtime.json').is_file())
        self.assertEqual((output/'runtime-build/linux-build.log').read_bytes(),
                         (self.fixture.root/'linux-build.log').read_bytes())


if __name__ == '__main__':
    unittest.main()
