# SPDX-License-Identifier: Apache-2.0
"""Controls for the causal table and the saved-pin grader."""

import json
import lzma
import unittest

from corpus import equal_temperature, possible_pulls, stock
from firmware import assemble
from run import HERE, check_rows, grade


class Controls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = stock()
        cls.common = equal_temperature(cls.cases)
        cls.records = json.loads(lzma.decompress((HERE / "captures.xz").read_bytes()))

    def test_prefix(self):
        for cases, deadline in ((self.cases, 205040), (self.common, 202400)):
            with self.subTest(deadline=deadline):
                host = cases["lm77"].host
                prefix = tuple(x for x in host if x[0] <= deadline)
                self.assertEqual(prefix, cases["lm92"].host[: len(prefix)])
                self.assertEqual(possible_pulls(cases, prefix), {0, 1})
                for bit in (0, 1):
                    self.assertEqual(possible_pulls(cases, prefix, bit), {bit})
                # A different clock schedule is outside the exact table.
                unseen = prefix[:-1] + ((deadline + 20, prefix[-1][1]),)
                self.assertEqual(possible_pulls(cases, unseen), set())

    def test_no_driver_names(self):
        anonymous = {str(i): case for i, case in enumerate(self.cases.values())}
        self.assertEqual(assemble(anonymous), assemble(self.cases))

    def test_missing_ack(self):
        # Omit the first ACK entirely. Alter both model records
        # together so a simple cross-model comparison cannot catch it.
        bad = {model: {**captures} for model, captures in self.records.items()}
        for captures in bad.values():
            h, sha, raw = captures["lm77"]
            ack = "26470 1 1\n27720 3 1\n29040 1 1\n29110 1 0\n"
            self.assertIn(ack, raw)
            captures["lm77"] = [h, sha, raw.replace(ack, "27720 3 0\n29040 1 0\n")]
        with self.assertRaisesRegex(ValueError, "write NACK"):
            grade(self.cases, self.common, bad)

    def test_pulse(self):
        rows = [tuple(map(int, s.split())) for s in self.records["rtl"]["lm77"][2].splitlines()]
        i = rows.index((27720, 3, 1)) + 1
        rows[i:i] = [(27900, 3, 0), (27920, 3, 1)]
        with self.assertRaisesRegex(ValueError, "high SCL"):
            check_rows(rows)

    def test_unjustified_inference(self):
        # The host-only table has no reason to separate these names.
        self.assertEqual(self.cases["lm83"], self.cases["max1668"])


if __name__ == "__main__":
    unittest.main()
