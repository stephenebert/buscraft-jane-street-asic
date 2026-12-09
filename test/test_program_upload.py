"""No-I/O capability checks and the actual production selected-engine upload path."""
import hashlib
import importlib.util
from pathlib import Path
import unittest

from tools.protocol_program import Assembler, Program, acc_load, halt
from tools.program_upload import upload_program

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("upload_test_flex_host", ROOT / "demo/asic-bringup/flex_host.py")
transport = importlib.util.module_from_spec(spec)
spec.loader.exec_module(transport)


class RecordingLink:
    def __init__(self):
        self.commands = []

    def _command(self, engine, operation, byte):
        self.commands.append((engine, operation, byte))
        return 0


class ProgramUploadTests(unittest.TestCase):
    def setUp(self):
        self.link = RecordingLink()
        self.engine = transport.Engine(self.link, 1)

    def candidate(self):
        code = Assembler("flex-v3", instruction_set="byte-ops-v1")
        code.label("entry")
        code.emit(acc_load(0xA5), halt())
        return code.finish()

    def test_candidate_requires_selection_before_any_commands(self):
        with self.assertRaisesRegex(ValueError, "declared target"):
            upload_program(self.engine, self.candidate())
        self.assertEqual(self.link.commands, [])

    def test_candidate_upload_runs_real_engine_replace_and_tags_receipt(self):
        image = self.candidate()
        receipt = upload_program(self.engine, image, hardware_instruction_set="byte-ops-v1")
        # Actual Engine.replace generates STOP, CLEAR, address zero, low/high writes.
        self.assertEqual(self.link.commands,
                         [(1, 3, 0), (1, 3, 2), (1, 0, 0), (1, 1, 0xA5),
                          (1, 2, 0x44), (1, 1, 0), (1, 2, 0)])
        self.assertEqual(receipt["program_instruction_set"], "byte-ops-v1")
        self.assertEqual(receipt["hardware_instruction_set_declared"], "byte-ops-v1")
        self.assertEqual(receipt["transport_receipt"], {"engine": 1, "words_loaded": 2})
        self.assertEqual(receipt["image_sha256"], hashlib.sha256(b"\xa5\x44\0\0").hexdigest())
        self.assertIn("no hardware capability readback", receipt["capability_source"])

    def test_base_images_work_on_either_declared_target(self):
        for selected in ("base-v1", "byte-ops-v1"):
            image = Program([0x40A5, 0], {})
            receipt = upload_program(self.engine, image, hardware_instruction_set=selected)
            self.assertEqual(receipt["program_instruction_set"], "base-v1")
            self.assertEqual(receipt["hardware_instruction_set_declared"], selected)

    def test_mutated_images_labels_and_metadata_are_checked_before_io(self):
        mutations = [lambda p: p.words.__setitem__(0, 0x4501),
                     lambda p: p.words.__setitem__(1, 0x2000),
                     lambda p: p.labels.__setitem__("entry", 2),
                     lambda p: setattr(p, "labels", []),
                     lambda p: setattr(p, "labels", {None: 0}),
                     lambda p: setattr(p, "instruction_set", "base-v1"),
                     lambda p: setattr(p, "instruction_set", "unknown"),
                     lambda p: setattr(p, "instruction_set", True)]
        for mutate in mutations:
            image = self.candidate()
            mutate(image)
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                upload_program(self.engine, image, hardware_instruction_set="byte-ops-v1")
            self.assertEqual(self.link.commands, [])

    def test_invalid_target_declarations_fail_before_io(self):
        for selected in (None, True, [], "unknown"):
            with self.assertRaises(ValueError):
                upload_program(self.engine, self.candidate(), hardware_instruction_set=selected)
        with self.assertRaises(ValueError):
            upload_program(self.engine, self.candidate(), hardware_profile="flex-v2",
                           hardware_instruction_set="byte-ops-v1")
        with self.assertRaises(ValueError):
            upload_program(self.engine, [0x4400, 0], hardware_instruction_set="byte-ops-v1")
        self.engine.hardware_profile = "legacy-v1"
        with self.assertRaisesRegex(ValueError, "transport hardware profile"):
            upload_program(self.engine, Program([0], {}))
        self.assertEqual(self.link.commands, [])

    def test_upload_uses_checked_copy_and_receipt_matches_that_copy(self):
        image = self.candidate()

        class MutatingTransport:
            def replace(self, words):
                self.sent = words
                image.words[0] = 0xFFFF
                image.labels["entry"] = 99
                return {"words_loaded": len(words)}

        target = MutatingTransport()
        receipt = upload_program(target, image, hardware_instruction_set="byte-ops-v1")
        self.assertEqual(target.sent, (0x44A5, 0))
        self.assertEqual(receipt["labels"], {"entry": 0})
        self.assertEqual(receipt["image_sha256"], hashlib.sha256(b"\xa5\x44\0\0").hexdigest())

    def test_bad_transport_receipt_is_not_reported_as_confirmed_upload(self):
        for response in (None, {}, {"words_loaded": True}, {"words_loaded": 0}, {"words_loaded": 2}):
            class IncorrectTransport:
                def replace(self, words): return response
            with self.assertRaisesRegex(RuntimeError, "word count"):
                upload_program(IncorrectTransport(), Program([0], {}))

    def test_terminal_pause_requires_explicit_exception_at_upload(self):
        image = Program([0xD000], {})
        with self.assertRaisesRegex(ValueError, "unwritten"):
            upload_program(self.engine, image)
        self.assertEqual(self.link.commands, [])
        receipt = upload_program(self.engine, image, allow_terminal_pause=True)
        self.assertTrue(receipt["allow_terminal_pause"])


if __name__ == "__main__":
    unittest.main()
