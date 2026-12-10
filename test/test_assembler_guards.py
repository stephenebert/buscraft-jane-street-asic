"""Assembly diagnostics for mistakes that otherwise surface at chip fetch time."""

import unittest

from tools import protocol_program as p
from tools.hardware_profile import PROFILES as HARDWARE_PROFILES


PROFILES = {"legacy-v1": 64, "flex-v2": 128, "flex-v3": 128, "flex-sram-512": 512,
            "flex-quad-512": 512}


class AssemblerGuardTests(unittest.TestCase):
    def assemble(self, words, profile="flex-v3", **options):
        code = p.Assembler(profile)
        code.emit(*words)
        return code.finish(**options).words

    def test_rejected_emit_can_be_retried_without_duplicating_instructions(self):
        code = p.Assembler(p.WIDE, instruction_set=p.WORD_INSTRUCTION_SET)
        code.emit(p.word_clear())
        with self.assertRaisesRegex(ValueError, "instruction must be an integer"):
            code.emit(p.word_add(), 65536)
        self.assertEqual(code.words, [p.word_clear()])
        code.emit(p.word_add(), p.halt())
        self.assertEqual(code.finish().words, [p.word_clear(), p.word_add(), p.halt()])

    def test_missing_profile_identifies_hardware_for_the_selected_isa(self):
        for instruction_set, compatible in (
            (p.BYTE_INSTRUCTION_SET, ("flex-v3", "flex-sram-512", p.QUAD, p.WIDE)),
            (p.EDGE_INSTRUCTION_SET, ("flex-v3", "flex-sram-512", p.QUAD, p.WIDE)),
            (p.SHARED_INSTRUCTION_SET, (p.QUAD, p.WIDE)),
            (p.WORD_INSTRUCTION_SET, (p.WIDE,)),
        ):
            with self.subTest(instruction_set=instruction_set):
                with self.assertRaises(ValueError) as error:
                    p.Assembler(instruction_set=instruction_set)
                for profile in HARDWARE_PROFILES:
                    self.assertEqual(profile in str(error.exception), profile in compatible)
                for profile in compatible:
                    p.Assembler(profile, instruction_set=instruction_set)

    def test_labeled_branch_one_past_image_is_rejected_below_capacity(self):
        for profile in PROFILES:
            for opcode in ("jmp", "loop", "jpin"):
                with self.subTest(profile=profile, opcode=opcode):
                    code = p.Assembler(profile)
                    code.branch(opcode, "end")
                    code.emit(p.halt())
                    code.label("end")
                    with self.assertRaisesRegex(ValueError, "targets unwritten word 2"):
                        code.finish()

    def test_raw_branches_cannot_target_unloaded_words(self):
        for profile in PROFILES:
            capacity = PROFILES[profile]
            for target in (2, capacity - 1):
                words = (p.jump(target, profile), p.loop(target, profile),
                         p.jump_pin(3, 1, target, profile))
                for word in words:
                    with self.subTest(profile=profile, target=target, word=word):
                        with self.assertRaisesRegex(ValueError, "targets unwritten"):
                            self.assemble([word, p.halt()], profile)

    def test_fallthrough_and_both_conditional_paths_are_checked(self):
        cases = ([p.wait(0)], [p.wait_pin(0, 1)],
                 [p.skip_ne(1), p.halt()], [p.jump_pin(0, 1, 0)],
                 [p.count(2), p.loop(0)], [p.pause()])
        for words in cases:
            with self.subTest(words=words):
                with self.assertRaisesRegex(ValueError, "reaches unwritten"):
                    self.assemble(words)

    def test_loaded_resume_continuation_is_checked(self):
        self.assertEqual(self.assemble([p.pause(), p.halt()]), [p.pause(), p.halt()])
        with self.assertRaisesRegex(ValueError, "reaches unwritten word 2"):
            self.assemble([p.pause(), p.wait(0)])
        # PAUSE does not hide a bad continuation behind the host boundary.
        with self.assertRaisesRegex(ValueError, "reaches unwritten word 2"):
            self.assemble([p.pause(), p.wait(0)], allow_terminal_pause=True)

    def test_terminal_pause_exception_is_explicit_and_does_not_wrap_pc(self):
        for profile in PROFILES:
            capacity = PROFILES[profile]
            for size in (1, capacity):
                words = [p.wait(0)] * (size - 1) + [p.pause()]
                with self.subTest(profile=profile, size=size):
                    with self.assertRaisesRegex(ValueError, "reaches unwritten word %d" % size):
                        self.assemble(words, profile)
                    self.assertEqual(self.assemble(words, profile, allow_terminal_pause=True), words)
        with self.assertRaisesRegex(ValueError, "must be boolean"):
            self.assemble([p.pause()], allow_terminal_pause=1)

    def test_legal_loops_trap_and_both_conditional_exits_remain_legal(self):
        for words in ([p.jump(0)], [p.count(2), p.loop(1), p.halt()],
                      [p.jump_pin(2, 1, 0), p.halt()],
                      [p.skip_ne(3), p.halt(), p.trap()],
                      [p.pause(), p.jump(0)], [p.trap()]):
            with self.subTest(words=words):
                self.assertEqual(self.assemble(words), words)

    def test_host_entry_labels_are_checked_but_dead_trailing_data_is_not_flow(self):
        self.assemble([p.halt(), p.wait(0)])
        code = p.Assembler()
        code.emit(p.halt())
        code.label("host_helper")
        code.emit(p.wait(0))
        with self.assertRaisesRegex(ValueError, "reaches unwritten word 2"):
            code.finish()

    def test_reserved_words_rejected_even_when_unreachable(self):
        # Unlisted operand bits, malformed COPY variants and zero COUNT.
        invalid = (0x0002, 0x1010, 0x3080, 0x4101, 0x4200, 0x4400,
                   0x5010, 0x6000, 0x6101, 0x7080, 0x8008, 0x9008,
                   0xA100, 0xB010, 0xC400, 0xD001, 0xF010)
        for word in invalid:
            with self.subTest(word=hex(word)):
                with self.assertRaisesRegex(ValueError, "reserved instruction at word 1"):
                    self.assemble([p.halt(), word])

    def test_legacy_reserved_target_bits_are_valid_only_for_flex(self):
        for word in (0x3040, 0x7040, 0xC200):
            with self.subTest(word=hex(word)):
                words = [word] + [p.halt()] * 64
                # Short legacy image isolates encoding validity from capacity.
                with self.assertRaisesRegex(ValueError, "reserved instruction"):
                    self.assemble([word, p.halt()], "legacy-v1")
                for profile in ("flex-v2", "flex-v3"):
                    self.assertEqual(self.assemble(words, profile), words)

    def test_sram_pin_branches_address_the_last_word(self):
        words = [p.jump_pin(3, 1, 511, "flex-sram-512")] + [p.halt()] * 511
        self.assertEqual(words[0], 0xCFFF)
        self.assertEqual(self.assemble(words, "flex-sram-512"), words)
        with self.assertRaisesRegex(ValueError, "targets unwritten word 511"):
            self.assemble(words[:-1], "flex-sram-512")

    def test_operand_extremes_and_copy_forms_remain_legal(self):
        for word in (0x0000, 0x0001, 0x100F, 0x2FFF, 0x40FF,
                     0x4100, 0x4300, 0x500F, 0x60FF, 0x8007, 0x9007,
                     0xA0FF, 0xB00F, 0xD000, 0xEFFF, 0xF00F):
            with self.subTest(word=hex(word)):
                words = [word, p.halt(), p.halt()]
                self.assertEqual(self.assemble(words), words)


if __name__ == "__main__":
    unittest.main()
