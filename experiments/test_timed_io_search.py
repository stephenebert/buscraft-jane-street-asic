"""Literal and exhaustive checks for the narrowly scoped timing prototype."""

import unittest

import timed_io_search as model


class TimingSearchTests(unittest.TestCase):
    def test_literal_waveform_and_fifo_receipts(self):
        case = model.Case(10, 0, (15, None, None, None, None, None))
        expected_pins = ([5, 5] + [0, 0, 2, 2] + [1, 1, 3, 3]
                         + [0, 0, 2, 2] + [1, 1, 3, 3] + [5] * 10)
        expected = model.contract(case)
        self.assertEqual([cycle.pins for cycle in expected.cycles], expected_pins)
        self.assertEqual(expected.final_registers, (3, 0, 4))
        self.assertTrue(all(cycle.fifo == (15,) for cycle in expected.cycles))
        self.assertTrue(all(cycle.consumed_word is None for cycle in expected.cycles))
        self.assertEqual([cycle.exited for cycle in expected.cycles], [False] * 19 + [True] * 9)
        self.assertEqual(model.execute(model.unrolled_program(), case), expected)

    def test_conditional_pull_has_genuine_counterexample_without_autopull(self):
        case = model.Case(10, 0, (15, None, None, None, None, None))
        program = model.unrolled_program()
        mutated = (model.Instruction("pull", 2, 1),) + program[1:]
        expected, actual = model.execute(program, case), model.execute(mutated, case)
        self.assertEqual(model.first_difference(expected, actual)["tick"], 0)
        self.assertEqual(expected.cycles[0].fifo, (15,))
        self.assertEqual(actual.cycles[0].consumed_word, 15)
        self.assertNotEqual(expected.cycles[2].pins, actual.cycles[2].pins)

    def test_stalled_side_set_and_delays_begin_after_completion(self):
        case = model.Case(0, 32, (None, None, 15, None, None, None))
        expected = model.contract(case)
        actual = model.execute(model.unrolled_program(), case)
        self.assertEqual(actual, expected)
        self.assertEqual([cycle.pins for cycle in actual.cycles[:6]], [5, 5, 5, 5, 1, 1])
        self.assertTrue(actual.cycles[0].tx_stalled)
        self.assertEqual(actual.cycles[2].consumed_word, 15)
        mutated = model.execute(model.unrolled_program(), case, defer_stalled_side=True)
        self.assertEqual(model.first_difference(expected, mutated)["tick"], 0)

    def test_overflow_is_observable(self):
        case = model.Case(10, 0, (0, 15, 0, 15, 0, 15))
        actual = model.execute(model.unrolled_program(), case)
        self.assertEqual(actual, model.contract(case))
        self.assertEqual([cycle.accepted_write for cycle in actual.cycles[:6]],
                         [True, True, True, True, False, False])

    def test_exhaustive_template_minimum_and_independent_oracle(self):
        result = model.search()
        self.assertEqual(result["minimum_in_template"], 4)
        self.assertEqual(result["checked_cases"], 46656)
        self.assertEqual({k: v for k, v in result["candidates_tried_by_length"].items() if k < 4},
                         {0: 1, 1: 36, 2: 216, 3: 5184})
        program = tuple(model.Instruction(**entry) for entry in result["program"])
        self.assertEqual(program, (model.Instruction("pull_ifempty", 2, 1),
                                   model.Instruction("out", 0, 1),
                                   model.Instruction("jmp_x", 1, 1),
                                   model.Instruction("mov_x_y", 2, 1)))
        # The unrolled baseline also has to satisfy the independent contract.
        for case in model.domain():
            self.assertEqual(model.execute(model.unrolled_program(), case), model.contract(case))


if __name__ == "__main__":
    unittest.main()
