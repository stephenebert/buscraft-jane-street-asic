# SPDX-License-Identifier: Apache-2.0
"""Named pin reads sample the physical bus and consume one modeled board access."""
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]


class SDKPinReadTests(unittest.TestCase):
    def test_socket_facades_resolve_each_pin_in_one_sample(self):
        # The manual facade wraps whole-port reads in a microcotb LogicArray.
        # Only its integer conversion is needed to exercise this SDK boundary.
        logic_array = SimpleNamespace(_from_handle=lambda bits: int(bits, 2))
        module = SimpleNamespace(LogicArray=logic_array)
        with patch.dict(sys.modules, {"microcotb.types.logic_array": module}):
            for fixture in ("asic_board_loader", "micropython_controller"):
                board_class = runpy.run_path(str(ROOT / "experiments" / fixture / "facade.py"))["Board"]
                remote = Mock()
                board = board_class(remote)
                for i in range(8):
                    with self.subTest(fixture=fixture, pin=i):
                        # ASIC drives bits 2, 3, 6 and 7. The external and ASIC
                        # data bytes disagree on every bit, giving resolved 0x55.
                        remote.call.return_value = dict(uio_in=0x99, uio_out=0x66, uio_oe=0xcc)
                        remote.call.reset_mock()
                        self.assertEqual(getattr(board.pins, "uio%d" % i)(), (0x55 >> i) & 1)
                        remote.call.assert_called_once_with("checkpoint")

                        remote.call.return_value = 0xaa
                        remote.call.reset_mock()
                        self.assertEqual(getattr(board.pins, "ui_in%d" % i)(), (0xaa >> i) & 1)
                        remote.call.assert_called_once_with("read", name="ui_in")

    def test_identity_bridge_releases_pins_to_its_fixed_low_inputs(self):
        with patch.object(sys, "path", [str(ROOT / "demo/asic-bringup"),
                                         str(ROOT / "demo/asic-startup"), *sys.path]):
            from experiments.identity_adapters import client
        board = client.Board()
        with patch.object(client, "rpc", return_value=(0, 0x66, 0xcc)) as rpc:
            board.ui_in.value = 0xbb
            for i in range(8):
                with self.subTest(pin=i):
                    rpc.reset_mock()
                    self.assertEqual(getattr(board.pins, "uio%d" % i)(), (0x44 >> i) & 1)
                    rpc.assert_called_once_with(2)
                    self.assertEqual(getattr(board.pins, "ui_in%d" % i)(), (0xbb >> i) & 1)
                    rpc.assert_called_once_with(2)
