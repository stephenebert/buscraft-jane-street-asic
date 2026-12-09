# SPDX-License-Identifier: Apache-2.0
"""The matrix entry command must distinguish a qualified mismatch from a pass."""
import ast
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class MatrixWrapperOutcomeTests(unittest.TestCase):
    def test_prediction_outcome_exit_contract(self):
        for name in ('short_pulse_linux', 'race_window'):
            text = (ROOT / 'experiments' / name / 'reproduce.sh').read_text()
            script = text.split("<<'PY'\n", 1)[1].rsplit('\nPY', 1)[0]
            tree = ast.parse(script)
            # Execute the actual final outcome gate without Docker or the
            # preceding long experiment. Missing/changed gates fail this test.
            gate = tree.body[-1]
            self.assertIsInstance(gate, ast.If)
            code = compile(ast.Module(body=[gate], type_ignores=[]), name, 'exec')
            for outcome, expected in (('all_matched', 0), ('discrepancies', 2), (None, 2)):
                with self.subTest(wrapper=name, outcome=outcome):
                    report = {} if outcome is None else {'prediction_comparison': outcome}
                    try:
                        exec(code, {'report': report})
                    except SystemExit as error:
                        actual = error.code
                    else:
                        actual = 0
                    self.assertEqual(actual, expected)
            self.assertIn('-v "$task_root:/work:ro"', text)
            self.assertIn('-v "$task_root/$output:/work/$output"', text)


if __name__ == '__main__':
    unittest.main()
