# SPDX-License-Identifier: Apache-2.0
"""Regression controls for reviewed adapter failures, without physical timing claims."""
import hashlib
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'demo/asic-bringup'), str(ROOT/'demo/asic-startup')]
from loader import Loader, LoaderError
from continuous import ContinuousLoader
from flex_host import Link, HostError
from diagnostic_host import Engine
from experiments.identity_host.test_host import Device
from experiments.controller_lifecycle.probe import Transport, controller


class AdapterReviewTests(unittest.TestCase):
    def test_data_is_resampled_after_ack(self):
        samples = iter((0, 1, 0xAB))
        link = Link(lambda value: None, lambda: next(samples), lambda clocks: None)
        self.assertEqual(link._frame(0, 3, 0), 0xAB)
        self.assertTrue(link.valid)

    def test_changed_ack_on_resample_invalidates(self):
        samples = iter((0, 1, 0))
        link = Link(lambda value: None, lambda: next(samples), lambda clocks: None)
        with self.assertRaisesRegex(HostError, 'ACK changed'):
            link._frame(0, 3, 0)
        self.assertFalse(link.valid)

    def test_startup_errors_are_normalized_without_repeated_cleanup(self):
        with self.assertRaisesRegex(LoaderError, 'SDK revision'):
            Loader(None, None, None, board_identity='unit', hardware_profile='flex-v3',
                   design_profile='flex-v3', pin_mapping=(0,1,2,3), writable_mask=1)

    def test_current_default_is_verified_with_explicit_compatibility_escape(self):
        for requested, expected in ((None, 'identity-readback-v1'), ('ack-only', 'ack-only')):
            tt = SimpleNamespace(pins=SimpleNamespace(IN=0, **{
                'uio%d'%i: SimpleNamespace(mode=None,pull=None) for i in range(8)}))
            with patch('loader.prepare', return_value={}), patch.object(Loader, '_ownership'), patch.object(Loader, '_new_link'):
                c = Loader(tt, None, None, board_identity='unit', hardware_profile='flex-v3',
                           design_profile='flex-v3', pin_mapping=(0,1,2,3), writable_mask=1,
                           program_verification=requested)
            self.assertEqual(c.program_verification, expected)

    def test_rejected_arm_can_stop_reload_and_retry_without_peer_reset(self):
        dev = Transport(); c = controller(dev)
        c.replace([0xB004,0x1004,0x3002])
        dev.reject_at = dev.commit_count + 1
        with self.assertRaisesRegex(LoaderError, 'rejected'):
            c.arm()
        self.assertIsNone(c.armed_at)
        self.assertTrue(c.prepared and c._link.valid)
        c.replace([0xB004,0x1004,0x3002]); c.arm()
        self.assertIsNotNone(c.armed_at)
        self.assertTrue(dev.running[1]); self.assertEqual(dev.mem[1], [0x2222])
        self.assertEqual(dev.global_actions, [])

    def test_step_program_fault_preserves_selected_stop_and_peer(self):
        dev = Transport(); c = controller(dev)
        c.error_mask = 0x80
        c._cycle = lambda: setattr(c.tt.uo_out, 'value', 0x80)
        with self.assertRaisesRegex(LoaderError, 'selected STOP'):
            Loader.step(c, 1)
        self.assertTrue(c.prepared and c._link.valid)
        c.stop()
        self.assertTrue(dev.running[1]); self.assertEqual(dev.global_actions, [])

    def test_state_changed_identity_snapshot_keeps_link_recoverable(self):
        c = object.__new__(Loader)
        c.hardware_profile = 'flex-v3'; c.program_verification = 'identity-readback-v1'
        c.engine_index = 0; c.prepared = True; c._clear_verification()
        dev = Device(); dev.valid = True
        original = dev._frame
        def changing(engine, transport, selector):
            if selector == 8:
                dev.flags = 0
            return original(engine, transport, selector)
        dev._frame = changing; dev.engine = lambda i: Engine(dev, i); c._link = dev
        with self.assertRaisesRegex(LoaderError, 'changed during read'):
            c.identify()
        self.assertTrue(c.prepared and dev.valid)
        dev.engine(0).stop()
        self.assertFalse(dev.running)

    def test_hash_receipt_labels_legacy_and_canonical_encodings(self):
        c = controller(Transport()); words = [0x1234, 0x3000]
        receipt = c.replace(words)
        self.assertEqual(receipt['program_encoding'], 'uint16-big-endian')
        self.assertEqual(receipt['image_encoding'], 'uint16-little-endian')
        self.assertEqual(receipt['image_sha256'], hashlib.sha256(bytes.fromhex('34120030')).hexdigest())


if __name__ == '__main__': unittest.main()
