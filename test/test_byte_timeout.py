"""Candidate byte operations retain one-cycle timeout semantics only when selected."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tools.firmware_timeout import analyze_timeout, read_hex
from tools.protocol_program import BYTE_INSTRUCTION_SET

ROOT = Path(__file__).resolve().parents[1]
ISA = BYTE_INSTRUCTION_SET


class ByteTimeoutTests(unittest.TestCase):
    def test_all_candidate_load_words_are_single_cycle_and_tagged(self):
        valid = list(range(0x4400, 0x4500)) + list(range(0x4700, 0x4900)) + [0x4500, 0x4600, 0x4900, 0x4A00]
        for word in valid:
            result = analyze_timeout([word, 0], max_cycles=2, instruction_set=ISA)
            self.assertTrue(result["proven"])
            self.assertEqual(result["bound_cycles"], 2)
            self.assertEqual(result["schema"], "firmware-timeout-byte-ops-v1")
            self.assertEqual(result["instruction_set"], ISA)
            self.assertIn("not the frozen hardware", result["hardware_scope"])
            with self.assertRaisesRegex(ValueError, "reserved instruction"):
                analyze_timeout([word, 0], max_cycles=2)

    def test_candidate_reserved_operands_stay_rejected(self):
        for high in (0x4500, 0x4600, 0x4900, 0x4A00):
            for low in range(1, 256):
                with self.assertRaisesRegex(ValueError, "reserved instruction"):
                    analyze_timeout([high | low, 0], instruction_set=ISA)
        for word in (0x4200, 0x4B00, 0x4FFF):
            with self.assertRaisesRegex(ValueError, "reserved instruction"):
                analyze_timeout([word, 0], instruction_set=ISA)

    def test_watchdog_and_data_dependent_branch_bounds(self):
        # LIMIT fetch plus 256 running cycles, including a blocked WAITPIN.
        result = analyze_timeout([0xE001, 0x44FF, 0x4600, 0x4A00, 0x8004, 0],
                                 max_cycles=257, instruction_set=ISA)
        self.assertEqual(result["bound_cycles"], 257)
        self.assertTrue(result["proven"])
        # Received data may take either branch even after ACC->RX.
        result = analyze_timeout([0x4400, 0x4A00, 0xA000, 0, 0x8004, 0],
                                 instruction_set=ISA)
        self.assertFalse(result["proven"])
        result = analyze_timeout([0xE001, 0x488C, 0xE001, 0x3001], instruction_set=ISA)
        self.assertFalse(result["proven"])
        self.assertIn("repeatable_limit", [x["code"] for x in result["diagnostics"]])

    def test_base_certificate_identity_is_unchanged(self):
        default = analyze_timeout([0xE001, 0x8004, 0], max_cycles=257)
        explicit = analyze_timeout([0xE001, 0x8004, 0], max_cycles=257, instruction_set="base-v1")
        self.assertEqual(default, explicit)
        self.assertEqual(default["schema"], "firmware-timeout-v1")
        self.assertNotIn("instruction_set", default)
        self.assertNotIn("hardware_scope", default)
        for bad in (True, None, 1, [], "byte-ops"):
            with self.assertRaisesRegex(ValueError, "unknown instruction set"):
                analyze_timeout([0], instruction_set=bad)

    def test_cli_and_hex_require_explicit_candidate_selection(self):
        with tempfile.TemporaryDirectory() as temporary:
            image = Path(temporary) / "candidate.hex"
            image.write_text("4400\n4500\n4707\n4900\n0000\n")
            with self.assertRaisesRegex(ValueError, "reserved instruction"):
                read_hex(image)
            self.assertEqual(read_hex(image, instruction_set=ISA), [0x4400, 0x4500, 0x4707, 0x4900, 0])
            for entry in ([str(ROOT / "tools/firmware_timeout.py")], ["-m", "tools.firmware_timeout"]):
                command = [sys.executable, *entry, str(image), "--profile", "flex-v3", "--max-cycles", "5"]
                rejected = subprocess.run(command, cwd=ROOT, text=True, capture_output=True)
                self.assertEqual(rejected.returncode, 2)
                self.assertIn("reserved instruction", rejected.stderr)
                passed = subprocess.run(command + ["--instruction-set", ISA], cwd=ROOT,
                                        text=True, capture_output=True, check=True)
                result = json.loads(passed.stdout)
                self.assertTrue(result["proven"])
                self.assertEqual(result["bound_cycles"], 5)
                self.assertEqual(result["instruction_set"], ISA)


if __name__ == "__main__":
    unittest.main()
