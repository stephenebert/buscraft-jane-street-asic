"""Reject widened timing budgets and wrong physical candidates before precheck."""
import unittest

from experiments.hardware_physical import precheck


class CandidatePrecheckBindingTests(unittest.TestCase):
    def setUp(self):
        self.preparation = {
            "schema": "buscraft-hardware-physical-preparation-v1",
            "status": "prepared_and_preflight_passed",
            "baseline_commit": precheck.BASELINE,
            "candidate_rtl_sha256": dict(precheck.RTL),
            "fresh_synthesis": True,
            "initial_state_imported": False,
            "accepted_setting_changes": {"CLOCK_PERIOD": 25, "IO_DELAY_CONSTRAINT": 40},
            "absolute_io_budgets_ns": 10,
        }
        self.preflight = {
            "schema": "buscraft-hardware-physical-preflight-v1", "status": "passed", "errors": [],
            "resolved_config_changes": {"CLOCK_PERIOD": {"before": 50, "after": 25},
                                        "IO_DELAY_CONSTRAINT": {"before": 20, "after": 40}},
            "resolved_file_changes": {
                "/input/flex_core.v": {"before": precheck.FROZEN_CORE, "after": precheck.CORE}},
        }
        self.config = {
            "DESIGN_NAME": precheck.TOP, "DIE_AREA": "0 0 1289.28 710.64",
            "FP_DEF_TEMPLATE": "/assets/tt/tech/ihp-sg13cmos5l/def/tt_block_6x4_pgvdd.def",
            "CLOCK_PERIOD": 25, "IO_DELAY_CONSTRAINT": 40,
        }
        self.optimization = None

    def validate(self):
        precheck.validate_candidate(self.preparation, self.preflight, self.config, self.optimization)

    def select_setup_profile(self, profile="setup-margin-1ns"):
        self.preparation["optimization_profile"] = profile
        self.preflight["optimization_profile"] = profile
        self.optimization = {"profile": profile}
        for key, value in precheck.OPTIMIZATIONS[profile].items():
            self.preparation["accepted_setting_changes"][key] = value
            self.preflight["resolved_config_changes"][key] = {
                "before": precheck.ORIGINAL_SETUP_MARGINS[key], "after": value}
            self.config[key] = value

    def test_exact_candidate_is_accepted(self):
        self.validate()

    def test_explicit_default_is_accepted(self):
        self.preparation["optimization_profile"] = "default"
        self.preflight["optimization_profile"] = "default"
        self.optimization = {"profile": "default"}
        self.validate()

    def test_exact_setup_profile_is_accepted(self):
        self.select_setup_profile()
        self.validate()

    def test_exact_two_ns_profile_is_accepted_but_cannot_use_one_ns_settings(self):
        self.select_setup_profile("setup-margin-2ns")
        self.validate()
        self.config["GRT_RESIZER_SETUP_SLACK_MARGIN"] = 1.0
        with self.assertRaisesRegex(ValueError, "optimizer setting"):
            self.validate()

    def test_two_ns_profile_cannot_relax_external_budget(self):
        self.select_setup_profile("setup-margin-2ns")
        self.config["IO_DELAY_CONSTRAINT"] = 20
        with self.assertRaisesRegex(ValueError, "I/O constraints"):
            self.validate()

    def test_unknown_optimization_profile_is_rejected(self):
        self.select_setup_profile()
        self.preparation["optimization_profile"] = "relaxed"
        with self.assertRaisesRegex(ValueError, "unknown optimization"):
            self.validate()

    def test_missing_or_conflicting_optimization_declaration_is_rejected(self):
        self.select_setup_profile()
        for value in (None, {"profile": "default"}, {"profile": "setup-margin-1ns", "CLOCK_PERIOD": 50}):
            self.optimization = value
            with self.assertRaisesRegex(ValueError, "declaration"):
                self.validate()

    def test_undeclared_setup_margin_is_rejected(self):
        self.config["GRT_RESIZER_SETUP_SLACK_MARGIN"] = 1.0
        with self.assertRaisesRegex(ValueError, "optimizer setting"):
            self.validate()

    def test_different_profile_between_preflight_and_preparation_is_rejected(self):
        self.select_setup_profile()
        self.preflight["optimization_profile"] = "default"
        with self.assertRaisesRegex(ValueError, "profile differs"):
            self.validate()

    def test_setup_profile_cannot_relax_load_or_io_budget(self):
        self.select_setup_profile()
        self.preflight["resolved_config_changes"]["OUTPUT_CAP_LOAD"] = {"before": 6, "after": 0}
        with self.assertRaisesRegex(ValueError, "beyond the 40 MHz experiment"):
            self.validate()

    def test_setup_profile_requires_exact_numeric_optimizer_values(self):
        self.select_setup_profile()
        for value in (0.05, 2.0, True, None):
            self.config["PL_RESIZER_SETUP_SLACK_MARGIN"] = value
            with self.assertRaisesRegex(ValueError, "optimizer setting"):
                self.validate()

    def test_relative_io_budget_not_left_at_twenty_percent(self):
        self.config["IO_DELAY_CONSTRAINT"] = 20
        with self.assertRaisesRegex(ValueError, "I/O constraints"):
            self.validate()

    def test_no_claim_of_unchanged_absolute_budget_without_actual_constraints(self):
        self.preparation["absolute_io_budgets_ns"] = 5
        with self.assertRaisesRegex(ValueError, "constraint changes"):
            self.validate()

    def test_extra_constraint_relaxation_is_rejected(self):
        self.preflight["resolved_config_changes"]["OUTPUT_CAP_LOAD"] = {"before": 6, "after": 0}
        with self.assertRaisesRegex(ValueError, "beyond the 40 MHz experiment"):
            self.validate()

    def test_other_rtl_change_is_rejected(self):
        self.preflight["resolved_file_changes"]["/input/flex_loader.v"] = {"before": "a", "after": "b"}
        with self.assertRaisesRegex(ValueError, "beyond the candidate core"):
            self.validate()

    def test_stale_candidate_hash_is_rejected(self):
        self.preparation["candidate_rtl_sha256"]["experiments/hardware_extension/rtl/flex_core.v"] = precheck.FROZEN_CORE
        with self.assertRaisesRegex(ValueError, "candidate RTL"):
            self.validate()

    def test_old_physical_state_cannot_be_imported(self):
        self.preparation["initial_state_imported"] = True
        with self.assertRaisesRegex(ValueError, "fresh synthesis"):
            self.validate()

    def test_larger_die_is_rejected(self):
        self.config["DIE_AREA"] = "0 0 2000 2000"
        with self.assertRaisesRegex(ValueError, "geometry"):
            self.validate()


if __name__ == "__main__":
    unittest.main()
