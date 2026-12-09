# SPDX-License-Identifier: Apache-2.0
"""Capacity, clock contract and invalid-input checks for checksum recovery."""
import unittest

from tools.protocol_program import BYTE_INSTRUCTION_SET, direction, set_pin, validate_words
from experiments.checksum_recovery.program import (
    ALGORITHMS, assembled_program, checksum_recovery_program,
    CS, MISO, MAX_DESELECT_RELEASE_CLOCKS,
)


def longest_unchecked_path(program, words=None):
    """Conservative instruction-clock gap between CS checks or output release.

    Both pin/loop branches are explored without assuming a particular counter
    value. Blocking instructions and cycles with no CS check are rejected. This
    is an instruction-level bound, not a proof of pad or synchronizer behavior.
    """
    words = program.words if words is None else words
    release = program.labels['release']
    reply_complete = program.labels['reply_complete']
    if words[release] != direction(0) or words[reply_complete] != set_pin(MISO, 0, enable=True):
        raise ValueError('declared release instruction no longer releases MISO')

    def target(word):
        return (word & 63) | ((word & 512) >> 3)

    def checks_cs(pc):
        word = words[pc]
        return (word >> 12 == 12 and (word >> 6) & 3 == CS
                and (word >> 8) & 1 == 1 and target(word) == release)

    def distance(pc, visited=()):
        if pc in visited:
            raise ValueError('active cycle without a CS check')
        if checks_cs(pc) or pc in (release, reply_complete):
            return 0
        word, op = words[pc], words[pc] >> 12
        if op in (0, 8, 13):
            raise ValueError('unexpected blocking/terminating active instruction')
        following = ([target(word), pc + 1] if op == 12 else
                     [word & 127, pc + 1] if op == 7 else
                     [word & 127] if op == 3 else [pc + 1])
        clocks = 1 + (word & 4095) if op == 2 else 1
        return clocks + max(distance(next_pc, visited + (pc,)) for next_pc in following)

    return max(1 + distance(pc + 1) for pc in range(len(words)) if checks_cs(pc))


class ChecksumRecoveryProgramTests(unittest.TestCase):
    def test_every_supported_length_and_algorithm_fits_candidate(self):
        sizes = {}
        for algorithm in ALGORITHMS:
            for length in range(1, 256):
                image = assembled_program(length, algorithm)
                self.assertEqual(image.instruction_set, BYTE_INSTRUCTION_SET)
                self.assertLessEqual(len(image.words), 128)
                self.assertEqual(validate_words(image.words, "flex-v3", labels=image.labels,
                                               instruction_set=BYTE_INSTRUCTION_SET), image.words)
                sizes.setdefault(algorithm, len(image.words))
                self.assertEqual(len(image.words), sizes[algorithm])
                with self.assertRaises(ValueError):
                    validate_words(image.words, "flex-v3")

    def test_payload_length_changes_one_immediate_not_program_structure(self):
        for algorithm in ALGORITHMS:
            first = assembled_program(1, algorithm)
            last = assembled_program(255, algorithm)
            self.assertEqual(first.labels, last.labels)
            differences = [(a, b) for a, b in zip(first.words, last.words) if a != b]
            self.assertEqual(differences, [(0x6001, 0x60FF)])

    def test_default_watchdog_duration_matches_both_clocks(self):
        for clock in (20_000_000, 40_000_000):
            image = checksum_recovery_program(255, "crc8_smbus", clock)
            limits = [word & 4095 for word in image.words if word >> 12 == 14 and word & 4095]
            self.assertEqual(len(limits), 1)
            self.assertEqual(limits[0] * 256 * 1_000_000_000 // clock, 13_107_200)

    def test_explicit_watchdog_is_not_silently_rescaled(self):
        for clock in (20_000_000, 40_000_000):
            image = checksum_recovery_program(4, "sum8", clock, watchdog=32)
            self.assertIn(0xE020, image.words)

    def test_active_polling_gap_fits_release_contract(self):
        for algorithm in ALGORITHMS:
            with self.subTest(algorithm=algorithm):
                image = assembled_program(4, algorithm)
                gap = longest_unchecked_path(image)
                # At most three clocks for meta/sync/previous-value observation,
                # then the unchecked path and one branch-to-DIR clock.
                self.assertLessEqual(3 + gap + 1, MAX_DESELECT_RELEASE_CLOCKS)

    def test_missing_midpoint_guard_or_guard_free_cycle_is_rejected(self):
        image = assembled_program(4, 'crc8_smbus')
        no_midpoint = list(image.words)
        no_midpoint[image.labels['crc_midpoint']] = 0x2000  # one-clock no-op
        self.assertGreater(3 + longest_unchecked_path(image, no_midpoint) + 1,
                           MAX_DESELECT_RELEASE_CLOCKS)
        stuck = list(image.words)
        pc = image.labels['receive_0_high']
        stuck[pc] = 0x3000 | pc
        with self.assertRaisesRegex(ValueError, 'cycle without a CS check'):
            longest_unchecked_path(image, stuck)

    def test_invalid_inputs_rejected(self):
        for value in (0, 256, -1, True, 4.0, "4", None):
            with self.subTest(length=value), self.assertRaises(ValueError):
                assembled_program(value, "sum8")
        for value in (0, 4096, -1, True, 32.0, "32", None):
            with self.subTest(watchdog=value), self.assertRaises(ValueError):
                assembled_program(4, "sum8", watchdog=value)
        for value in ("", "crc16", "SUM8", None, [], True):
            with self.subTest(algorithm=value), self.assertRaises(ValueError):
                assembled_program(4, value)
        for value in ("legacy-v1", "flex-v2", "unknown", None):
            with self.subTest(profile=value), self.assertRaises(ValueError):
                assembled_program(4, "sum8", profile=value)
        for value in (0, 80_000_000, True, 40_000_000.0, "40000000", None):
            with self.subTest(clock=value), self.assertRaises(ValueError):
                checksum_recovery_program(4, "sum8", value)


if __name__ == "__main__":
    unittest.main()
