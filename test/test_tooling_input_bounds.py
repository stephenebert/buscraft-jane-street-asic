"""Reject oversized iterables and empty timing domains before issuing results."""

from io import StringIO
import unittest
from unittest.mock import patch

from tools.check_program_timing import analyze_spi
from tools.firmware_timeout import analyze_timeout, read_hex
from tools.hardware_profile import routes
from tools.program_timing import analyze_uart_period, checked_commands
from tools.protocol_program import uart_rx_program, validate_words
from tools.uart_program import uart_program


class EndlessZeros:
    def __init__(self, expected_reads):
        self.expected_reads = expected_reads
        self.reads = 0

    def __iter__(self):
        return self

    def __next__(self):
        self.reads += 1
        if self.reads > self.expected_reads:
            raise AssertionError("read beyond the first oversized item")
        return 0

    def __length_hint__(self):
        raise AssertionError("an untrusted length hint must not size an allocation")


class BoundedToolInputs(unittest.TestCase):
    def test_route_descriptor_stops_at_fifth_pin(self):
        values = EndlessZeros(5)
        with self.assertRaises(ValueError):
            routes(values, 0)
        self.assertEqual(values.reads, 5)
        self.assertEqual(routes(iter([7, 1, 3, 5]), 1), ((7, 1, 3, 5), 1))

    def test_timeout_hex_reader_stops_at_first_oversized_word(self):
        class Source(StringIO):
            lines = 0

            def read(self, *args):
                raise AssertionError("do not read the complete file before checking capacity")

            def __next__(self):
                self.lines += 1
                return super().__next__()

        source = Source("0000\n" * 10000)
        with patch("tools.firmware_timeout.Path.open", return_value=source):
            with self.assertRaises(ValueError):
                read_hex("oversized.hex")
        self.assertEqual(source.lines, 129)

    def test_final_image_validators_stop_at_capacity_plus_one(self):
        for profile, capacity in (("legacy-v1", 64), ("flex-v2", 128), ("flex-v3", 128)):
            values = EndlessZeros(capacity + 1)
            with self.subTest(profile=profile), self.assertRaises(ValueError):
                validate_words(values, profile)
            self.assertEqual(values.reads, capacity + 1)
        values = EndlessZeros(129)
        with self.assertRaises(ValueError):
            analyze_timeout(values)
        self.assertEqual(values.reads, 129)

    def test_uart_generator_stops_at_payload_capacity_plus_one(self):
        for profile, maximum in (("legacy-v1", 6), ("flex-v2", 14), ("flex-v3", 14)):
            values = EndlessZeros(maximum + 1)
            with self.subTest(profile=profile), self.assertRaises(ValueError):
                uart_program(values, 32, profile)
            self.assertEqual(values.reads, maximum + 1)

    def test_valid_iterators_retain_image_and_timeout_results(self):
        for profile in ("legacy-v1", "flex-v2", "flex-v3"):
            self.assertEqual(validate_words(iter([0x2001, 0]), profile), [0x2001, 0])
            self.assertEqual(uart_program(iter([0x55, 0xAA]), 32, profile),
                             uart_program([0x55, 0xAA], 32, profile))
        self.assertEqual(analyze_timeout(iter([0xE001, 0x8004, 0])),
                         analyze_timeout([0xE001, 0x8004, 0]))

    def test_direct_timing_apis_do_not_pass_empty_domains(self):
        for commands in ([], iter(())):
            with self.subTest(api="UART"), self.assertRaises(ValueError):
                analyze_uart_period([0], 512, commands=commands)
        for commands in ([], iter(())):
            with self.subTest(api="SPI"), self.assertRaises(ValueError):
                analyze_spi([0], 32, 32, commands, 1, 1)

    def test_timing_domain_is_bounded_before_analysis(self):
        for analyze in (
                lambda values: analyze_uart_period([0], 512, commands=values),
                lambda values: analyze_spi([0], 32, 32, values, 1, 1)):
            values = EndlessZeros(257)
            with self.assertRaises(ValueError):
                analyze(values)
            self.assertEqual(values.reads, 257)

    def test_domain_validation_and_valid_generator(self):
        for values in (None, [True], [-1], [256], [1.0], "A"):
            with self.subTest(values=values), self.assertRaises(ValueError):
                checked_commands(values)
        self.assertEqual(checked_commands(iter(range(256))), list(range(256)))
        words = uart_rx_program(32)
        self.assertEqual(analyze_uart_period(words, 512, commands=iter([0, 0x55])),
                         analyze_uart_period(words, 512, commands=[0, 0x55]))


if __name__ == "__main__":
    unittest.main()
