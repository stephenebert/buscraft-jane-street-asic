# SPDX-License-Identifier: Apache-2.0
"""Board facade policy tests; actual pin RTL exercise lives in identity_adapters."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'demo/asic-bringup'), str(ROOT/'demo/asic-startup')]
from loader import Loader, LoaderError
from continuous import ContinuousLoader
from diagnostic_host import Engine, IDENTITY
from experiments.identity_host.test_host import Device


class ControllerDiagnosticTests(unittest.TestCase):
    def controller(self, cls=Loader):
        c = object.__new__(cls)
        c.hardware_profile = 'flex-v3'; c.program_verification = 'identity-readback-v1'
        c.engine_index = 0; c.board_identity = 'simulated'; c.commands = 0
        c._clear_verification(); c.prepared = True
        c.pin_mapping = (0, 1, 2, 3); c.writable_mask = 15
        c._routing_receipt = lambda: dict(pin_mapping=[0, 1, 2, 3], writable_mask=15)
        self.dev = Device(); self.dev.valid = True
        self.dev.engine = lambda i: Engine(self.dev, i)
        c._link = self.dev
        c._ownership = lambda: None
        c.tt = SimpleNamespace(uio_oe_pico=SimpleNamespace(value=0), uo_out=SimpleNamespace(value=0))
        return c

    def test_invalid_modes_and_profiles_refuse_before_board_io(self):
        for mode, profile in [('bad', 'flex-v3'), ('identity-readback-v1', 'flex-v2'),
                              ('identity-readback-v1', 'legacy-v1')]:
            with self.assertRaises(LoaderError):
                Loader(None, None, None, board_identity='declared', hardware_profile=profile,
                       design_profile=profile, program_verification=mode)

    def test_upload_verified_and_start_gate_use_real_portable_engine(self):
        c = self.controller()
        with self.assertRaisesRegex(LoaderError, 'readback'): c.start()
        self.assertEqual(self.dev.calls, [])
        receipt = c.replace_verified([0x3000])
        self.assertEqual(receipt['hardware_identity'], dict(IDENTITY))
        self.assertEqual(receipt['invalid_tail_verified'], 127)
        self.assertFalse(self.dev.running)
        c.start(); self.assertTrue(self.dev.running)

    def test_low_level_memory_write_and_selection_clear_authorization(self):
        for action in (lambda c: c._command(1, 3),
                       lambda c: c._command(3, 2),
                       lambda c: c.select_engine(1, pin_mapping=(4, 5, 6, 7), writable_mask=15)):
            c = self.controller(); c.replace([0x3000]); action(c)
            with self.assertRaisesRegex(LoaderError, 'readback'): c.start()
            self.assertFalse(self.dev.running)

    def test_corruption_invalidates_and_never_starts(self):
        c = self.controller(); self.dev.corrupt = lambda a,w,f:(w ^ 1, f) if a == 0 else (w, f)
        with self.assertRaisesRegex(LoaderError, 'readback differs'): c.replace([0x3000])
        self.assertFalse(c.prepared); self.assertFalse(self.dev.valid)
        self.assertIsNone(c._verification); self.assertEqual(c.tt.uio_oe_pico.value, 0)
        with self.assertRaisesRegex(LoaderError, 'readback'): c.start()
        self.assertFalse(self.dev.running)

    def test_legacy_mode_requires_explicit_restart_to_enable_diagnostics(self):
        c = self.controller(); c.program_verification = 'ack-only'
        for action in (c.identify, lambda: c.read_instruction(0), lambda: c.replace_verified([0])):
            with self.assertRaisesRegex(LoaderError, 'at startup'): action()
        self.assertEqual(self.dev.calls, [])

    def test_continuous_arm_rejects_unverified_image_before_io(self):
        c = self.controller(ContinuousLoader)
        c._clock_identity = lambda: {}; c.armed_at = None; c.finished = False
        c.image = {'program_word_count': 1}; c.clock_profile = 'default-20mhz'
        with self.assertRaisesRegex(LoaderError, 'readback'): c.arm()
        self.assertEqual(self.dev.calls, [])


if __name__ == '__main__': unittest.main()
