# SPDX-License-Identifier: Apache-2.0
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'demo/asic-bringup'))
from diagnostic_host import Engine, IDENTITY, checked_words
from flex_host import HostError, CommandRejected
from tools.diagnostic_upload import upload_verified_program
from tools.protocol_program import Program, Assembler, acc_load, halt


class Device:
    """Host-policy test double; the separate RTL run checks the real protocol."""
    def __init__(self):
        self.calls = []
        self.memory = {}
        self.address = 0
        self.low = 0
        self.word = 0
        self.flags = 0
        self.running = self.paused = False
        self.identity = dict(IDENTITY)
        self.corrupt = None

    def _command(self, engine, operation, byte):
        self.calls.append(('command', engine, operation, byte))
        if operation == 0:
            self.address = byte
        elif operation == 1:
            self.low = byte
        elif operation == 2:
            self.memory[self.address] = (byte << 8) | self.low
            self.address += 1
        elif byte == 0:
            self.running = self.paused = False
        elif byte == 1:
            self.running = True
        elif byte == 2:
            self.memory.clear()
        elif 0x20 <= byte <= 0x25:
            self.word = self.identity[IDENTITY[byte - 0x20][0]]
            self.flags = 3
        elif byte == 0x26:
            self.word = self.memory.get(self.address, 0)
            self.flags = 3 if self.address in self.memory else 2
            if self.corrupt:
                self.word, self.flags = self.corrupt(self.address, self.word, self.flags)
        return 0

    def _frame(self, engine, transport, selector):
        self.calls.append(('read', engine, selector))
        if selector == 1:
            return (32 if self.running else 0) | (4 if self.paused else 0)
        if selector == 10:
            return self.flags << 1
        return ((self.word >> ((selector - 6) * 4)) & 15) << 1


class HostTests(unittest.TestCase):
    def setUp(self):
        self.device = Device()
        self.engine = Engine(self.device, 1)

    def test_upload_checks_all_slots_and_never_starts(self):
        for words in ([0], [0xA55A] * 53, list(range(128))):
            receipt = self.engine.replace_verified(words)
            self.assertEqual(receipt['words_verified'], len(words))
            self.assertEqual(receipt['slots_verified'], 128)
            self.assertEqual(receipt['invalid_tail_verified'], 128 - len(words))
            self.assertFalse(self.device.running)
            self.assertNotIn(('command', 1, 3, 1), self.device.calls)

    def test_all_identity_fields_rejected_before_program_changes(self):
        for name, expected in IDENTITY:
            with self.subTest(field=name):
                dev = Device(); dev.identity[name] = expected ^ 1
                with self.assertRaisesRegex(HostError, 'identity'):
                    Engine(dev, 0).replace_verified([0])
                self.assertFalse(any(c[0] == 'command' and c[2] in (0, 1, 2) for c in dev.calls))
                self.assertNotIn(('command', 0, 3, 2), dev.calls)

    def test_identity_is_not_cached(self):
        self.engine.identify()
        self.device.identity['isa'] = 0
        with self.assertRaises(HostError):self.engine.identify()

    def test_invalid_words_and_address_do_no_io(self):
        for words in ([], [0] * 129, [-1], [65536], [True], (x for x in range(129))):
            with self.assertRaises(ValueError):self.engine.replace_verified(words)
        for address in (-1, 128, True, 1.5):
            with self.assertRaises(ValueError):self.engine.read_instruction(address)
        self.assertEqual(self.device.calls, [])

    def test_generator_consumption_is_bounded(self):
        count = []
        def endless():
            while True:
                count.append(1); yield 0
        with self.assertRaises(ValueError):checked_words(endless())
        self.assertEqual(len(count), 129)

    def test_valid_zero_differs_from_invalid_slot(self):
        self.device.memory[0] = 0
        self.assertEqual(self.engine.read_instruction(0), {'word': 0, 'valid': True})
        self.assertEqual(self.engine.read_instruction(1), {'word': 0, 'valid': False})

    def test_running_and_paused_refused_without_commands(self):
        for paused in (False, True):
            self.device.running = True; self.device.paused = paused
            self.device.calls.clear()
            with self.assertRaisesRegex(CommandRejected, 'already-stopped'):
                self.engine.read_instruction(4)
            self.assertEqual(self.device.calls, [('read', 1, 1)])

    def test_wrong_word_missing_word_and_stale_tail_rejected(self):
        mutations = [lambda a,w,f:(w ^ 1,f) if a == 0 else (w,f),
                     lambda a,w,f:(0,2) if a == 0 else (w,f),
                     lambda a,w,f:(0,3) if a == 127 else (w,f),
                     lambda a,w,f:(3,2) if a == 127 else (w,f)]
        for corrupt in mutations:
            self.device.corrupt = corrupt
            with self.assertRaises(HostError):self.engine.replace_verified([0xAAAA])
            self.assertFalse(self.device.running)

    def test_absent_and_reserved_snapshot_flags_rejected(self):
        for flags in (0, 1, 4, 15):
            self.device.flags = flags
            with self.assertRaisesRegex(HostError, 'absent or malformed'):
                self.engine._diagnostic_snapshot()

    def test_snapshot_invalidation_mid_read_is_detected(self):
        base = self.device._frame
        def interrupted(engine, transport, selector):
            if selector == 8:self.device.flags = 0
            return base(engine, transport, selector)
        self.device._frame = interrupted
        with self.assertRaisesRegex(HostError, 'changed during read'):
            self.engine.identify()

    def test_typed_program_checks_precede_identity_and_upload(self):
        code = Assembler('flex-v3', instruction_set='byte-ops-v1')
        code.emit(acc_load(17), halt()); program = code.finish()
        with self.assertRaises(ValueError):upload_verified_program(self.engine, program)
        self.assertEqual(self.device.calls, [])
        result = upload_verified_program(self.engine, program, hardware_instruction_set='byte-ops-v1')
        self.assertEqual(result['hardware_identity'], dict(IDENTITY))
        self.assertEqual(result['transport_receipt']['words_verified'], 2)

    def test_bad_verification_receipt_is_rejected(self):
        class Bad:
            def replace_verified(self, words):return {'words_loaded': len(words)}
        with self.assertRaisesRegex(RuntimeError, 'complete hardware readback'):
            upload_verified_program(Bad(), Program([0], {}))

    def test_legacy_profile_claim_is_rejected_before_io(self):
        for profile in ('legacy-v1', 'flex-v2', None):
            with self.assertRaisesRegex(ValueError, 'configurable-pin'):
                upload_verified_program(self.engine, Program([0], {}), hardware_profile=profile)
        self.assertEqual(self.device.calls, [])


if __name__ == '__main__':
    unittest.main()
