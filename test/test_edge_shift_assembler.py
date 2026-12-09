"""Assembler and firmware contracts for the prepared-output instruction."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from experiments.hx711_timing.firmware import channel_program, channel_target
from tools import protocol_program as isa
from tools.firmware_timeout import analyze_timeout
from tools.program_timing import ProgramMachine

ROOT = Path(__file__).resolve().parents[1]
EDGE = isa.EDGE_INSTRUCTION_SET


class EdgeShiftAssemblerTests(unittest.TestCase):
    def test_pin_edge_and_destination_encodings(self):
        emitted = []
        for dst in range(4):
            for level in range(2):
                for src in range(4):
                    emitted.append(isa.edge_shift(src, level, dst))
        self.assertEqual(emitted, list(range(0x8100, 0x8120)))
        for position, first_invalid in enumerate((4, 2, 4)):
            for invalid in (-1, first_invalid, True, False, 0.0, "0", None):
                args = [0, 0, 0]
                args[position] = invalid
                with self.subTest(args=args), self.assertRaises(ValueError):
                    isa.edge_shift(*args)

    def test_wait_family_keeps_old_encodings_and_rejects_every_other_word(self):
        for selection in isa.INSTRUCTION_SETS:
            profile = {
                isa.SHARED_INSTRUCTION_SET: isa.QUAD,
                isa.WORD_INSTRUCTION_SET: isa.WIDE,
            }.get(selection, "flex-v3")
            has_edge_shift = selection in (EDGE, isa.SHARED_INSTRUCTION_SET, isa.WORD_INSTRUCTION_SET)
            for arg in range(4096):
                word = 0x8000 | arg
                if arg < 8 or (has_edge_shift and 0x100 <= arg <= 0x11F):
                    self.assertEqual(isa.validate_words([word, 0], profile, instruction_set=selection),
                                     [word, 0])
                else:
                    with self.assertRaisesRegex(ValueError, "reserved instruction"):
                        isa.validate_words([word, 0], profile, instruction_set=selection)
        for profile in ("legacy-v1", "flex-v2"):
            with self.assertRaisesRegex(ValueError, "requires the flex-v3 hardware profile"):
                isa.Assembler(profile, instruction_set=EDGE)
        with self.assertRaisesRegex(ValueError, "unwritten word"):
            isa.validate_words([isa.edge_shift(2, 1, 3)], "flex-v3", instruction_set=EDGE)
        with self.assertRaisesRegex(ValueError, "unsupported or reserved"):
            ProgramMachine([isa.edge_shift(0, 0, 0), 0], profile="flex-v3")

    def test_isa_metadata_and_backwards_compatibility(self):
        for i, target in enumerate(isa.INSTRUCTION_SETS):
            for j, required in enumerate(isa.INSTRUCTION_SETS):
                self.assertEqual(isa.supports_instruction_set(target, required), i >= j)
        for args in ((EDGE, "unknown"), (None, EDGE)):
            with self.assertRaisesRegex(ValueError, "unknown instruction set"):
                isa.supports_instruction_set(*args)
        program = isa.Assembler("flex-v3", instruction_set=EDGE)
        program.emit(isa.acc_load(0x55), isa.tx_from_acc(), isa.edge_shift(1, 0, 2), isa.halt())
        result = program.finish()
        self.assertEqual(result.instruction_set, EDGE)
        self.assertEqual(result.words, [0x4455, 0x4900, 0x8111, 0])

    def test_watchdog_treats_edge_as_a_blocking_instruction(self):
        for word in range(0x8100, 0x8120):
            self.assertFalse(analyze_timeout([word, 0], instruction_set=EDGE)["proven"])
            result = analyze_timeout([isa.limit(1), word, 0], instruction_set=EDGE,
                                     max_cycles=257)
            self.assertTrue(result["proven"])
            self.assertEqual(result["bound_cycles"], 257)
            self.assertEqual(result["schema"], "firmware-timeout-edge-shift-v1")
            self.assertEqual(result["instruction_set"], EDGE)
        for invalid in (0x8008, 0x80FF, 0x8120, 0x8180, 0x8FFF):
            with self.assertRaisesRegex(ValueError, "reserved instruction"):
                analyze_timeout([invalid, 0], instruction_set=EDGE)
        for selection in (isa.BASE_INSTRUCTION_SET, isa.BYTE_INSTRUCTION_SET):
            with self.assertRaisesRegex(ValueError, "reserved instruction"):
                analyze_timeout([0x8100, 0], instruction_set=selection)

    def test_normal_hx711_assembler_matches_actual_linux_recording(self):
        from experiments.hx711_timing.firmware import write_hex
        cases = json.loads((ROOT / "experiments/hx711_linux/source-receipt.json").read_text())["cases"]
        for prepared, label, selection in ((False, "nominal", isa.BASE_INSTRUCTION_SET),
                                           (True, "prepared", EDGE)):
            program = channel_program(prepared=prepared)
            self.assertEqual(program.instruction_set, selection)
            self.assertEqual(channel_target(prepared=prepared), program.words)
            self.assertEqual(len(program.words), cases[label]["firmware_words"])
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "image.hex"
                write_hex(path, program.words)
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), cases[label]["firmware_sha256"])
                subprocess.run([sys.executable, "-B", "-m", "experiments.hx711_timing.firmware",
                                "channel", str(path)] + (["--prepared"] if prepared else []),
                               cwd=ROOT, check=True, capture_output=True)
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), cases[label]["firmware_sha256"])


if __name__ == "__main__":
    unittest.main()
