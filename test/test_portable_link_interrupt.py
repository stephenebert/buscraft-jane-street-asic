# SPDX-License-Identifier: Apache-2.0
"""Interrupted portable transports cannot be reused at an uncertain frame position."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'demo/asic-bringup'))
from flex_host import Link as BoardLink
from routing_host import Link as BoardRoutingLink
from experiments.flexibility.host import Link as ExperimentLink
from experiments.pin_routing.host import Link as ExperimentRoutingLink

LINKS = (BoardLink, BoardRoutingLink, ExperimentLink, ExperimentRoutingLink)


class Pins:
    """Complete ACKs immediately; inject interruption after a callback's effect."""
    def __init__(self, fail_at=None, error=None):
        self.fail_at, self.error = fail_at, error
        self.calls = []
        self.request = self.status = 0

    def record(self, name, value=None):
        self.calls.append((name, value))
        if len(self.calls) == self.fail_at:
            raise self.error

    def read(self):
        self.record('read')
        return self.request | self.status

    def write(self, value):
        self.request = value & 1
        self.record('write', value)

    def advance(self, clocks):
        self.record('advance', clocks)

    def link(self, cls):
        return cls(self.write, self.read, self.advance)


class PortableLinkInterruptTests(unittest.TestCase):
    def test_snapshot_checks_the_low_nibble_before_selecting_the_high_nibble(self):
        for cls in LINKS:
            for rejected in (False, True):
                with self.subTest(link=cls.__module__, rejected=rejected):
                    link = Pins().link(cls)
                    frame = link._frame
                    def snapshot_response(engine, transport, nibble):
                        raw = frame(engine, transport, nibble)
                        if transport == 3 and nibble == 0:
                            return raw | (5 << 1) | (128 if rejected else 0)
                        if transport == 2:
                            return raw | (10 << 1)
                        return raw
                    link._frame = snapshot_response
                    if rejected:
                        with self.assertRaisesRegex(RuntimeError, 'snapshot read rejected'):
                            link.engine(1).snapshot()
                        self.assertEqual(link.commands, 1)
                    else:
                        self.assertEqual(link.engine(1).snapshot(), 0xa5)
                    self.assertTrue(link.valid)

    def test_interrupted_frame_invalidates_and_preserves_original_exception(self):
        # A successful frame uses read/write/advance/write/advance/read. Cover
        # before and after the request toggle, including the final ACK sample.
        for cls in LINKS:
            for kind in (KeyboardInterrupt, SystemExit, OSError):
                for position in range(1, 7):
                    with self.subTest(link=cls.__module__, kind=kind.__name__, position=position):
                        error = kind('callback interrupted')
                        pins = Pins(position, error)
                        link = pins.link(cls)
                        with self.assertRaises(kind) as caught:
                            link.engine(0).status()
                        self.assertIs(caught.exception, error)
                        self.assertFalse(link.valid)
                        self.assertEqual(link.frames, 0)
                        before = list(pins.calls)
                        with self.assertRaisesRegex(RuntimeError, 'link invalid'):
                            link.engine(1).status()
                        self.assertEqual(pins.calls, before)

    def test_interruption_after_complete_first_frame_invalidates_whole_command(self):
        for cls in LINKS:
            for kind in (KeyboardInterrupt, SystemExit):
                with self.subTest(link=cls.__module__, kind=kind.__name__):
                    error = kind('high-nibble callback interrupted')
                    pins = Pins(10, error)
                    link = pins.link(cls)
                    with self.assertRaises(kind) as caught:
                        link.engine(0).start()
                    self.assertIs(caught.exception, error)
                    self.assertEqual(link.frames, 1)
                    self.assertEqual(link.commands, 0)
                    self.assertFalse(link.valid)
                    before = list(pins.calls)
                    with self.assertRaisesRegex(RuntimeError, 'link invalid'):
                        link.engine(1).stop()
                    self.assertEqual(pins.calls, before)

    def test_invalid_argument_keeps_untouched_link_usable(self):
        for cls in LINKS:
            with self.subTest(link=cls.__module__):
                pins = Pins()
                link = pins.link(cls)
                with self.assertRaises(ValueError):
                    link.engine(0).set_tx(256)
                self.assertTrue(link.valid)
                self.assertEqual(pins.calls, [])
                self.assertFalse(link.engine(0).status()['running'])

    def test_completed_command_rejection_allows_selected_stop(self):
        for cls in LINKS:
            with self.subTest(link=cls.__module__):
                pins = Pins()
                link = pins.link(cls)
                pins.status = 128
                with self.assertRaisesRegex(RuntimeError, 'rejected command'):
                    link.engine(0).start()
                self.assertTrue(link.valid)
                self.assertEqual(link.frames, 3)
                self.assertEqual(link.commands, 1)
                pins.status = 0
                link.engine(0).stop()
                self.assertTrue(link.valid)
                self.assertEqual(link.commands, 2)


if __name__ == '__main__':
    unittest.main()
