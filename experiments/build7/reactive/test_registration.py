# SPDX-License-Identifier: Apache-2.0
"""Negative controls for the offline historical inclusion proof."""
from copy import deepcopy
import json
from pathlib import PurePosixPath
import unittest

from . import commits, draw


class RegistrationProofTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.proof = json.loads((draw.HERE/'registration-proof.json').read_bytes())
        cls.trees = commits.checked_trees(cls.proof)
        cls.handins = json.loads((draw.HERE/'inputs.json').read_bytes())
        cls.root = commits.checked_root(cls.proof, 'inputs', cls.handins)
        cls.here = PurePosixPath('experiments/build7/reactive')

    def test_registration_id_is_pinned(self):
        changed = deepcopy(self.handins)
        changed['activity']['after'] = commits.REGISTRATIONS['draw']
        with self.assertRaisesRegex(ValueError, 'registration ID'):
            commits.checked_root(self.proof, 'inputs', changed)

    def test_changed_parent_invalidates_commit(self):
        changed = deepcopy(self.proof)
        commit = commits.REGISTRATIONS['inputs']
        changed['commits'][commit] = changed['commits'][commit].replace(
            commits.REGISTRATIONS['draw'], '0'*40)
        with self.assertRaisesRegex(ValueError, 'commit mismatch'):
            commits.checked_root(changed, 'inputs', self.handins)

    def test_reordered_entries_invalidate_tree(self):
        changed = deepcopy(self.proof)
        changed['trees'][self.root].reverse()
        with self.assertRaisesRegex(ValueError, 'tree mismatch'):
            commits.checked_trees(changed)

    def test_other_submission_at_same_path(self):
        with self.assertRaisesRegex(ValueError, 'registered file mismatch'):
            commits.check_file(self.trees, self.root, self.here/'mdio.py',
                               (draw.HERE/'i2c.py').read_bytes())

    def test_runner_lookup_is_only_permitted_edit(self):
        runner = (draw.HERE/'run.py').read_bytes()
        path = self.here/'run.py'
        commits.check_file(self.trees, self.root, path, commits.original_runner(runner))
        with self.assertRaisesRegex(ValueError, 'registered file mismatch'):
            commits.check_file(self.trees, self.root, path,
                               commits.original_runner(runner + b'\n'))

    def test_current_manual_at_historical_path(self):
        path = PurePosixPath('docs/isa.md')
        commits.check_file(self.trees, self.root, path, (draw.HERE/'isa-at-draw.md.txt').read_bytes())
        with self.assertRaisesRegex(ValueError, 'registered file mismatch'):
            commits.check_file(self.trees, self.root, path, (commits.ROOT/path).read_bytes())


if __name__ == '__main__':
    unittest.main()
