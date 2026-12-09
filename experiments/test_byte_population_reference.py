"""Independent semantic checks for the programmable byte-population workload."""

import random
import unittest

from byte_population_reference import (
    EchoHost, INITIAL_CONTEXT, check_echo_records, echo_program, fixtures,
    instruction, pack, simulate, step_echo, step_instruction, unpack,
)


class BytePopulationReferenceTests(unittest.TestCase):
    def test_all_bytes_and_xor_masks_against_direct_protocol(self):
        program = echo_program()
        for mask in (0, 1, 128, 165, 255):
            for value in range(256):
                direct = interpreted = INITIAL_CONTEXT

                def edge(pins):
                    nonlocal direct, interpreted
                    direct = step_echo(direct, pins, mask)
                    interpreted = step_instruction(interpreted, pins, program, mask)
                    self.assertEqual(direct, interpreted)

                edge(2)
                for bit in range(7, -1, -1):
                    data = (value >> bit) & 1
                    edge(data)
                    edge(2 | data)
                self.assertEqual(unpack(direct)["saved"], value)
                edge(1)
                self.assertEqual(direct & 1, 1)
                edge(2)
                edge(1)
                outgoing = 0
                for _ in range(8):
                    outgoing = (outgoing << 1) | (1 ^ (direct & 1))
                    edge(2 | (1 ^ (direct & 1)))
                    edge(1 ^ (direct & 1))
                self.assertEqual(outgoing, value ^ mask)
                self.assertEqual(unpack(direct)["phase"], 7)
                self.assertEqual(direct & 3, 0)
                edge(0)
                edge(2)
                edge(3)
                self.assertEqual(unpack(direct)["phase"], 0)
                edge(2)
                for bit in (1, 0, 1, 0, 1, 0, 1):
                    edge(bit)
                    edge(2 | bit)
                    self.assertEqual(unpack(direct)["saved"], value)

    def test_arbitrary_context_echo_interpreter_equivalence(self):
        rng = random.Random(17437)
        program = echo_program()
        for _ in range(50000):
            context = rng.randrange(1 << 26)
            pins, mask = rng.randrange(4), rng.randrange(256)
            self.assertEqual(step_echo(context, pins, mask),
                             step_instruction(context, pins, program, mask))

    def test_all_action_fields_use_old_values(self):
        old = pack(saved=0x96, shift=0xA3, count=0, phase=2, pins=0, drive=1)
        for shift in range(4):
            for saved in range(4):
                for count in range(4):
                    for drive in range(8):
                        program = [instruction(3, alternate=6, branch_zero=1,
                                               shift=shift, saved=saved,
                                               count=count, drive=drive)] * 64
                        result = unpack(step_instruction(old, 3, program, 0x5A))
                        self.assertEqual(result["phase"], 6)
                        self.assertEqual(result["shift"], (0xA3, 0x47, 0xCC, 0x46)[shift])
                        self.assertEqual(result["saved"], (0x96, 0x47, 0xA3, 0)[saved])
                        self.assertEqual(result["count"], (0, 7, 7, 0)[count])
                        self.assertEqual(result["drive"], (1, 0, 1, 0, 0, 3, 1, 0)[drive])
                        self.assertEqual(result["pins"], 3)
        old = pack(saved=0x96, shift=0xA3, count=4, phase=2, pins=0, drive=1)
        program = [instruction(3, alternate=6, branch_zero=1, saved=1)] * 64
        result = unpack(step_instruction(old, 3, program))
        self.assertEqual(result["phase"], 3)
        self.assertEqual(result["saved"], 0x96)

    def test_exact_width_expires_before_return_sample(self):
        records = simulate([2] * 2 + [3] * 8, 3, d=1)
        self.assertEqual([unpack(c)["pins"] for c in records[3]["contexts"]], [2, 2, 3])
        self.assertEqual([unpack(c)["phase"] for c in records[-1]["contexts"]], [4, 4, 0])
        self.assertEqual([unpack(c)["count"] for c in records[-1]["contexts"]], [7, 7, 0])

    def test_tied_deadlines_accept_both_pins_once(self):
        records = simulate([0] * 8, 3)
        for theta in range(1, 4):
            context = records[theta + 1]["contexts"][theta - 1]
            self.assertEqual(context, pack(pins=0))
            self.assertEqual(records[theta + 1]["updates"], 1)

    def test_transport_and_sample_delay(self):
        program = [instruction(0, drive=2)] * 64
        records = simulate([2] + [3] * 12, 1, d=2, l=3, program=program)
        # host change at0 -> sample at2 -> accepted at3 -> output at6
        self.assertEqual([r["drive"] for r in records[:7]], [0] * 6 + [1])
        self.assertEqual(records[6]["pad"], 2)
        self.assertEqual(records[8]["sample"], 2)

    def test_clean_resolved_population_for_both_delay_choices(self):
        for n in (8, 64):
            for d, l in ((1, 2), (2, 1)):
                host = EchoHost(n + d + l + 2)
                for value in (0, 255, 1, 128, 165, 90):
                    host.frame(value, 165)
                host.partial(195, 7, 90, 165)
                direct = simulate(host.host, n, xor=165, d=d, l=l)
                check_echo_records(direct, host.checks)
                # Independent firmware interpretation must match every receiver
                # in the same causal shared-pad environment on this trace.
                interpreted = simulate(host.host, n, xor=165, d=d, l=l,
                                       program=echo_program())
                self.assertEqual(direct, interpreted)

    def test_directed_fixtures_and_capacity_pressure(self):
        for n in (8, 64):
            for fixture in fixtures(n):
                records = fixture["expected"]
                if fixture["name"] == "capacity_staircase":
                    self.assertGreater(max(r["regions"] for r in records), 4)
                elif fixture["name"] in ("glitch_diverge_recover", "partial_diverge_recover"):
                    self.assertGreater(max(len(set(r["contexts"])) for r in records), 1)
                    self.assertEqual(len(set(records[-1]["contexts"])), 1)
                elif fixture["name"] == "time_wrap":
                    self.assertFalse(records[254]["fault_time"])
                    self.assertTrue(records[255]["fault_time"])
                    self.assertEqual(records[-1]["tick"], 255)
                    self.assertEqual(records[-1]["drive"], 0)
                elif fixture["name"] == "time_wrap_driven":
                    self.assertEqual(records[254]["drive"], 1)
                    self.assertFalse(records[254]["fault_time"])
                    self.assertEqual(records[255]["drive"], 0)
                    self.assertTrue(records[255]["fault_time"])
                    self.assertEqual(records[255]["raw"], records[254]["raw"])
                    self.assertEqual(records[-1]["contexts"], records[254]["contexts"])

    def test_partial_glitch_splits_counts_and_preserves_saved_byte(self):
        for n in (8, 64):
            host = EchoHost(n + 5)
            host.frame(195)
            host.run(3)
            host.run(2)
            host.run(0, n // 2)
            host.run(2)
            records = simulate(host.host, n)
            states = [unpack(c) for c in records[-1]["contexts"]]
            self.assertEqual([s["saved"] for s in states], [195] * n)
            self.assertEqual([s["count"] for s in states], [6] * (n // 2) + [7] * (n // 2))

    def test_partial_data_then_physical_readback_of_saved_byte(self):
        for n in (8, 64):
            for mask in (0, 165):
                for bits in (1, 5, 7):
                    host = EchoHost(n + 5)
                    host.frame(195, mask)
                    host.partial(85, bits, 195, mask)
                    records = simulate(host.host, n, xor=mask)
                    check_echo_records(records, host.checks)
                    partial_context = pack(saved=195, shift=85 >> (8 - bits),
                                           count=7 - bits, phase=1,
                                           pins=2 | ((85 >> (8 - bits)) & 1))
                    self.assertTrue(any(row["contexts"] == (partial_context,) * n
                                        for row in records))
                    # The final reply comes after a partial write, not after
                    # another completed byte. Its value must still be C3^mask.
                    replies = [c for c in host.checks if c["kind"] == "reply"]
                    self.assertEqual(len(replies), 2)
                    self.assertEqual(replies[-1]["value"], 195 ^ mask)


if __name__ == "__main__":
    unittest.main()
