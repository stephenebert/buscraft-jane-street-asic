# SPDX-License-Identifier: Apache-2.0
"""Engineering checks of emitted instruction timing, not a measured RTL run.

Set TEMPO_SOURCE_ROOT to the retained pinned protocol_emulator directory.
The tiny interpreter covers only the nonblocking instructions emitted after
recognition and by UART. It does not model pin synchronization, host loading,
protocol recognition, concurrent execution or the public-wire experiment.
"""
import bisect
import os
from pathlib import Path
import unittest

from experiments.short_pulse_comparison import tempo_program as candidate


def instruction_trace(words, ticks, pc=0):
    """Independent integer-tick interpretation of the needed upstream ISA."""
    t = x = y = shift = pins = dirs = 0
    trace = []
    while t < ticks:
        word = words[pc]
        opcode, arg, operand, delay = word >> 20, (word >> 16) & 15, (word >> 8) & 255, word & 255
        next_pc = (pc + 1) % 64
        if opcode == 0:
            pass
        elif opcode == 1:
            if arg == 0:
                pins = operand
            elif arg == 1:
                dirs = operand
            elif arg == 2:
                x = operand
            elif arg == 3:
                y = operand
            elif arg == 4:
                shift = operand
            elif arg == 5:
                pins |= operand
            elif arg == 6:
                pins &= ~operand & 255
            else:
                raise AssertionError("unmodeled SET argument")
        elif opcode == 2 and arg == 3:
            pins = (pins & ~8) | ((shift & 1) << 3)
            shift >>= 1
        elif opcode == 4:
            if arg == 0:
                next_pc = operand
            elif arg == 1:
                if x:
                    x -= 1
                    next_pc = operand
            elif arg == 2:
                if y:
                    y -= 1
                    next_pc = operand
            else:
                raise AssertionError("unmodeled JMP argument")
        else:
            raise AssertionError("unmodeled opcode")
        trace.append((t, pins, dirs))
        t += 1 + delay
        pc = next_pc
    return trace


class TempoProgramTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source_root = Path(os.environ.get("TEMPO_SOURCE_ROOT", str(candidate.DEFAULT_SOURCE)))

    def test_frozen_parameter_images_and_pulse_intervals(self):
        for delay, width in ((10, 1500), (10, 1800), (1300, 1800), (.04, .04), (2000, 2000)):
            with self.subTest(delay=delay, width=width):
                result = candidate.firmware(delay, width, self.source_root)
                for index, engine in enumerate(result["engines"]):
                    self.assertEqual(index, engine["engine"])
                    self.assertLessEqual(len(engine["words"]), 64)
                    self.assertTrue(all(0 <= word < 1 << 24 for word in engine["words"]))
                trigger = result["engines"][1]
                end = result["timing"]["delay_ticks"] + result["timing"]["pulse_width_ticks"] + 2
                trace = instruction_trace(trigger["words"], end, trigger["labels"]["pulse_delay"])
                high = next(t for t, pins, _ in trace if pins & 2)
                low = next(t for t, pins, _ in trace if t > high and not pins & 2)
                self.assertEqual(high * 40000, int(float(delay) * 1_000_000))
                self.assertEqual((low - high) * 40000, int(float(width) * 1_000_000))

    def test_uart_two_complete_packets_exact_bit_cells(self):
        result = candidate.firmware(10, 1500, self.source_root)
        uart = result["engines"][0]
        trace = instruction_trace(uart["words"], 36000)
        times = [entry[0] for entry in trace]

        def pin_at(t):
            _, pins, dirs = trace[bisect.bisect_right(times, t) - 1]
            return ((pins >> 3) & 1) if dirs & 8 else 1

        origin = next(t for t, pins, dirs in trace if dirs & 8 and not pins & 8)
        expected = []
        for byte in candidate.UART_PAYLOAD * 2:
            expected.extend([0] + [(byte >> bit) & 1 for bit in range(8)] + [1])
        self.assertEqual(len(expected), 220)
        for bit_index, value in enumerate(expected):
            self.assertEqual(pin_at(origin + 160*bit_index + 80), value, bit_index)
        end = origin + len(expected)*160
        previous = 1
        for t, pins, dirs in trace:
            value = ((pins >> 3) & 1) if dirs & 8 else 1
            if origin <= t < end and value != previous:
                self.assertEqual((t-origin) % 160, 0)
            previous = value
        self.assertEqual(uart["ownership_mask"], 8)
        self.assertEqual(dict(uart["register_writes"])[10], 1)

    def test_invalid_timing_rejected_before_assembly(self):
        for value in (True, 0, -.04, .05, 2000.04, "nan", "inf", "not-a-number"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    candidate.firmware(value, 1500, self.source_root)


if __name__ == "__main__":
    unittest.main()
