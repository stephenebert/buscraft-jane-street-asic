# SPDX-License-Identifier: Apache-2.0
"""Reject incomplete results and altered saved observations in review packets."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from tools.package_review_followup import (
    BASELINE, EVIDENCE, RUNS, audit_packet, check_broad, check_capture,
    checked_map, junit_passes,
)


def digest(value):
    return hashlib.sha256(value).hexdigest()


class PacketTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, name, value):
        target = self.root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(value if isinstance(value, bytes) else json.dumps(value).encode())
        return target

    def test_junit_rejects_each_nonpassing_outcome(self):
        for tag in ("failure", "error", "skipped"):
            with self.subTest(tag=tag):
                path = self.write("tests.xml", ("<testsuite><testcase><%s/></testcase></testsuite>" % tag).encode())
                with self.assertRaisesRegex(ValueError, "failing JUnit"):
                    junit_passes(path)

    def test_empty_junit_rejected(self):
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            junit_passes(self.write("tests.xml", b"<testsuite/>"))

    def test_error_in_suite_totals_rejected(self):
        with self.assertRaisesRegex(ValueError, "suite totals"):
            junit_passes(self.write("tests.xml", b'<testsuite errors="1"><testcase/></testsuite>'))

    def test_valid_junit_counts_cases(self):
        self.assertEqual(junit_passes(self.write("tests.xml", b"<testsuite><testcase/><testcase/></testsuite>")), 2)

    def capture(self):
        closure = {"code%02d.py" % i: digest(b"code") for i in range(27)}
        for run in RUNS:
            self.write(EVIDENCE + "/" + run + "/sources.json", closure)
            for name in closure:
                self.write(EVIDENCE + "/" + run + "/source/" + name, b"code")
        self.write("capture/code.py", b"captured")
        self.write(EVIDENCE + "/original-failure.log", b"failure")
        return {"schema": "implementation-review-followup-v1", "status": "fixed_and_verified_locally",
                "frozen_hardware_baseline": BASELINE, "production_rtl_modified": False,
                "source_sha256": {"code.py": digest(b"captured")},
                "receipt": {"path": EVIDENCE + "/original-failure.log", "sha256": digest(b"failure")}}

    def test_complete_capture_does_not_rewrite_original(self):
        result = self.capture()
        self.assertEqual(len(check_capture(result, self.root, self.root / "capture")), 27)
        self.assertEqual((self.root / EVIDENCE / "original-failure.log").read_bytes(), b"failure")

    def test_changed_original_failure_rejected(self):
        result = self.capture()
        self.write(EVIDENCE + "/original-failure.log", b"passed")
        with self.assertRaisesRegex(ValueError, "Receipt differs"):
            check_capture(result, self.root, self.root / "capture")

    def test_changed_captured_source_rejected(self):
        result = self.capture()
        self.write("capture/code.py", b"later")
        with self.assertRaisesRegex(ValueError, "Saved bytes differ"):
            check_capture(result, self.root, self.root / "capture")

    def test_missing_runtime_snapshot_rejected(self):
        result = self.capture()
        (self.root / EVIDENCE / RUNS[1] / "source/code03.py").unlink()
        with self.assertRaisesRegex(ValueError, "Missing regular"):
            check_capture(result, self.root, self.root / "capture")

    def test_wrong_hardware_identity_rejected(self):
        result = self.capture()
        result["production_rtl_modified"] = True
        with self.assertRaisesRegex(ValueError, "Wrong capture"):
            check_capture(result, self.root, self.root / "capture")

    def test_path_escape_and_symlink_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unsafe"):
            checked_map(self.root, {"../escape": "0" * 64})
        self.write("target", b"x")
        (self.root / "linked").symlink_to(self.root / "target")
        with self.assertRaisesRegex(ValueError, "Linked"):
            checked_map(self.root, {"linked": digest(b"x")})

    def broad(self):
        modules = [{"path": "test/test_%03d.py" % i, "kind": "pytest", "sha256": digest(b"code")} for i in range(110)]
        rows = []
        for i, module in enumerate(modules):
            count = 15 if i < 14 else 14
            folder = module["path"][:-3].replace("/", "__")
            self.write(folder + "/run.log", b"passed")
            self.write(folder + "/junit.xml", ("<testsuite>" + "<testcase/>" * count + "</testsuite>").encode())
            rows.append(dict(module, status="passed", returncode=0, cases=count, passed=count, failures=[], errors=[], skips=[]))
        sources = {"tracked_file_sha256": {"code.py": digest(b"code")}, "explicitly_included_file_sha256": {}}
        excluded = [{"path": "test/test_sim_%03d.py" % i, "kind": "simulator", "reason": "Needs simulator fixture"} for i in range(45)]
        report = {"status": "passed", "source_changes_during_run": [], "source_before": sources,
                  "source_after": sources, "modules": modules + excluded, "runs": rows, "excluded": excluded,
                  "totals": dict(cases=1554, passed=1554, failures=0, errors=0, skips=0)}
        self.write("report.json", report)
        return report

    def test_broad_recounts_all_underlying_results(self):
        self.broad()
        self.assertEqual(check_broad(self.root)["totals"]["passed"], 1554)

    def test_broad_missing_and_repeated_module_rejected(self):
        report = self.broad()
        report["runs"].pop()
        self.write("report.json", report)
        with self.assertRaisesRegex(ValueError, "Missing or repeated"):
            check_broad(self.root)
        report["runs"].append(report["runs"][0])
        self.write("report.json", report)
        with self.assertRaisesRegex(ValueError, "Missing or repeated"):
            check_broad(self.root)

    def test_false_pass_summary_cannot_hide_skip(self):
        self.broad()
        self.write("test__test_000/junit.xml", b"<testsuite><testcase><skipped/></testcase></testsuite>")
        with self.assertRaisesRegex(ValueError, "failing JUnit"):
            check_broad(self.root)

    def test_false_pass_summary_cannot_hide_short_result(self):
        self.broad()
        self.write("test__test_000/junit.xml", b"<testsuite><testcase/></testsuite>")
        with self.assertRaisesRegex(ValueError, "Module count differs"):
            check_broad(self.root)

    def test_changed_source_during_broad_rejected(self):
        report = self.broad()
        report["source_after"] = {"tracked_file_sha256": {"code.py": "0" * 64}, "explicitly_included_file_sha256": {}}
        self.write("report.json", report)
        with self.assertRaisesRegex(ValueError, "Broad source hashes differ"):
            check_broad(self.root)

    def test_silent_exclusion_rejected(self):
        report = self.broad()
        report["excluded"][0]["reason"] = ""
        self.write("report.json", report)
        with self.assertRaisesRegex(ValueError, "Undocumented exclusion"):
            check_broad(self.root)

    def inventory(self):
        self.write("payload", b"x").chmod(0o644)
        self.write("MANIFEST.json", {"schema": "buscraft-review-followup-files-v1", "files": {
            "payload": {"bytes": 1, "sha256": digest(b"x"), "mode": 0o644}}})

    def test_unbound_extracted_file_rejected(self):
        self.inventory()
        self.write("extra", b"x")
        with self.assertRaisesRegex(ValueError, "inventory"):
            audit_packet(self.root)

    def test_changed_extracted_bytes_rejected(self):
        self.inventory()
        self.write("payload", b"y")
        with self.assertRaisesRegex(ValueError, "bytes differ"):
            audit_packet(self.root)

    def test_changed_extracted_mode_rejected(self):
        self.inventory()
        (self.root / "payload").chmod(0o755)
        with self.assertRaisesRegex(ValueError, "mode differs"):
            audit_packet(self.root)


if __name__ == "__main__":
    unittest.main()
