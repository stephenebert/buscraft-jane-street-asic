"""Adversarial contracts for the opt-in final-image timeout checker."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools.firmware_timeout import analyze_timeout, read_hex
from tools.protocol_program import spi_master_program, spi_target_program, uart_rx_program


ROOT = Path(__file__).resolve().parents[1]


class TimeoutContracts(unittest.TestCase):
    def check_bound(self, words, cycles, **kwargs):
        report = analyze_timeout(words, max_cycles=cycles, **kwargs)
        self.assertTrue(report["proven"], report)
        self.assertEqual(report["bound_cycles"], cycles)
        self.assertTrue(report["meets_requested_bound"])
        return report

    def check_not_proven(self, words, code=None, **kwargs):
        report = analyze_timeout(words, max_cycles=1_000_000, **kwargs)
        self.assertFalse(report["proven"], report)
        self.assertIsNone(report["bound_cycles"])
        if code:
            self.assertIn(code, [item["code"] for item in report["diagnostics"]])
        return report

    def test_halt_and_fixed_wait_need_no_watchdog(self):
        self.check_bound([0x0000], 1)
        self.check_bound([0xB001, 0x200A, 0x0000], 13)

    def test_exact_counter_loop_terminates_without_watchdog(self):
        # DIR, COUNT 3, WAIT 2, LOOP 2, HALT: 1 + 1 + 3*(3+1) + 1.
        self.check_bound([0xB001, 0x6003, 0x2002, 0x7002, 0x0000], 15)

    def test_large_finite_counter_loop_does_not_use_python_recursion(self):
        words = [0x60FF] + [0x1000] * 125 + [0x7001, 0x0000]
        self.assertEqual(len(words), 128)
        self.check_bound(words, 1 + 255 * 126 + 1)

    def test_unarmed_stalls_are_not_finite(self):
        for words in ([0x8004, 0], [0xD000, 0], [0xD000]):
            with self.subTest(words=words):
                self.check_not_proven(words, "unarmed_stall")

    def test_nonblocking_loop_is_not_a_termination_guarantee(self):
        self.check_not_proven([0x1001, 0x3000], "unarmed_cycle")

    def test_single_budget_bounds_wait_pause_and_nonblocking_loop(self):
        for tail in ([0x8004, 0], [0xD000, 0], [0x1001, 0x3002]):
            with self.subTest(tail=tail):
                self.check_bound([0xB001, 0xE001] + tail, 258)

    def test_stalled_fixed_wait_expires_before_a_later_limit(self):
        # A long WAIT cannot reach LIMIT 0 before the first watchdog expires.
        self.check_bound([0xE001, 0x2FFF, 0xE000, 0x8004], 257)

    def test_limit_at_expiry_cannot_disable_or_renew(self):
        for last in (0xE000, 0xE001):
            with self.subTest(last=last):
                self.check_bound([0xB001, 0xE001, 0x20FE, last, 0x8004], 258)

    def test_limit_one_cycle_before_expiry_can_disable(self):
        self.check_not_proven([0xE001, 0x20FD, 0xE000, 0x8004], "unarmed_stall")

    def test_multiple_acyclic_reload_budgets_accumulate(self):
        self.check_bound([0xB001, 0xE001, 0x20FD, 0xE001, 0x8004], 513)
        self.check_bound([0xE001, 0xE002, 0xD000], 514)

    def test_finite_counter_can_bound_a_reload_loop(self):
        self.check_bound([0x6003, 0xE001, 0x2005, 0x7001, 0], 26)

    def test_repeated_reload_or_disarm_cannot_claim_a_global_timeout(self):
        for words in ([0xE001, 0x3000],
                      [0xE001, 0xE000, 0x3000],
                      [0xE001, 0xD000, 0x3000]):
            with self.subTest(words=words):
                self.check_not_proven(words, "repeatable_limit")

    def test_limit_zero_disarms(self):
        self.check_not_proven([0xE001, 0xE000, 0xD000], "unarmed_stall")
        self.check_bound([0xE001, 0xE000, 0x0000], 3)

    def test_conditional_branch_can_bypass_a_limit(self):
        # JPIN pin0 high -> word2, so LIMIT at word1 is not a guarantee.
        self.check_not_proven([0xC102, 0xE001, 0x8004], "unarmed_stall")

    def test_jpin_high_target_bit_is_not_silently_dropped(self):
        words = [0] * 102
        words[0] = 0xC224  # pin0 low -> 100 (operand bit9 carries target bit6).
        words[100] = 0x8004
        self.check_not_proven(words, "unarmed_stall")
        words[0:2] = [0xE001, 0xC224]
        self.check_bound(words, 257)

    def test_received_comparison_takes_both_outcomes(self):
        self.check_not_proven([0xA000, 0xE001, 0x8004], "unarmed_stall")

    def test_out_of_image_paths_release_through_fault_and_are_disclosed(self):
        report = self.check_bound([0xA001, 0], 2)
        self.assertTrue(any(item.get("kind") == "unwritten_fetch"
                            for item in report["diagnostics"]))
        words = [0] * 128
        words[0], words[127] = 0x307F, 0xA000
        self.check_bound(words, 3)  # pc128 or129 faults; neither wraps to zero.

    def test_loop_with_reset_counter_zero_faults_instead_of_wraparound(self):
        report = self.check_bound([0x7000], 1)
        self.assertTrue(any(item.get("kind") == "empty_loop_counter"
                            for item in report["diagnostics"]))

    def test_ordinary_resume_does_not_create_an_arbitrary_entry(self):
        # Unreachable word0 is not a host target when checking checkpoint1.
        words = [0x3000, 0xE001, 0xD000, 0x0000]
        self.check_not_proven(words, "unarmed_cycle")
        report = self.check_bound(words, 257, entry_pc=1)
        self.assertIn("NOT from START", report["scope"])
        self.assertEqual(report["initial_loop_counter"], "any value 0..255")
        self.assertTrue(any("no host register writes" in x for x in report["assumptions"]))

    def test_checkpoint_covers_every_incoming_counter(self):
        # At word1, count0 faults immediately; count255 repeats WAIT2 255 times.
        words = [0, 0x2002, 0x7001, 0]
        self.check_bound(words, 255 * 4 + 1, entry_pc=1)

    def test_requested_bound_is_not_confused_with_finite_bound(self):
        report = analyze_timeout([0xE001, 0x8004], max_cycles=256)
        self.assertFalse(report["proven"])
        self.assertTrue(report["finite_bound_proven"])
        self.assertEqual(report["bound_cycles"], 257)
        self.assertFalse(report["meets_requested_bound"])
        self.assertIn("does not prove an actual execution", report["diagnostics"][0]["message"])

    def test_real_shipped_protocol_images_and_removed_budgets(self):
        for build, expected in ((lambda: uart_rx_program(128, profile="flex-v3"), 65538),
                                (lambda: spi_target_program(profile="flex-v3"), 65539),
                                (lambda: spi_master_program(0x55, profile="flex-v3"), 65539)):
            with self.subTest(expected=expected):
                words = build()
                self.check_bound(words, expected)
                no_timer = [0xE000 if word >> 12 == 14 else word for word in words]
                self.check_not_proven(no_timer, "unarmed_stall")

    def test_work_limit_fails_closed(self):
        with patch("tools.firmware_timeout._MAX_WORK", 1):
            self.check_not_proven([0x1000, 0], "analysis_limit")

    def test_invalid_inputs_do_not_receive_certificates(self):
        for words in (None, [], [True], [1.5], [-1], [65536], [0] * 129,
                      [0x3080], [0x6000], [0xD001], [0xC400], [0x4101]):
            with self.subTest(words=words):
                with self.assertRaises(ValueError):
                    analyze_timeout(words)
        for kwargs in ({"entry_pc": 1}, {"entry_pc": True}, {"max_cycles": 0},
                       {"max_cycles": True}, {"max_cycles": 0.5}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    analyze_timeout([0], **kwargs)


class TimeoutCommand(unittest.TestCase):
    def run_tool(self, directory, content, *arguments):
        path = Path(directory) / "image.hex"
        path.write_text(content)
        return subprocess.run([sys.executable, str(ROOT / "tools/firmware_timeout.py"),
                               str(path), "--profile", "flex-v3", "--max-cycles", "257",
                               *arguments], capture_output=True, text=True)

    def test_cli_proven_not_proven_and_invalid_exit_codes(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "report.json"
            good = self.run_tool(directory, "e001 // armed\n8004 # may stall\n0000\n",
                                 "--output", str(output))
            self.assertEqual(good.returncode, 0, good.stderr)
            self.assertEqual(json.loads(good.stdout), json.loads(output.read_text()))
            self.assertEqual(json.loads(good.stdout)["bound_cycles"], 257)
            unbounded = self.run_tool(directory, "8004\n0000\n")
            self.assertEqual(unbounded.returncode, 1, unbounded.stderr)
            self.assertEqual(json.loads(unbounded.stdout)["status"], "not_proven")
            invalid = self.run_tool(directory, "@0010\n0000\n")
            self.assertEqual(invalid.returncode, 2)
            self.assertIn("invalid 16-bit hex word", invalid.stderr)

    def test_cli_requires_explicit_profile_and_contract(self):
        result = subprocess.run([sys.executable, str(ROOT / "tools/firmware_timeout.py"),
                                 "irrelevant.hex"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("--max-cycles", result.stderr)
        self.assertIn("--profile", result.stderr)

    def test_hex_reader_rejects_unknown_and_wide_words(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "image.hex"
            for text in ("xxxx", "zzzz", "10000", "-1", "0x1000"):
                path.write_text(text)
                with self.subTest(text=text), self.assertRaises(ValueError):
                    read_hex(path)

    def test_hex_reader_requires_leading_zeroes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "image.hex"
            for token in ("0", "00", "000", "e01", "a0"):
                path.write_text(f"1000\n{token}\n")
                with self.subTest(token=token), self.assertRaisesRegex(
                        ValueError, "line 2.*exactly four hex digits"):
                    read_hex(path)
            path.write_text("E001 // budget\n8004 0000 # wait, then halt\n")
            self.assertEqual(read_hex(path), [0xE001, 0x8004, 0x0000])

    def test_cli_short_word_is_an_input_error_not_a_certificate(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "report.json"
            result = self.run_tool(directory, "e01\n8004\n0000\n", "--output", str(output))
            self.assertEqual(result.returncode, 2)
            self.assertIn("exactly four hex digits", result.stderr)
            self.assertEqual(result.stdout, "")
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
