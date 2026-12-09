"""Independent observer controls: retain surprises and reject broken evidence."""

import unittest
import hashlib
from pathlib import Path
import tempfile

from experiments.max31855_linux.audit import Checks, audit_console, check_binary_files


def console(raw="01941400", tc=101, ambient=320, fault=False,
            displayed="25250.000000 20000.000000"):
    lines = [
        "MAX31855_LINUX_BEGIN",
        "MX_BINDING spi_id=max31855k driver=maxim_thermocouple mode=0 speed_hz=156250",
        "MX_DEVICE index=0 name=maxim_thermocouple",
        "MX_META in_temp_scale=250",
        "MX_META in_temp_ambient_scale=62.500000",
        "MX_META in_temp_thermocouple_type=K",
        "MX_META buffer0/in_temp_type=be:s14/16>>2",
        "MX_META buffer0/in_temp_index=0",
        "MX_META buffer0/in_temp_ambient_type=be:s12/16>>4",
        "MX_META buffer0/in_temp_ambient_index=1",
        "MX_META buffer0/in_timestamp_type=le:s64/64>>0",
        "MX_META buffer0/in_timestamp_index=2",
        "MX_META buffer0/in_temp_en=1",
        "MX_META buffer0/in_temp_ambient_en=1",
        "MX_META buffer0/in_timestamp_en=0",
        "MX_PHASE direct",
    ]
    for index, channel, value in [(1, "temp", tc), (2, "temp_ambient", ambient)]:
        lines += [f"MX_REQUEST SPI {index} 4", f"MX_RESPONSE DATA {index} 0 {raw}",
                  f"MX_DIRECT channel={channel} errno=22" if fault else
                  f"MX_DIRECT channel={channel} errno=0 value={value}"]
    lines += ["MX_TRIGGER index=0 name=sysfstrig0", "MX_PHASE raw"]
    for index in range(3):
        lines += [f"MX_REQUEST SPI {index + 3} 4", f"MX_RESPONSE DATA {index + 3} 0 {raw}",
                  f"MX_RAW index={index} bytes={raw}"]
    lines += ["MX_PHASE generic", "MX_GENERIC_ENABLE_BARRIER"]
    for index in range(6, 9):
        lines += [f"MX_REQUEST SPI {index} 4", f"MX_RESPONSE DATA {index} 0 {raw}"]
    lines += ["MX_GENERIC_BEGIN", "iio device number being used is 0",
              "iio trigger number being used is 0", "/sys/bus/iio/devices/iio:device0 sysfstrig0",
              displayed, displayed, displayed, "MX_GENERIC_END exit=1 signal=0",
              "MX_GENERIC_CLEANUP buffer_enabled=0",
              "MX_STATE started=8 completed=8 errors=0 busy=0 last_status=0",
              "MX_COMPLETE", "GUEST_EXIT=0", "MAX31855_LINUX_END"]
    return "\n".join(lines) + "\n"


class LinuxAuditTests(unittest.TestCase):
    def test_plan_predictions_for_all_eight_profiles(self):
        cases = [
            ("room", "01941400", 101, 320, False, "25250 20000"),
            ("negative", "ff5c1400", -41, 320, False, "-10250 20000"),
            ("hot", "4e205500", 5000, 1360, False, "1250000 85000"),
            ("cold", "f060f7f0", -1000, -129, False, "-250000 -8062.5"),
            ("zero", "00000000", 0, 0, False, "0 0"),
            ("open", "01951401", 101, 320, True, "25250 20000"),
            ("short_ground", "01951402", 101, 320, True, "25250 20000"),
            ("short_supply", "01951404", 101, 320, True, "25250 20000"),
        ]
        for name, raw, tc, ambient, fault, displayed in cases:
            with self.subTest(profile=name):
                result = audit_console(console(raw, tc, ambient, fault, displayed), name)
                self.assertTrue(result["passed"], result["errors"])
                self.assertTrue(result["execution_integrity"])
                self.assertTrue(result["prediction_matched"])

    def test_ambient_surprise_is_retained_without_reclassifying_execution(self):
        result = audit_console(console(displayed="25250 80000"), "room")
        self.assertFalse(result["passed"])
        self.assertTrue(result["execution_integrity"])
        self.assertFalse(result["prediction_matched"])
        self.assertEqual([error["code"] for error in result["prediction_errors"]], ["generic_values"])
        self.assertEqual(result["prediction_errors"][0]["expected"], ["25250", "20000.0"])
        self.assertEqual(result["metrics"]["displayed_values"], [["25250", "80000"]] * 3)

    def test_raw_fault_bit_loss_is_detected(self):
        log = console("01951401", fault=True).replace("MX_RAW index=1 bytes=01951401", "MX_RAW index=1 bytes=01941400")
        result = audit_console(log, "open")
        self.assertFalse(result["passed"])
        self.assertIn("raw_fault_preservation", [error["code"] for error in result["errors"]])

    def test_wrong_wire_byte_order_is_an_integrity_failure(self):
        log = console().replace("MX_RESPONSE DATA 3 0 01941400", "MX_RESPONSE DATA 3 0 00149401")
        result = audit_console(log, "room")
        self.assertFalse(result["execution_integrity"])
        self.assertIn("spi_responses", [error["code"] for error in result["errors"]])

    def test_missing_scan_cannot_pass_by_having_other_good_scans(self):
        log = console().replace("MX_RAW index=1 bytes=01941400\n", "")
        result = audit_console(log, "room")
        self.assertFalse(result["execution_integrity"])
        self.assertIn("raw_scan_count", [error["code"] for error in result["errors"]])

    def test_busy_does_not_count_as_fault_rejection(self):
        log = console("01951401", fault=True).replace("errno=22", "errno=16")
        result = audit_console(log, "open")
        self.assertFalse(result["prediction_matched"])
        self.assertIn("direct_result", [error["code"] for error in result["errors"]])

    def test_fault_warning_is_not_silently_discarded(self):
        log = console("01951401", fault=True).replace("MX_GENERIC_END", "FAULT: open thermocouple\nMX_GENERIC_END")
        result = audit_console(log, "open")
        self.assertFalse(result["execution_integrity"])
        self.assertIn("generic_unexpected_output", [error["code"] for error in result["errors"]])

    def test_channel_layout_change_is_detected(self):
        result = audit_console(console().replace("be:s14/16>>2", "le:s14/16>>2"), "room")
        self.assertFalse(result["execution_integrity"])
        self.assertIn("channel_metadata", [error["code"] for error in result["errors"]])

    def test_extra_transfer_is_not_ignored(self):
        result = audit_console(console().replace("MX_COMPLETE", "MX_REQUEST SPI 9 4\nMX_COMPLETE"), "room")
        self.assertFalse(result["execution_integrity"])
        self.assertIn("spi_requests", [error["code"] for error in result["errors"]])

    def test_expected_nonzero_utility_exit_is_narrow(self):
        for exit_code in ("0", "2", "127"):
            with self.subTest(exit_code=exit_code):
                result = audit_console(console().replace("exit=1 signal=0", f"exit={exit_code} signal=0"), "room")
                self.assertFalse(result["execution_integrity"])
                self.assertIn("generic_exit", [error["code"] for error in result["errors"]])

    def test_nan_is_not_a_temperature(self):
        result = audit_console(console(displayed="25250 NaN"), "room")
        self.assertFalse(result["execution_integrity"])
        self.assertIn("generic_row_format", [error["code"] for error in result["errors"]])

    def test_left_enabled_buffer_is_retained_as_failure(self):
        result = audit_console(console().replace("MX_GENERIC_CLEANUP buffer_enabled=0", "MX_GENERIC_CLEANUP buffer_enabled=1"), "room")
        self.assertFalse(result["execution_integrity"])
        self.assertIn("generic_cleanup", [error["code"] for error in result["errors"]])

    def test_visible_enable_alone_is_not_the_activation_barrier(self):
        result = audit_console(console().replace("MX_GENERIC_ENABLE_BARRIER\n", ""), "room")
        self.assertFalse(result["execution_integrity"])
        self.assertIn("generic_enable_barrier", [error["code"] for error in result["errors"]])

    def test_omitted_executable_bytes_require_explicit_observations_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "binaries").mkdir()
            (root / "binaries/config").write_bytes(b"retained configuration")
            digest = hashlib.sha256(b"retained configuration").hexdigest()
            manifest = {name: digest for name in ("Image", "config", "iio_generic_buffer", "guest", "kernel_fixture.ko")}
            full, observations = Checks(), Checks()
            check_binary_files(root, manifest, False, full.check)
            check_binary_files(root, manifest, True, observations.check)
            self.assertEqual(len(full.errors), 4)
            self.assertEqual(observations.errors, [])
            (root / "binaries/config").write_bytes(b"different config")
            changed = Checks()
            check_binary_files(root, manifest, True, changed.check)
            self.assertEqual(changed.errors, [{"code": "binary_hash", "path": "config"}])


if __name__ == "__main__":
    unittest.main()
