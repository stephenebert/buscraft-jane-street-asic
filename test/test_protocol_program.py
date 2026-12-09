"""Firmware capacity and argument contracts; wire behavior is tested in cocotb."""

import hashlib
import unittest

from tools.protocol_program import (
    Assembler, breakpoint_swd_program, i2c_read_program, i2c_write_program,
    reverse_byte, spi_master_program, spi_target_program, uart_rx_program,
)


class ProtocolProgramTests(unittest.TestCase):
    def test_supported_programs_fit_and_have_valid_entry_points(self):
        programs = [
            uart_rx_program(6), uart_rx_program(4097, watchdog=4095),
            spi_master_program(0, 6), spi_master_program(255, 4097, watchdog=4095),
            spi_target_program(), i2c_write_program(0, 0, 4),
            i2c_write_program(127, 255, 4096, watchdog=4095),
            i2c_read_program(0, 4), i2c_read_program(127, 4096, watchdog=4095),
        ]
        for address in (0, 0x44, 127):
            for count in (1, 28):
                image = breakpoint_swd_program(address, count)
                programs.append(image.words)
                for name in ("bootstrap", "monitor", "park", "swd_tx", "swd_rx",
                             "swd_release", "release_hold"):
                    self.assertTrue(0 <= image.labels[name] < len(image.words))
        self.assertTrue(all(1 <= len(words) <= 64 for words in programs))

    def test_default_controller_image_bytes_unchanged(self):
        cases = ((spi_master_program(0xA5), 'b833948ee63126326e16f26197b8487160e52440e0942f96df7ba2559009573f'),
                 (i2c_write_program(0x50, 0xA5), 'e62fe3f8da03e441b1526eabb44d16d090b2359a544b2eeb8b54c84693856413'),
                 (i2c_read_program(0x50), 'baf8ac5ff959433d23f722d436577874e06cc0c1a93979d1f30d84f54705f34b'))
        for words, expected in cases:
            self.assertEqual(hashlib.sha256(b''.join(w.to_bytes(2, 'little') for w in words)).hexdigest(), expected)

    def test_controller_watchdog_rejects_insufficient_transaction_budget(self):
        for profile in ('legacy-v1', 'flex-v2', 'flex-v3'):
            spi_master_program(0xA5, 3839, profile=profile)
            for half in (3840, 4097):
                with self.assertRaisesRegex(ValueError, 'watchdog >='):
                    spi_master_program(0xA5, half, profile=profile)
            spi_master_program(0xA5, 4097, watchdog=274, profile=profile)
            for build in (lambda h, **kw: i2c_read_program(0x50, h, **kw),
                          lambda h, **kw: i2c_write_program(0x50, 0xA5, h, **kw)):
                build(1627, profile=profile)
                for half in (1628, 1700, 4096):
                    with self.assertRaisesRegex(ValueError, 'watchdog >='):
                        build(half, profile=profile)
                build(4096, watchdog=642, profile=profile)
        for call in (lambda: spi_master_program(0, watchdog=1),
                     lambda: i2c_read_program(0, watchdog=1),
                     lambda: i2c_write_program(0, 0, watchdog=1)):
            with self.assertRaisesRegex(ValueError, '256 host-readback clocks'):
                call()

    def test_reject_invalid_protocol_parameters(self):
        calls = [
            lambda: uart_rx_program(5), lambda: uart_rx_program(4098),
            lambda: uart_rx_program(174, pin=4), lambda: uart_rx_program(174, watchdog=0),
            lambda: spi_master_program(256), lambda: spi_master_program(True),
            lambda: spi_master_program(0, 5), lambda: spi_target_program(watchdog=4096),
            lambda: i2c_write_program(-1, 0), lambda: i2c_write_program(128, 0),
            lambda: i2c_write_program(1, -1), lambda: i2c_write_program(1, 0, 3),
            lambda: i2c_read_program(1, 4097), lambda: i2c_read_program(1.0),
            lambda: breakpoint_swd_program(1, 0), lambda: breakpoint_swd_program(1, 29),
            lambda: breakpoint_swd_program(1, True),
        ]
        for call in calls:
            with self.assertRaises(ValueError):
                call()

    def test_label_and_capacity_errors_cannot_silently_wrap(self):
        p = Assembler()
        p.branch("jmp", "missing")
        with self.assertRaises(ValueError):
            p.finish()
        p = Assembler()
        p.emit(*([0] * 65))
        with self.assertRaises(ValueError):
            p.finish()
        p = Assembler()
        p.branch("jmp", "past_end")
        p.emit(*([0] * 63))
        p.label("past_end")
        with self.assertRaises(ValueError):
            p.finish()

    def test_byte_reversal_preserves_every_byte(self):
        for value in range(256):
            reversed_value = reverse_byte(value)
            self.assertEqual([(reversed_value >> bit) & 1 for bit in range(8)],
                             [(value >> bit) & 1 for bit in range(7, -1, -1)])


if __name__ == "__main__":
    unittest.main()
