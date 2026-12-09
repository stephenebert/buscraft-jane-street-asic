"""Firmware capacity and argument contracts; wire behavior is tested in cocotb."""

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
