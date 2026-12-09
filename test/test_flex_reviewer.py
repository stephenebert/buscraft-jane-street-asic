# SPDX-License-Identifier: Apache-2.0
"""Evidence identity rejection controls; these tests do not simulate a chip."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from demo.reviewer import flex
from tools.qualify_trigger import validate_child_report


class FlexReviewerEvidence(unittest.TestCase):
    def test_wrong_child_profile_bank_or_exit_cannot_be_reported_as_qualified(self):
        correct = dict(hardware_profile='flex-v2', engine=1, status='qualified')
        validate_child_report(correct, 'flex-v2', 1, 'qualified')
        for changed in (dict(hardware_profile='legacy-v1'), dict(engine=0),
                        dict(engine=True), dict(status='rejected')):
            with self.subTest(changed=changed), self.assertRaises(RuntimeError):
                validate_child_report(dict(correct, **changed), 'flex-v2', 1, 'qualified')

    def test_physical_binding_requires_exact_complete_receipts_and_rtl(self):
        sources = json.loads((flex.ROOT / 'results/flexibility_prototype.json').read_text())['rtl_sha256']
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)
            result = flex.physical_binding(output, sources)
            self.assertEqual(result['retained_artifacts_verified'], 59)
            self.assertIs(result['rerun'], False)
            bad = dict(sources)
            bad[next(iter(bad))] = '0' * 64
            with self.assertRaisesRegex(ValueError, 'RTL differs'):
                flex.physical_binding(output, bad)
            fake = output / 'fake'
            (fake / 'results/flexibility_evidence').mkdir(parents=True)
            (fake / 'results/flexibility_evidence/manifest.json').write_text('{"files":[]}')
            with patch.object(flex, 'ROOT', fake):
                with self.assertRaisesRegex(ValueError, 'inventory differs'):
                    flex.physical_binding(output, sources)


if __name__ == '__main__':
    unittest.main()
