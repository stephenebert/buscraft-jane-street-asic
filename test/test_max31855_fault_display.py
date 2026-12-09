"""Independent labelled-output and compiled-control evidence rejection tests."""
import json
import unittest

from experiments.max31855_fault_display.audit import audit_console, audit_controls, plan, ROOT, sha
from experiments.max31855_fault_display.controls import PLAN_SHA, READ_PLAN_SHA, expected_controls
from test_max31855_linux_audit import console


def report():
    return dict(schema="max31855-fault-display-controls-v1", error_abi="linux", plan_sha256=PLAN_SHA, read_plan_sha256=READ_PLAN_SHA,
                binary_sha256="a" * 64, runner_sha256=sha(ROOT / "experiments/max31855_fault_display/controls.py"),
                cases=[dict(name=n, arguments=a, stdout=o, stderr="", returncode=0) for n, a, o in expected_controls()])


class FaultDisplayTests(unittest.TestCase):
    def test_all_literal_profiles(self):
        profiles = [
            ("room", "01941400", 101, 320, False, "25250 20000"),
            ("negative", "ff5c1400", -41, 320, False, "-10250 20000"),
            ("hot", "4e205500", 5000, 1360, False, "1250000 85000"),
            ("cold", "f060f7f0", -1000, -129, False, "-250000 -8062.5"),
            ("zero", "00000000", 0, 0, False, "0 0"),
            ("open", "01951401", 101, 320, True, "25250 20000"),
            ("short_ground", "01951402", 101, 320, True, "25250 20000"),
            ("short_supply", "01951404", 101, 320, True, "25250 20000"),
        ]
        for name, raw, tc, ambient, fault, old in profiles:
            with self.subTest(profile=name):
                before = console(raw, tc, ambient, fault, old)
                after = console(raw, tc, ambient, fault, plan()["actual_linux_profiles"][name])
                result = audit_console(before, after, name)
                self.assertTrue(result["passed"], result["errors"])

    def test_fault_number_must_not_look_valid(self):
        before = console("01951401", fault=True)
        row = plan()["actual_linux_profiles"]["open"].replace("thermocouple_mC=INVALID", "thermocouple_mC=25250.0000")
        self.assertFalse(audit_console(before, console("01951401", fault=True, displayed=row), "open")["passed"])

    def test_fault_label_swap_is_detected(self):
        before = console("01951401", fault=True)
        row = plan()["actual_linux_profiles"]["open"].replace("OPEN_CIRCUIT", "SHORT_TO_GND")
        self.assertFalse(audit_console(before, console("01951401", fault=True, displayed=row), "open")["passed"])

    def test_raw_bytes_cannot_be_omitted(self):
        row = plan()["actual_linux_profiles"]["room"].replace("raw=01941400 ", "")
        self.assertFalse(audit_console(console(), console(displayed=row), "room")["passed"])

    def test_raw_fault_bytes_cannot_be_changed(self):
        after = console("01951401", fault=True, displayed=plan()["actual_linux_profiles"]["open"])
        after = after.replace("MX_RAW index=1 bytes=01951401", "MX_RAW index=1 bytes=01941400")
        self.assertFalse(audit_console(console("01951401", fault=True), after, "open")["passed"])

    def test_generic_numeric_output_is_not_fault_awareness(self):
        self.assertFalse(audit_console(console(), console(), "room")["passed"])

    def test_extra_output_and_missing_scan_fail(self):
        good = console(displayed=plan()["actual_linux_profiles"]["room"])
        for changed in (good.replace("MX_GENERIC_END", "unexpected\nMX_GENERIC_END"),
                        good.replace(plan()["actual_linux_profiles"]["room"] + "\n", "", 1)):
            self.assertFalse(audit_console(console(), changed, "room")["passed"])

    def test_compiled_control_matrix(self):
        result = audit_controls(report(), "a" * 64)
        self.assertTrue(result["passed"], result["errors"])
        self.assertEqual(result["metrics"]["case_count"], 65)

    def test_missing_combined_or_malformed_control(self):
        for name in ("status_1_7", "status_0_1", "extra_80008000", "layout_other_device"):
            data = report()
            data["cases"] = [c for c in data["cases"] if c["name"] != name]
            self.assertFalse(audit_controls(data, "a" * 64)["passed"])

    def test_control_pass_flag_is_not_evidence(self):
        data = report()
        data["cases"][0].update(passed=True, stdout="different output\n")
        self.assertFalse(audit_controls(data, "a" * 64)["passed"])

    def test_control_binary_or_plan_substitution(self):
        self.assertFalse(audit_controls(report(), "b" * 64)["passed"])
        data = report()
        data["plan_sha256"] = "b" * 64
        self.assertFalse(audit_controls(data, "a" * 64)["passed"])


    def test_read_error_cannot_be_reclassified_as_complete(self):
        data = report()
        record = next(c for c in data["cases"] if c["name"] == "read_eio")
        record["stdout"] = "read_result=1\n"
        self.assertFalse(audit_controls(data, "a" * 64)["passed"])


if __name__ == "__main__":
    unittest.main()
