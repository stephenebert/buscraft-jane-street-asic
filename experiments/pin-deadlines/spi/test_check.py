# SPDX-License-Identifier: Apache-2.0
"""Regression and negative controls. Run with python3 -B spi/test_check.py."""
import json
from itertools import product
import unittest

from check import bounds, nominal, phase_bins, sensitivity, summary, verify_grid
from model import HALF, TICK, Outputs, execute, grade, poll_sites, schedule
from recordings import BYTES, PHASES, calibrate, decode
from sources import IMAGES, VIEWS, checked, image, pin_archive


class SpiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.programs = {name: image(name) for name in IMAGES}
        with pin_archive() as z:
            cls.data = {k: z.read(k) for k in z.namelist()}
        cls.routes = json.loads(cls.data["sta.json"])

    def test_crc_and_timing_per_frame(self):
        for name, words in self.programs.items():
            for v in VIEWS:
                out = calibrate(self.data["base-"+v])
                with self.subTest(name=name, view=v):
                    _, obs, _ = verify_grid(name, words, self.data[name+"-"+v], self.routes[v], out)
                    self.assertEqual({k for k, g in obs.items() if not g.passes()},
                                     {(0, 255), (0, 165)} if name == "base" else set())
                    self.assertTrue(all(g.setup[0] >= 50_000 and min(g.hold) >= 50_000
                                        for g in obs.values()))

    def test_wire_only_matches_saved_rtl_sweeps(self):
        rtl = json.loads(self.data["rtl.json"])
        for name, words in self.programs.items():
            for key, phases, requests in (("bytes", PHASES, range(256)),
                                           ("phase", range(0, TICK, 500), BYTES)):
                for half, expected in rtl["candidate" if name == "pilot" else "base"][key].items():
                    h = int(half)
                    grades = [grade(execute(words, p, b, half=h).changes(Outputs()), p, b, h)
                              for p, b in product(phases, requests)]
                    self.assertEqual(summary(grades), expected)

    def test_real_poll_and_branch_paths(self):
        screen = json.loads(self.data["screen.json"])
        self.assertEqual(bounds(self.programs, screen, self.routes), (159227, 146119))
        self.assertEqual(schedule(self.programs["base"]), (1, 6))
        self.assertEqual(schedule(self.programs["pilot"]), (2, 7))
        inp, _ = nominal(self.routes[VIEWS[-1]])
        old = execute(self.programs["base"], 0, 255, inp)
        new = execute(self.programs["pilot"], 0, 255, inp)
        self.assertEqual(old.shifts[0].launch, new.shifts[0].launch)
        self.assertEqual(old.shifts[4].launch - new.shifts[4].launch, TICK)
        self.assertEqual((old.shifts[4].pc, new.shifts[4].pc), (77, 86))

    def test_phase_partition_and_uncertainty(self):
        for route in self.routes.values():
            inp, _ = nominal(route)
            for lo, stop in phase_bins(inp):
                for words in self.programs.values():
                    for byte in BYTES:
                        self.assertEqual(execute(words, lo, byte, inp), execute(words, stop-1, byte, inp))
        self.assertEqual(sensitivity(self.programs["pilot"], self.routes[VIEWS[-1]]),
                         (5105, 15417, 49689))

    def test_timing_control_preserves_crc(self):
        obs = decode(self.data["pilot-"+VIEWS[-1]], "pilot", HALF)
        events = obs[0, 255].copy()
        self.assertTrue(grade(events, 0, 255).passes())
        t, bit = events[2]
        events[2] = (t+TICK, bit)
        g = grade(events, 0, 255)
        self.assertFalse(g.passes())
        self.assertEqual(g.setup[4], 45391)
        events[2] = (t, "1")
        with self.assertRaisesRegex(ValueError, "wrong CRC"):
            grade(events, 0, 255)

    def test_broken_image_and_poll(self):
        with self.assertRaisesRegex(ValueError, "changed input"):
            checked(b"\x00", IMAGES["base"], "base")
        words = list(self.programs["base"])
        words[76] = 0x4500
        with self.assertRaisesRegex(ValueError, "expected JPIN"):
            poll_sites(words)
        words[6] = 0xEEEF
        with self.assertRaisesRegex(ValueError, "unsupported"):
            execute(words, 0, 255)


if __name__ == "__main__":
    unittest.main()
