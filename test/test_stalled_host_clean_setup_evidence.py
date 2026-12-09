# SPDX-License-Identifier: Apache-2.0
"""Receipt-graph controls use an existing retained dependency build, no Docker."""
from contextlib import contextmanager
import json
from pathlib import Path
import tarfile
import tempfile
import unittest

from tools.stalled_host_clean_setup_evidence import ROOT, check_dependencies, check_runtime_invocation, safe


class RuntimeInvocationTests(unittest.TestCase):
    endpoint = 'unix:///tmp/recovery-docker.sock'
    image = 'sha256:' + '1' * 64

    def command(self):
        return ['docker', '--host', self.endpoint, 'run', '--rm', '--entrypoint', 'python3',
                self.image, '-B', '/work/tools/check_race_window_dependencies.py', '--runtime-image', self.image]

    def test_checker_can_name_same_image_as_docker(self):
        check_runtime_invocation(self.command(), self.endpoint, self.image, dependency_check=True)

    def test_different_docker_image_is_rejected(self):
        command = self.command()
        command[7] = 'sha256:' + '2' * 64
        with self.assertRaisesRegex(ValueError, 'Docker image operand'):
            check_runtime_invocation(command, self.endpoint, self.image, dependency_check=True)

    def test_different_checker_image_is_rejected(self):
        command = self.command()
        command[-1] = 'sha256:' + '2' * 64
        with self.assertRaisesRegex(ValueError, 'checker runtime option'):
            check_runtime_invocation(command, self.endpoint, self.image, dependency_check=True)


class FreshDependencyReceiptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='recovery-receipt-controls-')
        cls.root = Path(cls.temporary.name)
        with tarfile.open(ROOT / 'results/short_pulse_clean_setup_evidence.tar.gz', 'r:gz') as archive:
            for member in archive.getmembers():
                safe(member.name)
                if member.name.startswith('dependency/') or member.name == 'setup/checkout-receipts.json':
                    if not member.isfile():
                        raise ValueError('nonregular retained receipt')
                    path = cls.root / member.name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(archive.extractfile(member).read())
        cls.checkouts = json.loads((cls.root / 'setup/checkout-receipts.json').read_text())

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    @contextmanager
    def changed(self, relative, mutate):
        path = self.root / 'dependency' / relative
        original = path.read_bytes()
        value = json.loads(original)
        mutate(value)
        path.write_text(json.dumps(value))
        try:
            yield
        finally:
            path.write_bytes(original)

    def check(self):
        return check_dependencies(self.root, self.checkouts)

    def test_retained_fresh_dependency_graph_qualifies(self):
        completion, runtime, volume, provenance = self.check()
        self.assertEqual(completion['status'], 'passed')
        self.assertEqual(completion['linux_image'], runtime['linux_image'])
        self.assertTrue(volume['Name'])
        self.assertEqual(provenance['status'], 'passed')

    def test_cached_runtime_cannot_be_claimed_fresh(self):
        with self.changed('declaration.json', lambda value: value.update(fresh_runtime=False)):
            with self.assertRaisesRegex(ValueError, 'fresh local declaration'):
                self.check()

    def test_enabled_build_cache_is_rejected(self):
        with self.changed('runtime-binding.json', lambda value: value.update(linux_build_cache_disabled=False)):
            with self.assertRaisesRegex(ValueError, 'fresh runtime binding'):
                self.check()

    def test_another_kernel_volume_is_rejected(self):
        with self.changed('lifecycle.json', lambda value: value.update(kernel_volume='unrelated-volume')):
            with self.assertRaisesRegex(ValueError, 'new kernel volume'):
                self.check()

    def test_wrong_container_runtime_is_rejected(self):
        with self.changed('identity/linux-final.json', lambda value: value['identity'].update(Image='sha256:' + '0' * 64)):
            with self.assertRaisesRegex(ValueError, 'dependency container'):
                self.check()

    def test_writable_reviewer_source_is_rejected(self):
        def mutate(value):
            next(m for m in value['identity']['mounts'] if m['Destination'] == '/work')['RW'] = True
        with self.changed('identity/reviewer-container.json', mutate):
            with self.assertRaisesRegex(ValueError, 'source mount'):
                self.check()

    def test_modified_binary_provenance_is_rejected(self):
        relative = 'linux-build/linux-release-01/provenance/report.json'
        with self.changed(relative, lambda value: value.update(kernel_source_sha256='0' * 64)):
            with self.assertRaisesRegex(ValueError, 'source-to-binary provenance'):
                self.check()


if __name__ == '__main__':
    unittest.main()
