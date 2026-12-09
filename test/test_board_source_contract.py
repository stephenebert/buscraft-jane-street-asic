# SPDX-License-Identifier: Apache-2.0
"""Intentional bounded input validation must not hide transport drift."""
from pathlib import Path
import unittest

from experiments.asic_board_loader.test_source_contract import check_flex_hosts, check_routing_hosts

ROOT = Path(__file__).resolve().parents[1]


class BoardSourceContractTest(unittest.TestCase):
    def setUp(self):
        self.board = (ROOT / 'demo/asic-bringup/flex_host.py').read_text()
        self.host = (ROOT / 'experiments/flexibility/host.py').read_text()

    def test_known_validation_variants_share_transport(self):
        self.assertNotEqual(self.board, self.host)
        result = check_flex_hosts(self.board, self.host)
        self.assertTrue(result['shared_flex_host_ast'])
        self.assertNotEqual(*result['reviewed_replace_source_sha256'].values())

    def test_interruption_policy_drift_is_rejected(self):
        broken = self.board.replace('except BaseException:', 'except Exception:')
        self.assertNotEqual(broken, self.board)
        with self.assertRaisesRegex(ValueError, 'transport or interface'):
            check_flex_hosts(broken, self.host)

    def test_validation_behavior_drift_is_rejected(self):
        broken = self.board.replace('if len(bounded) == 128:', 'if len(bounded) == 129:')
        self.assertNotEqual(broken, self.board)
        with self.assertRaisesRegex(ValueError, 'Unreviewed Engine.replace'):
            check_flex_hosts(broken, self.host)

    def test_replace_decorators_are_rejected(self):
        for variant in ('board', 'host'):
            for decorator in ('staticmethod', 'classmethod'):
                with self.subTest(variant=variant, decorator=decorator):
                    source = self.board if variant == 'board' else self.host
                    broken = source.replace('    def replace(self, words):',
                                            '    @' + decorator + '\n    def replace(self, words):')
                    self.assertNotEqual(broken, source)
                    board = broken if variant == 'board' else self.board
                    host = broken if variant == 'host' else self.host
                    with self.assertRaisesRegex(ValueError, 'Unreviewed Engine.replace'):
                        check_flex_hosts(board, host)

    def test_missing_engine_or_method_is_rejected(self):
        for old, new in (('class Engine:', 'class MissingEngine:'),
                         ('def replace(self, words):', 'def missing_replace(self, words):')):
            with self.subTest(declaration=old), self.assertRaisesRegex(ValueError, 'Expected one'):
                check_flex_hosts(self.board.replace(old, new), self.host)

    def test_known_routing_variants_and_drift(self):
        board = (ROOT / 'demo/asic-bringup/routing_host.py').read_text()
        host = (ROOT / 'experiments/pin_routing/host.py').read_text()
        self.assertNotEqual(board, host)
        result = check_routing_hosts(board, host)
        self.assertEqual(set(result['reviewed_routing_source_sha256']), {'board', 'host'})
        for original, changed in (('0x14', '0x15'), ('len(bounded) == 4', 'len(bounded) == 5')):
            with self.subTest(change=original), self.assertRaisesRegex(ValueError, 'Unreviewed routing'):
                check_routing_hosts(board.replace(original, changed), host)
