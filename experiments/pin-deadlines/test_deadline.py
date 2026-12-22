# SPDX-License-Identifier: Apache-2.0
from deadline import KINDS, POL, case, ranked, route, sample, response
import unittest
from prospect import predict


class TestTiming(unittest.TestCase):
    def test_real_images(self):
        self.assertEqual([case(k)["extra"] for k in KINDS], [0, 1, 0, 2])
        self.assertEqual(case("packed")["visited"], [3, 9, 10])

    def test_bad_paths(self):
        for code in (
            [0x8004, 0x3001, 0x5001],
            [0x8004, 0x8000, 0x5001],
            [0x8004, 0xB000, 0x5001],
            [0x810C, 0x5001],
            [0x8004, 0x5000],
            [0x8004, 0x5005],
            [0x8004, 0x0000, 0x5001],
        ):
            with self.assertRaises(ValueError):
                response([*code, 0x3000 + len(code)], 0, len(code) - 1)

    def test_insert_wait(self):
        a = response([0x8004, 0x5001, 0x3002], 0, 1)
        b = response([0x8004, 0x2000, 0x5001, 0x3003], 0, 2)
        self.assertEqual(
            route(b, 0, 2, 3, "slow", 110000)["bound_ps"]
            - route(a, 0, 2, 3, "slow", 110000)["bound_ps"],
            20000,
        )

    def test_rank(self):
        self.assertEqual(
            [g[0]["engine"] for g in ranked(case("hx711"), 2, 3, 100000)], [0, 2, 1, 3]
        )

    def test_half_open_and_deadline(self):
        r = route(case("jtag"), 0, 2, 3, "slow", 89105)
        self.assertEqual(r["slack_ps"], 0)
        self.assertEqual(r["screen"], "meets")
        self.assertEqual(route(case("jtag"), 0, 2, 3, "slow", 89104)["screen"], "uncertified")
        p = r["boundary_ps"]
        self.assertEqual(sample(r, p + 1, "rise") - sample(r, p - 1, "rise"), 19998)
        self.assertEqual(sample(r, p, "fall"), r["model_peak_ps"])

    def test_phase_envelope(self):
        for s in ("jtag", "microwire"):
            for g in ranked(case(s), 2, 3, 90000):
                for r in g:
                    self.assertEqual(
                        max(sample(r, p, d) for p in range(20000) for d in POL), r["model_peak_ps"]
                    )

    def test_protocol(self):
        for c, (rows, _) in predict().items():
            self.assertEqual(len(rows), 4)
            for a, b in ((rows[0], rows[1]), (rows[2], rows[3])):
                self.assertEqual(a["checks"], b["checks"])
                self.assertLess(a["grid_peak"], b["grid_peak"])
                self.assertEqual(a["late"], 0)
                self.assertEqual(b["late"] > 0, c == "slow")

    def test_collision(self):
        with self.assertRaises(ValueError):
            route(case("hx711"), 2, 2, 2, "slow", 100000)


class TestPinDecoder(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from records import Receipts

        db = Receipts()
        cls.host = db.files["predictions/slow.txt"]
        (cls.edges,) = db.job("slow")

    def test_correct_byte_one_tick_late(self):
        from decode import extract

        # Delay the second USER bit, retaining its value at the actual sample.
        changed = self.edges.replace(b"0 72077089 08 00", b"0 72097089 08 00", 1)
        _, _, checks, rows = extract(self.host, changed)[0]
        baseline = extract(self.host, self.edges)[0]
        self.assertEqual(checks, baseline[2])
        self.assertEqual((baseline[3][0]["delay"], rows[0]["delay"]), (86589, 106589))

    def test_hidden_glitch(self):
        from decode import extract

        # Two extra transitions before the same read value must fail the test.
        line = b"0 72077089 08 00"
        changed = self.edges.replace(line, line + b"\n0 72077090 08 08\n0 72077091 08 00", 1)
        with self.assertRaises((AssertionError, ValueError)):
            extract(self.host, changed)

    def test_bad_request(self):
        from decode import extract

        changed = self.host.replace(b"5000000 24", b"5000000 04", 1)
        with self.assertRaises(AssertionError):
            extract(changed, self.edges)


if __name__ == "__main__":
    unittest.main()
