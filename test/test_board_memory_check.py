# SPDX-License-Identifier: Apache-2.0
"""The memory probe must reject missing observations and stay clear of hardware."""
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'demo/asic-bringup'), str(ROOT / 'demo/asic-startup')]
spec = importlib.util.spec_from_file_location('board_memory_check', ROOT / 'demo/asic-bringup/memory_check.py')
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class Heap:
    def mem_alloc(self):
        return 10000

    def mem_free(self):
        return 20000

    def collect(self):
        pass


class BoardMemoryCheckTests(unittest.TestCase):
    def test_requires_idle_confirmation_and_real_heap_counters(self):
        for value in (False, 1, 'yes', None):
            with self.assertRaises(ValueError):
                probe.check(quiescent=value)
        with patch.object(probe, 'gc', object()):
            with self.assertRaisesRegex(RuntimeError, 'heap counters'):
                probe.check(quiescent=True)

    def test_rejects_invalid_reserve_before_import_or_allocation(self):
        with patch.object(probe, 'gc', Heap()), patch.object(probe, '_import_module') as load:
            for value in (True, '2048', -1, 65537, 1.5):
                with self.assertRaises(ValueError):
                    probe.check(quiescent=True, reserve_bytes=value)
            load.assert_not_called()

    def test_unknown_free_heap_is_not_a_measurement(self):
        heap = Heap()
        heap.mem_free = lambda: -1
        with patch.object(probe, 'gc', heap):
            with self.assertRaisesRegex(RuntimeError, 'byte counts'):
                probe.snapshot('unknown', quiescent=True)

    def test_does_not_import_sdk_or_machine_or_construct_controller(self):
        import continuous
        import loader
        imported = []
        original_import = probe._import_module

        def record(name):
            self.assertFalse(name.startswith(('machine', 'ttboard')))
            imported.append(name)
            return original_import(name)

        with patch.object(probe, 'gc', Heap()), patch.object(probe, '_import_module', record), \
                patch.object(continuous.ContinuousLoader, '__init__', side_effect=AssertionError('hardware constructor')), \
                patch.object(loader.Loader, '__init__', side_effect=AssertionError('hardware constructor')):
            result = probe.check(quiescent=True, reserve_bytes=2048)
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['reserve_obtained'], 2048)
        self.assertFalse(result['board_qualification'])
        self.assertFalse(result['rp2_port_observed'])
        self.assertTrue(set(probe.MODULES).issubset(imported))

    def test_allocation_failure_is_a_failed_observation(self):
        with patch.object(probe, 'gc', Heap()), patch.object(probe, '_reserve', side_effect=MemoryError('deliberate')):
            result = probe.check(quiescent=True, reserve_bytes=2048)
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(result['failed_stage'], 'contiguous_reserve')
        self.assertEqual(result['error_type'], 'MemoryError')
        self.assertNotIn('reserve_obtained', result)

    def test_import_failure_cannot_report_completion(self):
        with patch.object(probe, 'gc', Heap()), patch.object(probe, '_import_module', side_effect=ImportError('missing source')):
            result = probe.check(quiescent=True)
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(result['failed_stage'], 'startup')

    def test_identity_declarations_are_validated_not_treated_as_proof(self):
        with patch.object(probe, 'gc', Heap()):
            for args in ({'board_identity': True}, {'sdk_revision': ''}, {'firmware_sha256': 'abc'}):
                with self.assertRaises(ValueError):
                    probe.check(quiescent=True, **args)
            result = probe.check(quiescent=True, board_identity='declared ETR',
                                 sdk_revision='declared revision', firmware_sha256='a' * 64)
        self.assertFalse(result['board_qualification'])
        self.assertEqual(result['declared_board_identity'], 'declared ETR')


if __name__ == '__main__':
    unittest.main()
