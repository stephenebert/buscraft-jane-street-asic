"""Public input and legal-traffic contract checks; these do not execute RTL."""
import collections
import copy
import itertools
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from experiments.recipe_preflight import runner, stimulus
from experiments.robust_trigger.audit import decode
from experiments.transaction_lifetime.program import firmware


ROOT = Path(__file__).resolve().parents[1]
RECIPE = dict(address=32, pointer=14, data_byte=1, fall_in_byte=3)


def frames(case):
    return decode([dict(t_ps=t, sda=value & 1, scl=(value >> 1) & 1)
                   for t, value in case["events"]])


class RecipePreflightInputTests(unittest.TestCase):
    def test_public_recipe_boundaries_without_silent_coercion(self):
        bounds = dict(address=(8, 119), pointer=(0, 255), data_byte=(0, 1), fall_in_byte=(1, 8))
        for field, (low, high) in bounds.items():
            for value in (low, high):
                with self.subTest(field=field, value=value):
                    normalized = runner.normalize_recipe(dict(RECIPE, **{field: value}))
                    self.assertEqual(normalized[field], value)
                    self.assertEqual((normalized["id"], normalized["output_pin"], normalized["output_level"]),
                                     ("user", 2, 1))
            for value in (low - 1, high + 1, True, False, str(low), float(low), None, [low]):
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    runner.normalize_recipe(dict(RECIPE, **{field: value}))

    def test_missing_and_extra_fields_are_not_inferred(self):
        for field in RECIPE:
            value = dict(RECIPE)
            del value[field]
            with self.subTest(missing=field), self.assertRaises(ValueError):
                runner.normalize_recipe(value)
        for field, value in (("id", "user"), ("output_pin", 2), ("rate", 100000)):
            with self.subTest(extra=field), self.assertRaises(ValueError):
                runner.normalize_recipe(dict(RECIPE, **{field: value}))
        for value in (None, list(RECIPE), 1, "recipe"):
            with self.subTest(type=type(value).__name__), self.assertRaises(ValueError):
                runner.normalize_recipe(value)

    def test_normalizing_does_not_change_the_request(self):
        request = copy.deepcopy(RECIPE)
        normalized = runner.normalize_recipe(request)
        normalized["address"] = 33
        self.assertEqual(request, RECIPE)

    def test_external_hex_preserves_all_instruction_bits(self):
        values = (0, 1, 0x7FFF, 0x8000, 0xFFFF)
        payload = "\n".join(f"{value:04X}" for value in values).encode("ascii")
        self.assertEqual(runner.parse_hex(payload), list(values))
        self.assertEqual(runner.parse_hex(b"FFFF\n" * 64), [65535] * 64)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "candidate.hex"
            path.write_bytes(payload)
            self.assertEqual(runner.read_hex(path), list(values))

    def test_external_hex_rejects_truncation_comments_overflow_and_nonascii(self):
        invalid = (b"", b"000\n", b"00000\n", b"10000\n", b"0x00\n", b"zzzz\n",
                   b"0000 \n", b"0000\n\n", b"0000 # comment\n", b"0000\n" * 65, b"\xff\n")
        for payload in invalid:
            with self.subTest(payload=repr(payload[:20])), self.assertRaises(ValueError):
                runner.parse_hex(payload)

    def test_invalid_input_cannot_create_output_or_launch_a_process(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "result"
            with patch.object(runner.subprocess, "run") as process:
                with self.assertRaises(ValueError):
                    runner.qualify(dict(RECIPE, data_byte=2), output)
                candidate = root / "bad.hex"
                candidate.write_text("00000\n")
                with self.assertRaises(ValueError):
                    runner.qualify(RECIPE, output, candidate)
                process.assert_not_called()
            self.assertFalse(output.exists())

    def test_explicit_hardware_capacity_and_invalid_bank_before_execution(self):
        self.assertEqual(len(runner.parse_hex(b"0000\n" * 128, "flex-v2")), 128)
        for count, profile in ((65, "legacy-v1"), (129, "flex-v2")):
            with self.assertRaises(ValueError):
                runner.parse_hex(b"0000\n" * count, profile)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "never-created"
            for profile, engine in (("unknown", 0), ("legacy-v1", 1), ("flex-v2", 2), ("flex-v2", True)):
                with patch.object(runner.subprocess, "run") as process:
                    with self.assertRaises(ValueError):
                        runner.qualify(RECIPE, output, hardware_profile=profile, engine=engine)
                    process.assert_not_called()
                self.assertFalse(output.exists())

    def test_existing_output_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sentinel = root / "existing.txt"
            sentinel.write_text("prior evidence\n")
            with patch.object(runner.subprocess, "run") as process:
                with self.assertRaises(FileExistsError):
                    runner.qualify(RECIPE, root)
                process.assert_not_called()
            self.assertEqual(sentinel.read_text(), "prior evidence\n")
            self.assertEqual(list(root.iterdir()), [sentinel])


class RecipePreflightTrafficTests(unittest.TestCase):
    def test_case_coverage_matches_the_frozen_public_plan(self):
        plan = json.loads((ROOT / "experiments/recipe_preflight/plan.json").read_text())
        cases = stimulus.generate(runner.normalize_recipe(RECIPE))
        self.assertEqual(len(cases), plan["cases_per_recipe"])
        self.assertEqual(len({case["spec"]["id"] for case in cases}), len(cases))
        by_family = collections.Counter(case["spec"]["family"] for case in cases)
        self.assertEqual(by_family, {"robust": 84, "lifetime": 36})
        expected_robust = set(itertools.product(plan["robust_prefixes"], plan["target_present"],
                                              plan["half_period_ps"], plan["phase_ps"]))
        expected_lifetime = set(itertools.product(plan["lifetime_conditions"], plan["half_period_ps"],
                                                plan["phase_ps"]))
        self.assertEqual({(s["prefix"], s["target_present"], s["half_period_ps"], s["phase_ps"])
                          for s in (c["spec"] for c in cases) if s["family"] == "robust"}, expected_robust)
        self.assertEqual({(s["condition"], s["half_period_ps"], s["phase_ps"])
                          for s in (c["spec"] for c in cases) if s["family"] == "lifetime"}, expected_lifetime)

    def test_lifetime_traces_have_complete_short_reads_and_legal_continuations(self):
        recipe = runner.normalize_recipe(dict(RECIPE, address=119, pointer=255))
        for case in stimulus.generate(recipe):
            if case["spec"]["family"] != "lifetime":
                continue
            condition = case["spec"]["condition"]
            with self.subTest(condition=condition, phase=case["spec"]["phase_ps"]):
                decoded = frames(case)
                self.assertEqual(decoded[0]["bytes"], [238, 255])
                self.assertEqual(decoded[0]["acks"], [0, 0])
                self.assertEqual(decoded[0]["terminated_by"], "restart")
                full = condition == "full_target"
                self.assertEqual(decoded[1]["bytes"], [239, 0, 0] if full else [239, 0])
                self.assertEqual(decoded[1]["acks"], [0, 0, 1] if full else [0, 1])
                self.assertEqual(decoded[1]["terminated_by"], "restart" if condition.endswith("restart") else "stop")
                if condition in ("short_idle", "full_target"):
                    self.assertEqual(len(decoded), 2)
                else:
                    self.assertEqual(len(decoded), 4)
                    following = 119 ^ 2 if "unrelated" in condition else 119
                    self.assertEqual(decoded[2]["bytes"], [following << 1, 255])
                    self.assertEqual(decoded[3]["bytes"], [following << 1 | 1, 0, 0])
                    self.assertEqual(decoded[3]["acks"], [0, 0, 1])
                    self.assertEqual(decoded[3]["terminated_by"], "stop")

    def test_generator_does_not_remove_short_reads_for_byte_zero(self):
        first = stimulus.generate(runner.normalize_recipe(dict(RECIPE, data_byte=0)))
        second = stimulus.generate(runner.normalize_recipe(dict(RECIPE, data_byte=1)))
        self.assertEqual(first, second)

    def test_unqualified_pointer_branches_fit_without_hardware_change(self):
        # Capacity and legal framing only: this is explicitly not RTL validation.
        for pointer, byte, fall in itertools.product((0, 127, 128, 255), (0, 1), (1, 8)):
            recipe = runner.normalize_recipe(dict(RECIPE, pointer=pointer, data_byte=byte, fall_in_byte=fall))
            with self.subTest(pointer=pointer, byte=byte, fall=fall):
                program = firmware(recipe)
                self.assertTrue(1 <= len(program.words) <= 64)
                self.assertTrue(all(type(word) is int and 0 <= word <= 65535 for word in program.words))
                for case in stimulus.generate(recipe):
                    frames(case)


if __name__ == "__main__":
    unittest.main()
