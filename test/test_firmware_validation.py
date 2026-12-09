"""Final firmware images must be safe to fetch, including patched UART images."""

import hashlib
import importlib
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import protocol_program as p
from experiments.flexibility.firmware import long_uart
from experiments.flexibility import isa
from experiments.short_pulse_linux import program as pulse

uart = importlib.import_module("tools.uart_program")
PROFILES = ("legacy-v1", "flex-v2", "flex-v3")
ROOT = Path(__file__).resolve().parents[1]


class FinalImageTests(unittest.TestCase):
    def test_unreferenced_host_label_at_end_is_rejected(self):
        for profile in PROFILES:
            capacity = 64 if profile == "legacy-v1" else 128
            for size in (1, capacity):
                with self.subTest(profile=profile, size=size):
                    code = p.Assembler(profile)
                    code.emit(*([p.halt()] * size))
                    code.label("host_entry_after_image")
                    with self.assertRaisesRegex(ValueError, "host entry label"):
                        code.finish()

    def test_raw_host_entry_labels_cannot_escape_image(self):
        for address in (-1, 1, True, 0.0):
            with self.subTest(address=address):
                with self.assertRaisesRegex(ValueError, "host entry label"):
                    p.validate_words([p.halt()], labels={"resume": address})
        self.assertEqual(p.validate_words([p.halt()], labels={"resume": 0}), [0])

    def test_raw_images_use_the_same_structural_guards(self):
        for profile in PROFILES:
            for words in ([0x4101, 0], [0x3002, 0], [p.wait(0)],
                          [p.skip_ne(1), p.halt()]):
                with self.subTest(profile=profile, words=words):
                    with self.assertRaises(ValueError):
                        p.validate_words(words, profile)
        for words in (None, [], [True], [1.5], [-1], [65536], [0] * 129):
            with self.subTest(words=words):
                with self.assertRaises(ValueError):
                    p.validate_words(words, "flex-v3")
        words = [p.halt()]
        checked = p.validate_words(iter(words))
        self.assertEqual(checked, words)
        self.assertIsNot(checked, words)

    def test_uart_validates_final_image_and_long_uart_shares_that_path(self):
        def corrupt_count(words, profile):
            damaged = list(words)
            damaged[2] = 0x6000  # Invalid COUNT, injected at the validation boundary.
            return p.validate_words(damaged, profile)

        for generate in (lambda: uart.uart_program(b"A", 3),
                         lambda: long_uart(b"A", 3)):
            with self.subTest(generate=generate):
                with patch.object(uart, "validate_words", side_effect=corrupt_count):
                    with self.assertRaisesRegex(ValueError, "reserved instruction at word 2"):
                        generate()

    def test_repeating_uart_validates_after_final_patch(self):
        # A one-word HALT is valid before the final JMP 1 patch, invalid after it.
        with patch.object(pulse, "uart_program", return_value=[p.halt()]):
            with self.assertRaisesRegex(ValueError, "targets unwritten word 1"):
                pulse.uart_firmware()
        with patch.object(pulse, "uart_program", return_value=[0xB001, 0x4101, 0]):
            with self.assertRaisesRegex(ValueError, "reserved instruction at word 1"):
                pulse.uart_firmware()

    def test_repeating_uart_retains_payload_and_loaded_loop(self):
        original = uart.uart_program(pulse.UART_PAYLOAD, pulse.UART_PERIOD_CLOCKS, "flex-v3")
        repeating = pulse.uart_firmware()
        self.assertEqual(repeating[:-1], original[:-1])
        self.assertEqual(original[-1], p.halt())
        self.assertEqual(repeating[-1], p.jump(1, "flex-v3"))
        self.assertEqual(p.validate_words(repeating, "flex-v3"), repeating)
        for length in range(1, 15):
            for period in (3, 128, 4097):
                payload = bytes(range(length))
                self.assertEqual(long_uart(payload, period),
                                 uart.uart_program(payload, period, "flex-v2"))

    def test_qualified_uart_image_bytes_are_unchanged(self):
        for words, expected in (
                (long_uart(), "b9ee2fcdc59995f82e2523e7dbb105ed5770c08cf983c6a6f4089ff6cdbe1bfa"),
                (pulse.uart_firmware(), "6c1794b53be3a8ab26270374757229a556d9283115b4a54b18d0589fd789c003")):
            payload = b"".join(word.to_bytes(2, "little") for word in words)
            self.assertEqual(hashlib.sha256(payload).hexdigest(), expected)

    def test_candidate_assembler_uses_structural_guards(self):
        for words in ([0x4101, 0], [0x307f, 0], [p.wait(0)]):
            code = isa.Assembler()
            code.emit(*words)
            with self.subTest(words=words), self.assertRaises(ValueError):
                code.finish()
        code = isa.Assembler()
        code.emit(p.halt())
        code.label("unloaded_host_entry")
        with self.assertRaisesRegex(ValueError, "host entry label"):
            code.finish()
        code = isa.Assembler()
        code.emit(p.pause())
        with self.assertRaisesRegex(ValueError, "reaches unwritten"):
            code.finish()
        self.assertEqual(code.finish(allow_terminal_pause=True).words, [p.pause()])
        with self.assertRaisesRegex(ValueError, "must be boolean"):
            code.finish(allow_terminal_pause=1)
        code = isa.Assembler()
        code.emit(p.pause(), p.wait(0))
        with self.assertRaisesRegex(ValueError, "reaches unwritten"):
            code.finish(allow_terminal_pause=True)

    def test_uart_script_and_module_entry_points_still_work(self):
        for entry in ([str(ROOT / "tools/uart_program.py")], ["-m", "tools.uart_program"]):
            result = subprocess.run([sys.executable, *entry, "a5", "--period", "3"],
                                    cwd=ROOT, text=True, capture_output=True, check=True)
            self.assertEqual([int(line, 16) for line in result.stdout.splitlines()],
                             uart.uart_program([0xA5], 3))


if __name__ == "__main__":
    unittest.main()
