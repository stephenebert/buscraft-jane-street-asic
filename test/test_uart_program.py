"""Generator boundary tests, runnable without an HDL simulator."""

import unittest

from tools.uart_program import uart_program


class ProgramTests(unittest.TestCase):
    @staticmethod
    def output_trace(words):
        """Execute only the TX program's ordinary instructions at retirement edges.

        This measures the emitted frame timing, rather than comparing an
        expected instruction encoding with its generator.
        """
        pc, time, tx, counter, pins, enables = 0, 0, 0, 0, 1, 0
        events = []
        for _ in range(1000):
            word = words[pc]
            pc += 1
            op, arg = word >> 12, word & 0xFFF
            if op == 0:
                enables = 0
            elif op == 1:
                pins = arg
            elif op == 2:
                time += arg
            elif op == 4:
                tx = arg
            elif op == 5:
                pins = (pins & ~1) | (tx & 1)
                tx >>= 1
            elif op == 6:
                counter = arg
            elif op == 7:
                counter -= 1
                if counter:
                    pc = arg
            elif op == 11:
                enables = arg
            else:
                raise AssertionError("Unexpected UART instruction")
            if op in (0, 1, 5, 11):
                events.append((time, pins & 1, enables & 1, op))
            if op == 0:
                return events
            time += 1
        raise AssertionError("UART program did not halt")

    def test_serial_values_and_bit_spacing(self):
        for period in (3, 17, 174, 4097):
            payload = [0x00, 0xFF, 0xA5, 0x81, 0x7E, 0x33]
            events = self.output_trace(uart_program(payload, period))
            self.assertEqual(events[0][1:3], (1, 1))
            frames = [event for event in events if event[3] in (1, 5)]
            for index, value in enumerate(payload):
                frame = frames[index * 10:(index + 1) * 10]
                self.assertEqual([event[1] for event in frame],
                                 [0] + [(value >> bit) & 1 for bit in range(8)] + [1])
                self.assertTrue(all(event[2] == 1 for event in frame))
                self.assertEqual([b[0] - a[0] for a, b in zip(frame, frame[1:])],
                                 [period] * 9)
                if index:
                    self.assertEqual(frame[0][0] - frames[index * 10 - 1][0], period + 2)
            self.assertEqual(events[-1][2], 0)
            self.assertEqual(events[-1][0] - frames[-1][0], period)

    def test_exact_minimum_frame(self):
        self.assertEqual(uart_program([0xA5], 3), [
            0xB001, 0x40A5, 0x6008, 0x1000, 0x2001, 0x5000,
            0x2000, 0x7005, 0x1001, 0x2001, 0x0000])

    def test_largest_program_and_wait(self):
        words = uart_program(range(6), 4097)
        self.assertEqual(len(words), 56)
        self.assertEqual(words[-1], 0)
        for frame in range(6):
            self.assertEqual(words[frame * 9 + 4], 0x2FFF)
            self.assertEqual(words[frame * 9 + 6], 0x2FFE)
            self.assertEqual(words[frame * 9 + 7], 0x7000 | (frame * 9 + 5))

    def test_rejected_payloads_and_periods(self):
        for data in (None, 1, [], range(7), [-1], [256], [1.5], [True]):
            with self.subTest(data=data), self.assertRaises(ValueError):
                uart_program(data, 3)
        for period in (0, 2, 4098, 3.5, True):
            with self.subTest(period=period), self.assertRaises(ValueError):
                uart_program([0], period)


if __name__ == "__main__":
    unittest.main()
