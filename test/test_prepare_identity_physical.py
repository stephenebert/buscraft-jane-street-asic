# SPDX-License-Identifier: Apache-2.0
"""Preparation path guards must fail before reading evidence or invoking tools."""
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from tools import prepare_identity_physical as prepare


class PreparationPaths(unittest.TestCase):
    def test_source_zip_fails_with_actionable_checkout_prerequisite_before_tools(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            args = SimpleNamespace(output=root / 'build' / 'fresh')
            with patch.object(prepare, 'ROOT', root), patch.object(prepare.build_guard, 'verify') as guard:
                with self.assertRaisesRegex(ValueError, 'full git clone; source ZIPs'):
                    prepare.prepare(args)
                guard.assert_not_called()
                self.assertFalse(args.output.exists())

    def test_parent_traversal_cannot_escape_build(self):
        args = SimpleNamespace(output=prepare.ROOT / 'build' / '..' / 'outside-new')
        with patch.object(prepare.build_guard, 'verify') as guard:
            with self.assertRaisesRegex(ValueError, 'parent traversal'):
                prepare.prepare(args)
            guard.assert_not_called()

    def test_non_build_output_rejected_before_tool_access(self):
        args = SimpleNamespace(output=prepare.ROOT / 'outside-new')
        with patch.object(prepare.build_guard, 'verify') as guard:
            with self.assertRaisesRegex(ValueError, 'under this checkout build'):
                prepare.prepare(args)
            guard.assert_not_called()


if __name__ == '__main__':
    unittest.main()
