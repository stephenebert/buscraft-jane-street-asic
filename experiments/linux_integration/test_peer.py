# SPDX-License-Identifier: Apache-2.0
"""Model/controller contract tests; these do not count as Linux or RTL runs."""
import unittest

from experiments.linux_integration.peer import Controller, Mcp23017


def transact(peer, messages, during=None):
    controller = Controller(messages, 26)
    sda = scl = 1
    for step in range(len(controller.actions) * 26 + 5):
        controller.step(sda, scl)
        if during:
            during(peer, controller, step)
        scl = controller.drive >> 1 & 1
        sda = (controller.drive & 1) & int(not peer.sda_low)
        peer.bus(sda, scl, step * 50000)
        sda = (controller.drive & 1) & int(not peer.sda_low)
        peer.settled(sda, scl)
        if controller.done:
            assert sda == scl == 1
            return controller.read_data, controller.acks
    raise AssertionError("peer transaction did not end")


def write(peer, pointer, values):
    return transact(peer, [dict(addr=32, flags=0, data=[pointer] + values)])


def read(peer, pointer, length):
    return transact(peer, [dict(addr=32, flags=0, data=[pointer]),
                           dict(addr=32, flags=1, len=length)])[0][1]


class PeerTests(unittest.TestCase):
    def test_reset_and_sequential_configuration_over_pins(self):
        peer = Mcp23017()
        self.assertEqual(read(peer, 0, 2), [255, 255])
        self.assertEqual(read(peer, 0x0a, 2), [0, 0])
        write(peer, 0x0a, [8, 8])
        self.assertEqual(read(peer, 0x0a, 2), [8, 8])
        write(peer, 4, [1, 0])
        self.assertEqual(read(peer, 4, 2), [1, 0])
        self.assertFalse(peer.irq_low)
        self.assertEqual(sum(e["kind"] == "register_write" for e in peer.events), 4)

    def test_irq_requires_actual_enable_and_input_direction(self):
        for enabled, input_direction, expected in ((0, 1, 0), (1, 0, 0), (1, 1, 1)):
            peer = Mcp23017()
            write(peer, 0, [255 if input_direction else 254])
            write(peer, 4, [enabled])
            peer.input(1, 1)
            self.assertEqual(int(peer.irq_low), expected)
            self.assertEqual(read(peer, 0x0e, 2), [expected, 0])

    def test_read_effect_is_bank_local_and_readonly_flags_do_not_clear(self):
        peer = Mcp23017()
        write(peer, 4, [1, 0])
        peer.input(1, 100)
        self.assertEqual(read(peer, 0x0e, 2), [1, 0])
        self.assertTrue(peer.irq_low)
        write(peer, 0x0e, [0, 0])
        self.assertTrue(peer.irq_low)
        self.assertEqual(read(peer, 0x11, 1), [0])
        self.assertTrue(peer.irq_low)
        self.assertEqual(read(peer, 0x10, 1), [1])
        self.assertFalse(peer.irq_low)
        self.assertEqual(read(peer, 0x12, 2), [1, 0])

    def test_capture_clear_only_after_terminal_data_fall(self):
        peer = Mcp23017()
        write(peer, 4, [1, 0])
        peer.input(1, 100)
        before_terminal = []
        def observe(target, controller, step):
            if target.mode == "tx" and target.pointer == 0x10:
                before_terminal.append((target.bits, target.irq_low))
        data, _ = transact(peer, [dict(addr=32, flags=0, data=[0x10]),
                                  dict(addr=32, flags=1, len=1)], observe)
        self.assertEqual(data, [[], [1]])
        self.assertTrue(before_terminal)
        self.assertTrue(all(asserted for _, asserted in before_terminal))
        self.assertFalse(peer.irq_low)

    def test_late_pin_event_preserves_transmitted_zero_flags(self):
        peer = Mcp23017()
        write(peer, 4, [1, 0])
        injected = []
        def input_during_b(target, controller, step):
            if target.mode == "tx" and target.pointer == 0x0f and target.bits == 3 and not injected:
                target.input(1, step * 50000)
                injected.append(step)
        data, _ = transact(peer, [dict(addr=32, flags=0, data=[0x0e]),
                                  dict(addr=32, flags=1, len=2)], input_during_b)
        self.assertEqual(len(injected), 1)
        self.assertEqual(data, [[], [0, 0]])
        self.assertTrue(peer.irq_low)
        self.assertEqual(read(peer, 0x10, 2), [1, 0])
        self.assertFalse(peer.irq_low)

    def test_gpio_output_latch_and_polarity_read(self):
        peer = Mcp23017()
        write(peer, 0, [254, 255])
        write(peer, 0x14, [1, 0])
        self.assertEqual(read(peer, 0x12, 2), [1, 0])
        write(peer, 0x12, [0, 0])
        self.assertEqual(read(peer, 0x14, 2), [0, 0])
        write(peer, 0, [255, 255])
        write(peer, 2, [1, 0])
        self.assertEqual(read(peer, 0x12, 2), [1, 0])

    def test_defval_mode_reasserts_while_level_differs(self):
        peer = Mcp23017()
        write(peer, 4, [1, 0])
        write(peer, 8, [1, 0])
        peer.input(1, 100)
        self.assertTrue(peer.irq_low)
        read(peer, 0x12, 2)
        self.assertTrue(peer.irq_low)

    def test_unsupported_modes_and_rpc_wire_shapes_rejected(self):
        for value in (128, 32, 2):
            with self.assertRaises(ValueError):
                Mcp23017().write(0x0a, value, 0)
        for msgs in ([], [dict(addr=33, flags=0, data=[0])],
                     [dict(addr=32, flags=0x10, data=[0])],
                     [dict(addr=32, flags=1, len=0)],
                     [dict(addr=32, flags=0, data=[True])]):
            with self.assertRaises(ValueError):
                Controller(msgs)


if __name__ == "__main__":
    unittest.main()
