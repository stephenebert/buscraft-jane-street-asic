"""Explicit candidate ISA selection, unchanged firmware, and captured generation."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from tools import protocol_program as p
from tools.program_timing import ProgramMachine
from experiments.hardware_extension import firmware, run

ROOT = Path(__file__).resolve().parents[1]
ISA = p.BYTE_INSTRUCTION_SET


class ByteAssemblerTests(unittest.TestCase):
    def test_public_encoders_cover_all_byte_operands(self):
        for value in range(256):
            self.assertEqual(p.acc_load(value), 0x4400 | value)
            self.assertEqual(p.crc_msb(value), 0x4700 | value)
            self.assertEqual(p.crc_lsb(value), 0x4800 | value)
        self.assertEqual([p.acc_xor_rx(), p.acc_add_rx(), p.tx_from_acc(), p.rx_from_acc()],
                         [0x4500, 0x4600, 0x4900, 0x4A00])
        for encode in (p.acc_load, p.crc_msb, p.crc_lsb):
            for value in (-1, 256, True, False, 1.0, "1", None):
                with self.subTest(encode=encode.__name__, value=value), self.assertRaises(ValueError):
                    encode(value)

    def test_every_load_family_encoding_uses_the_selected_isa(self):
        base = set(range(0x100)) | {0x100, 0x300}
        candidate = base | set(range(0x400, 0x500)) | set(range(0x700, 0x900)) | {0x500, 0x600, 0x900, 0xA00}
        for profile, isa, valid in ((name, p.BASE_INSTRUCTION_SET, base)
                                   for name in ("legacy-v1", "flex-v2", "flex-v3")):
            self.check_decoder(profile, isa, valid)
        self.check_decoder("flex-v3", ISA, candidate)

    def check_decoder(self, profile, isa, valid):
        for arg in range(4096):
            words = [p.halt(), 0x4000 | arg]
            if arg in valid:
                self.assertEqual(p.validate_words(words, profile, instruction_set=isa), words)
            else:
                with self.assertRaisesRegex(ValueError, "reserved instruction"):
                    p.validate_words(words, profile, instruction_set=isa)

    def test_profile_selection_and_program_metadata_are_explicit(self):
        default = p.Assembler("flex-v3")
        default.emit(p.acc_load(0), p.halt())
        with self.assertRaisesRegex(ValueError, "reserved instruction"):
            default.finish()
        for profile in ("legacy-v1", "flex-v2"):
            with self.assertRaisesRegex(ValueError, "byte-ops-v1 requires the flex-v3 hardware profile"):
                p.Assembler(profile, instruction_set=ISA)
        for bad in (None, True, 1, [], {}, "byte-ops", b"byte-ops-v1"):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "unknown instruction set"):
                p.Assembler("flex-v3", instruction_set=bad)
        code = p.Assembler("flex-v3", instruction_set=ISA)
        code.emit(p.acc_load(255), p.acc_add_rx(), p.tx_from_acc(), p.halt())
        image = code.finish()
        self.assertEqual(image.instruction_set, ISA)
        self.assertEqual(image.words, [0x44FF, 0x4600, 0x4900, 0])
        self.assertEqual(p.Program([p.halt()], {}).instruction_set, p.BASE_INSTRUCTION_SET)

    def test_new_operations_do_not_bypass_structural_guards(self):
        for words in ([p.acc_load(0)], [p.acc_xor_rx(), p.pause()],
                      [p.acc_load(0), p.skip_ne(1), p.halt()],
                      [p.acc_add_rx(), p.jump(3, "flex-v3"), p.halt()]):
            code = p.Assembler("flex-v3", instruction_set=ISA)
            code.emit(*words)
            with self.subTest(words=words), self.assertRaisesRegex(ValueError, "unwritten"):
                code.finish()
        code = p.Assembler("flex-v3", instruction_set=ISA)
        code.label("entry")
        code.emit(p.acc_load(0), p.acc_xor_rx())
        code.branch("loop", "entry")
        code.emit(p.halt())
        self.assertEqual(code.finish().labels, {"entry": 0})
        code.label("unloaded_entry")
        with self.assertRaisesRegex(ValueError, "host entry label"):
            code.finish()
        words = [p.halt()] + [p.acc_load(0)] * 127
        self.assertEqual(p.validate_words(words, "flex-v3", instruction_set=ISA), words)
        with self.assertRaisesRegex(ValueError, "one through 128"):
            p.validate_words(words + [p.halt()], "flex-v3", instruction_set=ISA)

    def test_existing_timing_interpreter_rejects_candidate_words(self):
        for word in (0x4400, 0x4500, 0x4600, 0x4707, 0x488C, 0x4900, 0x4A00):
            with self.assertRaisesRegex(ValueError, "unsupported or reserved"):
                ProgramMachine([word, 0], profile="flex-v3")

    def test_checksum_firmware_matches_pre_migration_corpus(self):
        digest = hashlib.sha256()
        for algorithm in ("sum8", "crc8_smbus", "crc8_maxim"):
            for length in range(1, 256):
                words = firmware.checksum_program(length, algorithm)
                self.assertEqual(p.validate_words(words, "flex-v3", instruction_set=ISA), words)
                digest.update(algorithm.encode() + b"\0" + length.to_bytes(2, "big"))
                digest.update(b"".join(word.to_bytes(2, "big") for word in words))
        self.assertEqual(digest.hexdigest(), "7e04ab2c2926a801b060d97bd8ff131fccc44e827cb76cb160a7d219968c8f51")

    def test_existing_generator_corpus_is_unchanged(self):
        digest = hashlib.sha256()
        for profile in ("legacy-v1", "flex-v2", "flex-v3"):
            for value in range(256):
                programs = (p.uart_rx_program(128, profile=profile),
                            p.spi_master_program(value, profile=profile),
                            p.spi_target_program(profile=profile),
                            p.i2c_write_program(0x20, value, profile=profile),
                            p.i2c_read_program(0x20, profile=profile),
                            p.breakpoint_swd_program(0x20, profile=profile).words)
                for words in programs:
                    digest.update(profile.encode() + b"\0" + bytes([value]))
                    digest.update(b"".join(word.to_bytes(2, "big") for word in words))
        self.assertEqual(digest.hexdigest(), "a652ea1291eec36e7d36fca64ab3f0503e62eec0c3f509a0c04d4fa31b645b8f")

    def test_generation_uses_captured_assembler_in_fresh_interpreter(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary).resolve()
            captured = output / "sources"
            captured.mkdir()
            copies = {}
            for relative in ("tools/protocol_program.py", "tools/hardware_profile.py",
                             "experiments/hardware_extension/firmware.py"):
                original = ROOT / relative
                target = captured / original.name
                shutil.copyfile(original, target)
                copies[str(original.resolve())] = target
            # A deliberately changed captured source must affect the output;
            # the already-imported live module must not affect generation.
            source = captured / "protocol_program.py"
            source.write_text(source.read_text().replace("return 0x4400 |", "return 0x4401 |", 1))
            cases = output / "cases.json"
            cases.write_text(json.dumps([dict(id="one", length=1, algorithm="sum8")]))
            with patch.object(p, "acc_load", side_effect=AssertionError("live assembler used")):
                generated, evidence = run.firmware_images(copies, cases, output)
            self.assertEqual(generated["instruction_set"], ISA)
            self.assertEqual(generated["images"]["one"][1], 0x4401)
            self.assertEqual(evidence["command"][1], "-I")
            for name, digest in evidence["python_sources"].items():
                self.assertEqual(hashlib.sha256(Path(name).read_bytes()).hexdigest(), digest)


if __name__ == "__main__":
    unittest.main()
