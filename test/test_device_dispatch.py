"""Dispatch equivalence, encoded CPU timing and malformed-image controls."""

import random
import unittest

from experiments.device_dispatch import (
    ANDI, BEQ, BNE, CMPI, JMP, LOAD_HI, LOAD_LO, CpuDispatcher, RuleDispatcher,
    branch, compile_rules, decode_rule, encode_context, encode_rule, profile_program, select,
)


def complete(dispatcher, context):
    dispatcher.submit(context)
    for _ in range(128):
        dispatcher.step()
        if dispatcher.ready:
            return dispatcher.bundle, dispatcher.accept, dispatcher.cycles
    raise AssertionError("Dispatch did not terminate")


class DeviceDispatchTests(unittest.TestCase):
    def test_context_layout_and_rule_priority(self):
        context = encode_context(2, 0xa5, 0xdead, True)
        self.assertEqual(context, 2 | 0xa5 << 3 | 0xdead << 11 | 1 << 27)
        rules = [encode_rule(7, 2, 4, True, False),
                 encode_rule(7, 2, 5, True), encode_rule(0, 0, 6, False)]
        dispatcher = RuleDispatcher(rules)
        dispatcher.submit(context)
        self.assertFalse(dispatcher.ready)
        self.assertEqual(dispatcher.cycles, 0)
        dispatcher.step()
        self.assertEqual((dispatcher.bundle, dispatcher.accept, dispatcher.cycles), (5, True, 1))
        self.assertEqual(complete(dispatcher, encode_context(1)), (6, False, 1))
        self.assertEqual(complete(RuleDispatcher([]), context), (0, False, 1))

    def test_cpu_fetches_immediates_on_separate_cycles(self):
        words = [LOAD_LO, ANDI, 0x00ff, CMPI, 0x00a5,
                 branch(BNE, 7), select(3, True), select()]
        cpu = CpuDispatcher(words)
        cpu.submit(0x12a5)
        expected = [(1, 0x12a5, False), (2, 0x12a5, False), (3, 0xa5, False),
                    (4, 0xa5, False), (5, 0xa5, False), (6, 0xa5, False),
                    (7, 0xa5, True)]
        for cycles, accumulator, ready in expected:
            cpu.step()
            self.assertEqual((cpu.cycles, cpu.accumulator, cpu.ready), (cycles, accumulator, ready))
        self.assertEqual((cpu.bundle, cpu.accept), (3, True))
        self.assertEqual(complete(cpu, 0x12a4), (0, False, 7))

    def test_cpu_high_context_zero_flag_beq_and_jmp(self):
        words = [LOAD_HI, branch(BEQ, 4), branch(JMP, 5), select(),
                 select(1, True), select(2, False)]
        self.assertEqual(complete(CpuDispatcher(words), 0), (1, True, 3))
        self.assertEqual(complete(CpuDispatcher(words), 0x0fff0000), (2, False, 4))
        zero_test = [LOAD_LO, ANDI, 7, branch(BNE, 5), select(7, True), select()]
        self.assertEqual(complete(CpuDispatcher(zero_test), 0xaaa0), (7, True, 5))

    def test_request_capture_and_reentry(self):
        image = [LOAD_LO, CMPI, 7, branch(BNE, 5), select(1, True), select()]
        cpu = CpuDispatcher(image)
        request = 7
        cpu.submit(request)
        request = 4  # Changing the caller's value cannot mutate captured context.
        with self.assertRaises(RuntimeError):
            cpu.submit(request)
        while not cpu.ready:
            cpu.step()
        self.assertEqual((cpu.bundle, cpu.accept), (1, True))
        cycles = cpu.cycles
        cpu.step()
        self.assertEqual(cpu.cycles, cycles)
        self.assertEqual(complete(cpu, request)[:2], (0, False))

    def test_compiler_optimizations_and_accounting(self):
        rule = encode_rule(0xffff, 0, 2, True)
        words = compile_rules([rule])
        self.assertEqual(words, [LOAD_LO, branch(BNE, 3), select(2, True), select()])
        cpu = CpuDispatcher(words)
        self.assertEqual(cpu.accounting["used_program_bits"], 64)
        self.assertEqual(cpu.accounting["capacity_program_bits"], 1024)
        self.assertEqual(RuleDispatcher([rule]).accounting["capacity_program_bits"], 256)
        self.assertEqual(compile_rules([encode_rule(0, 0, 3, True), rule]), [select(3, True)])

    def test_generated_encoded_program_matches_independent_mask_oracle(self):
        rng = random.Random(170117)
        for _ in range(40):
            rules = []
            for _ in range(4):
                mask = rng.getrandbits(28)
                rules.append(encode_rule(mask, rng.getrandbits(28) & mask,
                                         rng.randrange(8), bool(rng.randrange(2)), bool(rng.randrange(2))))
            cpu, table = CpuDispatcher(compile_rules(rules)), RuleDispatcher(rules)
            contexts = [0, (1 << 28)-1]
            for word in rules:
                rule = decode_rule(word)
                contexts.extend((rule.match, rule.match | (rng.getrandbits(28) & ~rule.mask)))
            contexts.extend(rng.getrandbits(28) for _ in range(30))
            for context in contexts:
                expected = (0, False)
                for word in rules:
                    mask = word & ((1 << 28)-1)
                    match = word >> 28 & ((1 << 28)-1)
                    if word & (1 << 60) and (context & mask) == match:
                        expected = (word >> 56 & 7, bool(word & (1 << 59)))
                        break
                self.assertEqual(complete(table, context)[:2], expected)
                self.assertEqual(complete(cpu, context)[:2], expected)

    def test_malformed_rule_images(self):
        for words in ([1 << 63], [1 << 28], [-1], [True], [0] * 5):
            with self.assertRaises(ValueError):
                RuleDispatcher(words)

    def test_malformed_cpu_images(self):
        images = [[], [0], [True], [-1], [0x10000], [LOAD_LO | 1, select()],
                  [ANDI], [CMPI], [0x7040], [0x5040], [branch(JMP, 3), select()],
                  [LOAD_LO], [branch(JMP, 2), ANDI, 0xffff, select()],
                  [select()] * 65]
        for words in images:
            with self.subTest(words=words), self.assertRaises(ValueError):
                CpuDispatcher(words)

    def test_invalid_requests_leave_pending_operation_unchanged(self):
        for dispatcher in (RuleDispatcher([]), CpuDispatcher([select()])):
            dispatcher.submit(7)
            for invalid in (-1, 1 << 28, True, 1.0):
                with self.assertRaises(ValueError):
                    dispatcher.submit(invalid)
                self.assertEqual((dispatcher.context, dispatcher.cycles, dispatcher.busy), (7, 0, True))

    def test_hand_sensor_program_all_configuration_values_and_busy_states(self):
        cpu = CpuDispatcher(profile_program("sensor"))
        mask = 0x7ff | (0xfff3 << 11)
        table = RuleDispatcher([
            encode_rule(0x7ff, 0, 1, True), encode_rule(0x7ff, 8, 2, True),
            encode_rule(mask | (1 << 27), encode_context(1, 1, 0x0c00), 3, True),
            encode_rule(mask, encode_context(1, 1, 0x0400), 4, True)])
        maximum = 0
        for busy in (False, True):
            for value in range(65536):
                context = encode_context(1, 1, value, busy)
                expected = ((3, True) if value & 0xfff3 == 0x0c00 and not busy else
                            (4, True) if value & 0xfff3 == 0x0400 else (0, False))
                result = complete(cpu, context)
                maximum = max(maximum, result[2])
                self.assertEqual(result[:2], expected)
                self.assertEqual(complete(table, context)[:2], expected)
        self.assertEqual((len(cpu.words), maximum), (28, 24))

    def test_hand_profiles_all_event_address_classes(self):
        for name in ("sensor", "fifo"):
            cpu = CpuDispatcher(profile_program(name))
            for event in range(8):
                for address in range(256):
                    for value in (0, 0xffff, 0x0c04, 0x0404):
                        for busy in (False, True):
                            if event == 0 and address in (0, 1):
                                expected = (address + 1, True)
                            elif name == "fifo" and event == 2 and address in (0, 1):
                                expected = (3 if address == 0 else 0, True)
                            elif name == "sensor" and event == 1 and address == 1:
                                expected = ((3, True) if value & 0xfff3 == 0x0c00 and not busy else
                                            (4, True) if value & 0xfff3 == 0x0400 else (0, False))
                            else:
                                expected = (0, False)
                            self.assertEqual(complete(cpu, encode_context(event, address, value, busy))[:2], expected)
        self.assertEqual(len(profile_program("fifo")), 18)


if __name__ == "__main__":
    unittest.main()
