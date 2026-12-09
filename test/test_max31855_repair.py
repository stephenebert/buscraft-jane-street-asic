"""Negative controls for the additive repair observer, never a revised old verdict."""
import json
import hashlib
from pathlib import Path
import tempfile
import unittest

from experiments.max31855_repair.audit import audit_lookup, check_manifest, check_pair, check_boot_payload, ROOT
from experiments.max31855_repair.build import apply_exact, sha
from experiments.max31855_repair.lookup_controls import CASES
from experiments.max31855_linux.audit import Checks
from test_max31855_linux_audit import console


def lookup_report():
    cases = []
    for base in ("/tmp", "/dev/shm"):
        for name, files, code, scale in CASES:
            listing = [".", ".."] + [f[0] for f in files]
            observed = dict(before=listing, after=listing, return_code=code,
                            scale=scale, raw320_millidegrees=320 * scale)
            cases.append(dict(files=[list(x) for x in files], name=name, filesystem=base,
                              returncode=0, observed=observed, stderr="", stdout=json.dumps(observed)))
    return dict(schema="max31855-repair-lookup-controls-v1", error_abi="linux", binary_sha256="b" * 64,
                runner_sha256=sha(ROOT / "experiments/max31855_repair/lookup_controls.py"), cases=cases)


class RepairObserverTests(unittest.TestCase):
    def test_boot_payload_substitution_is_rejected_even_with_valid_archive(self):
        def cpio(entries):
            data = bytearray()
            for name, content in list(entries.items()) + [("TRAILER!!!", b"")]:
                fields = [0, 0o100644, 0, 0, 1, 0, len(content), 0, 0, 0, 0, len(name) + 1, 0]
                data.extend(b"070701" + "".join(f"{v:08x}" for v in fields).encode())
                data.extend(name.encode() + b"\0")
                data.extend(b"\0" * (-len(data) % 4))
                data.extend(content)
                data.extend(b"\0" * (-len(data) % 4))
            return bytes(data)
        entries = {name: name.encode() for name in ("iio_generic_buffer", "guest", "kernel_fixture.ko")}
        binaries = {name: hashlib.sha256(content).hexdigest() for name, content in entries.items()}
        valid = Checks()
        check_boot_payload(cpio(entries), binaries, valid.check)
        self.assertEqual(valid.errors, [])
        entries["iio_generic_buffer"] = b"old utility accidentally packed"
        substituted = Checks()
        check_boot_payload(cpio(entries), binaries, substituted.check)
        self.assertEqual(substituted.errors, [{"code": "boot_payload_binary", "binary": "iio_generic_buffer"}])

    def test_real_numeric_repair_preserves_before_disagreement(self):
        result = check_pair(console(displayed="25250 80000"), console(), "room")
        self.assertTrue(result["passed"], result["errors"])

    def test_old_display_is_rejected_as_repair(self):
        result = check_pair(console(displayed="25250 80000"), console(displayed="25250 80000"), "room")
        self.assertFalse(result["passed"])

    def test_raw_mutation_is_not_allowed_to_explain_display_change(self):
        after = console().replace("MX_RAW index=1 bytes=01941400", "MX_RAW index=1 bytes=01951401")
        result = check_pair(console(displayed="25250 80000"), after, "room")
        self.assertIn("before_after_acquisition_differs", [e["code"] for e in result["errors"]])

    def test_missing_fault_indication_is_reported_separately(self):
        before = console("01951401", fault=True, displayed="25250 80000")
        after = console("01951401", fault=True)
        self.assertTrue(check_pair(before, after, "open")["passed"])
        changed = after.replace("MX_GENERIC_END", "FAULT open\nMX_GENERIC_END")
        self.assertFalse(check_pair(before, changed, "open")["passed"])

    def test_lost_barrier_is_not_a_scale_repair(self):
        self.assertFalse(check_pair(console(), console().replace("MX_GENERIC_ENABLE_BARRIER\n", ""), "room")["passed"])

    def test_target_errno_is_linux_independent_of_auditor_host(self):
        expected = {name: code for name, files, code, scale in CASES}
        self.assertEqual(expected["specific_empty"], -61)
        self.assertEqual(expected["specific_oversized"], -75)
        report = lookup_report()
        for case in report["cases"]:
            if case["name"] == "specific_empty":
                case["observed"]["return_code"] = -96  # macOS ENODATA
        self.assertFalse(audit_lookup(report, "b" * 64)["passed"])

    def test_lookup_expected_controls(self):
        self.assertTrue(audit_lookup(lookup_report(), "b" * 64)["passed"])

    def test_lookup_binary_substitution(self):
        self.assertFalse(audit_lookup(lookup_report(), "c" * 64)["passed"])

    def test_lookup_generic_preference_regression(self):
        report = lookup_report()
        report["cases"][0]["observed"]["scale"] = 250
        self.assertFalse(audit_lookup(report, "b" * 64)["passed"])

    def test_missing_malformed_control(self):
        report = lookup_report()
        report["cases"].pop(8)
        self.assertFalse(audit_lookup(report, "b" * 64)["passed"])

    def test_fabricated_success_flag_does_not_override_observation(self):
        report = lookup_report()
        report["cases"][7]["passed"] = True
        report["cases"][7]["observed"]["return_code"] = 0
        self.assertFalse(audit_lookup(report, "b" * 64)["passed"])

    def test_patch_rejects_wrong_context_and_target(self):
        patch = "--- a/iio_utils.c\n+++ b/iio_utils.c\n@@ -1,1 +1,1 @@\n-old\n+new\n"
        self.assertEqual(apply_exact("old\n", patch), "new\n")
        with self.assertRaises(ValueError):
            apply_exact("changed\n", patch)
        with self.assertRaises(ValueError):
            apply_exact("old\n", patch.replace("b/iio_utils.c", "b/another.c"))

    def test_manifest_rejects_path_traversal_and_symlinks(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "valid").write_text("data")
            (root / "linked").symlink_to(root / "valid")
            checks = Checks()
            check_manifest(root, {"../escape": "0" * 64, "linked": sha(root / "valid")}, checks.check, "manifest")
            self.assertEqual(len(checks.errors), 2)


if __name__ == "__main__":
    unittest.main()
