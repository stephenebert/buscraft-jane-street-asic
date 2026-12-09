# SPDX-License-Identifier: GPL-2.0-only
"""Linux receipt policy at the actual pre-ARM boundary; no physical host claim."""
import copy
import unittest
from experiments.linux_host_bridge import host
from experiments.linux_host_bridge.test_host import Board, Bridge, Clock, Observer

IDENTITY = dict(magic=0xBCF1, loader_abi=0x0100, isa=2, features=31, program_words=128, build_profile=3)


class DiagnosticHostTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.board = Board(self.clock)
        self.bridge, self.observer = Bridge(self.clock), Observer(self.clock)
        self.args = dict(hardware_profile='flex-v3', pin_mapping=[0, 1, 2, 3], writable_mask=4,
                         program_verification='identity-readback-v1')
        for receipt in (self.board.arm, self.board.final):
            receipt.update(self.args, hardware_identity=dict(IDENTITY), words_verified=64,
                           slots_verified=128, invalid_tail_verified=64)
        self.board.arm['status'] = self.board.final['event_status'] = 0x20

    def run_case(self):
        return host.run(self.board, self.bridge, self.observer, self.clock, **self.args)

    def test_verified_receipts_permit_explicit_arm_and_trigger(self):
        self.assertTrue(self.run_case()['fixture_valid'])
        self.assertEqual(self.board.calls, ['describe', 'arm', 'finish'])
        self.assertEqual(len(self.bridge.calls), 1)

    def test_bad_description_prevents_arm_or_bridge_trigger(self):
        mutations = [('program_verification', 'ack-only'), ('hardware_identity', None),
                     ('hardware_identity', dict(IDENTITY, build_profile=2)),
                     ('hardware_identity', dict(IDENTITY, isa=True)),
                     ('hardware_identity', dict(IDENTITY, extra=0)),
                     ('words_verified', 63), ('slots_verified', 127),
                     ('invalid_tail_verified', 0), ('program_word_count', 64.0),
                     ('words_verified', 64.0), ('slots_verified', True)]
        for key, value in mutations:
            with self.subTest(key=key, value=value):
                self.setUp(); self.board.arm[key] = value
                self.assertFalse(self.run_case()['fixture_valid'])
                self.assertEqual(self.board.calls, ['describe'])
                self.assertEqual(self.bridge.calls, [])
        for key in ('program_verification', 'hardware_identity', 'words_verified', 'slots_verified', 'invalid_tail_verified'):
            self.setUp(); del self.board.arm[key]
            self.assertFalse(self.run_case()['fixture_valid'])
            self.assertEqual(self.board.calls, ['describe'])

    def test_changed_arm_receipt_prevents_trigger(self):
        original = self.board.call
        def changed(op, **kwargs):
            result = original(op, **kwargs)
            if op == 'arm': result['slots_verified'] = 0
            return result
        self.board.call = changed
        self.assertFalse(self.run_case()['fixture_valid'])
        self.assertEqual(self.bridge.calls, [])
        self.assertEqual(self.board.calls, ['describe', 'arm', 'close'])

    def test_changed_final_receipt_refuses_success(self):
        self.board.final['hardware_identity']['features'] = 0
        self.assertFalse(self.run_case()['fixture_valid'])

    def test_explicit_legacy_selection_accepts_old_receipts(self):
        clock = Clock(); board = Board(clock)
        self.assertTrue(host.run(board, Bridge(clock), Observer(clock), clock)['fixture_valid'])
        self.args['program_verification'] = 'ack-only'
        self.assertFalse(self.run_case()['fixture_valid'])
        self.assertEqual(self.board.calls, ['describe'])

    def test_invalid_modes_fail_without_board_access(self):
        for mode, profile in [('unknown', 'flex-v3'), ('identity-readback-v1', 'legacy-v1'),
                              ('identity-readback-v1', 'flex-v2')]:
            with self.assertRaises(ValueError):
                host.run(self.board, self.bridge, self.observer, self.clock,
                         program_verification=mode, hardware_profile=profile)
        self.assertEqual(self.board.calls, [])


if __name__ == '__main__': unittest.main()
