# SPDX-License-Identifier: Apache-2.0
"""Offline rejection controls for the narrowly scoped hosted-action adaptation."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import prepare_hosted_actions as action


def step(name, content):
    return '    - name: ' + name + '\n' + content + '\n'


def fixture(stage):
    text = "name: Fixture\nruns:\n  using: composite\n  steps:\n"
    if stage == 'precheck':
        text += step('Checkout tt-support-tools repo', '      uses: actions/checkout@v6')
    if stage != 'gds':
        text += step('Download GDS artifact', '      uses: actions/download-artifact@v7')
    text += step('Setup python', '      uses: actions/setup-python@v6')
    text += step('Install dependencies', '      shell: bash\n      run: pip install -r requirements.txt')
    command = {
        'gds': './tt/tt_tool.py --harden $TT_ARGS',
        'precheck': 'nix-shell --run "python precheck.py --gds ${{ github.workspace }}/tt_submission/*.gds* --tech ${{ env.PDK }}"',
        'gl_test': 'GATES=yes make\n        test -f results.xml\n        ! grep failure results.xml',
    }[stage]
    text += step('Run checks', '      shell: bash\n      run: |\n        ' + command)
    for name, uses in action.REMOVALS[stage].items():
        if uses.startswith('actions/upload-artifact@'):
            text += step(name, '      uses: ' + uses)
    return text


class HostedActionPreparation(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'official'
        self.source.mkdir()
        self.files = {name: fixture(stage).encode() for stage, name in action.SOURCES.items()}
        self.files['install_sg13cmos5l.sh'] = b'#!/bin/sh\nset -eu\ntrue\n'
        self.files['LICENSE'] = b'Fixture upstream license\n'
        for name, data in self.files.items():
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        self.hashes = {name: action.digest(data) for name, data in self.files.items()}
        self.hash_patch = patch.object(action, 'SOURCE_HASHES', self.hashes)
        self.hash_patch.start()
        self.addCleanup(self.hash_patch.stop)
        git_patch = patch.object(action.subprocess, 'run', return_value=subprocess.CompletedProcess(
            [], 0, action.ACTION_REVISION + '\n', ''))
        self.git = git_patch.start()
        self.addCleanup(git_patch.stop)
        self.output = self.root / 'prepared'

    def test_commands_and_originals_preserved_with_reviewable_manifest(self):
        manifest = action.prepare(self.source, self.output)
        self.assertFalse(manifest['verification_executed'])
        self.assertEqual(sum(len(x['removed_steps']) for x in manifest['stages'].values()), 8)
        self.assertEqual(sum(len(x['added_steps']) for x in manifest['stages'].values()), 3)
        for stage, name in action.SOURCES.items():
            before = self.files[name].decode()
            after = (self.output / stage / 'action.yml').read_text()
            self.assertEqual((self.source / name).read_bytes(), self.files[name])
            self.assertEqual((self.output / 'upstream' / name).read_bytes(), self.files[name])
            self.assertNotIn('actions/upload-artifact', after)
            self.assertNotIn('actions/download-artifact', after)
            self.assertTrue(after.startswith(action.MODIFICATION_NOTICE))
            original_checks = before.split('    - name: Run checks\n', 1)[1].split('    - name:', 1)[0]
            self.assertIn('    - name: Run checks\n' + original_checks, after)
            self.assertLess(after.index('actions/setup-python@v6'), after.index('python -m venv'))
            self.assertLess(after.index('python -m venv'), after.index('pip install'))
            self.assertIn('>> "$GITHUB_PATH"', after)
            self.assertIn('VIRTUAL_ENV=%s', after)
        self.assertTrue((self.output / 'review.diff').read_text().startswith('--- upstream/action.yml'))
        for path in ('install_sg13cmos5l.sh', 'gds/install_sg13cmos5l.sh'):
            self.assertEqual((self.output / path).read_bytes(), self.files['install_sg13cmos5l.sh'])
            self.assertTrue((self.output / path).stat().st_mode & 0o111)
        for path in ('LICENSE', 'upstream/LICENSE'):
            self.assertEqual((self.output / path).read_bytes(), self.files['LICENSE'])

    def test_changed_commands_new_steps_and_installer_are_rejected_before_output(self):
        mutations = {
            'action.yml': lambda data: data.replace(b'--harden', b'--print-stats'),
            'precheck/action.yml': lambda data: data + step('Unexpected step', '      run: true').encode(),
            'gl_test/action.yml': lambda data: data.replace(b'! grep failure results.xml', b'true'),
            'install_sg13cmos5l.sh': lambda data: data.replace(b'true', b'false'),
            'LICENSE': lambda data: data + b'changed license\n',
        }
        for name, mutate in mutations.items():
            path = self.source / name
            original = path.read_bytes()
            with self.subTest(name=name):
                path.write_bytes(mutate(original))
                with self.assertRaisesRegex(ValueError, 'Upstream input changed'):
                    action.prepare(self.source, self.output)
                self.assertFalse(self.output.exists())
                path.write_bytes(original)

    def test_wrong_revision_is_rejected(self):
        self.git.return_value.stdout = '0' * 40
        with self.assertRaisesRegex(ValueError, 'Unexpected upstream action revision'):
            action.prepare(self.source, self.output)
        self.assertFalse(self.output.exists())

    def test_missing_input_and_symlink_rejected(self):
        path = self.source / 'action.yml'
        path.unlink()
        with self.assertRaisesRegex(ValueError, 'Missing or linked'):
            action.prepare(self.source, self.output)
        other = self.root / 'other.yml'
        other.write_bytes(self.files['action.yml'])
        path.symlink_to(other)
        with self.assertRaisesRegex(ValueError, 'Missing or linked'):
            action.prepare(self.source, self.output)

    def test_existing_output_cannot_be_overwritten(self):
        self.output.mkdir()
        sentinel = self.output / 'preserved'
        sentinel.write_text('keep')
        with self.assertRaisesRegex(ValueError, 'Output already exists'):
            action.prepare(self.source, self.output)
        self.assertEqual(sentinel.read_text(), 'keep')

    def test_upstream_tree_cannot_be_used_for_output(self):
        with self.assertRaisesRegex(ValueError, 'must be separate'):
            action.prepare(self.source, self.source / 'generated')
        self.assertFalse((self.source / 'generated').exists())

    def test_unexpected_removal_and_extra_transport_rejected(self):
        text = fixture('gds')
        with self.assertRaisesRegex(ValueError, 'Unexpected action in removed step'):
            action.transform('gds', text.replace('actions/upload-artifact@v7', 'other/action@v1', 1))
        with self.assertRaisesRegex(ValueError, 'Unreviewed artifact transport'):
            action.transform('gds', text + step('Extra transport', '      uses: actions/upload-artifact@v7'))
        with self.assertRaisesRegex(ValueError, 'Missing expected transport'):
            action.transform('gds', text.replace('Publish build logs', 'Unexpected renamed step'))


if __name__ == '__main__':
    unittest.main()
