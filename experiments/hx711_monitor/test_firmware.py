# SPDX-License-Identifier: Apache-2.0
"""Run with python3 -m unittest experiments.hx711_monitor.test_firmware and Icarus on PATH."""

from pathlib import Path
import subprocess
import tempfile
import unittest

from experiments.hx711_monitor.firmware import monitor_program

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


class MonitorFirmwareTest(unittest.TestCase):
    def test_all_bits_both_channels_and_unsupported_gain(self):
        with tempfile.TemporaryDirectory() as tmp:
            bench = Path(tmp) / "bench.vvp"
            subprocess.run(["iverilog", "-g2012", "-s", "firmware_tb", "-o", bench,
                            HERE / "firmware_tb.v", ROOT / "src/flex_core.v"], check=True)
            for a, b in ((0x123456, 0xE1C387), (0x80C20F, 0x155AA0)):
                with self.subTest(a=a, b=b):
                    program = monitor_program(a, b)
                    # Fill unused slots with traps. A stray branch cannot return to the test.
                    image = program.words + [0x0001] * (128 - len(program.words))
                    (Path(tmp) / "monitor.hex").write_text("".join(f"{w:04x}\n" for w in image))
                    subprocess.run(["vvp", bench, f"+a={a:x}", f"+b={b:x}"], cwd=tmp, check=True)

    def test_reject_invalid_sensor_words(self):
        for word in (True, -1, 0x1000000):
            with self.assertRaises(ValueError):
                monitor_program(a128=word)
            with self.assertRaises(ValueError):
                monitor_program(b32=word)
