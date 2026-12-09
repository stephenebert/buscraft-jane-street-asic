# SPDX-License-Identifier: Apache-2.0
"""A review packet must reject missing snapshots and changed saved outcomes."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.package_bug_review import (
    BASELINE, EVIDENCE, INTERMEDIATE, RESULT, RUNS, audit_packet,
    check_capture, checked_map, check_outcomes, corpus_files,
)


def digest(data):
    return hashlib.sha256(data).hexdigest()


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.evidence = self.root / EVIDENCE
        self.closure = {"file%02d.py" % n: digest(b"# source\n") for n in range(27)}
        for run in RUNS + INTERMEDIATE:
            self.write(EVIDENCE + "/" + run + "/sources.json", self.closure)
            for name in self.closure:
                self.write(EVIDENCE + "/" + run + "/source/" + name, b"# source\n")
        self.write(EVIDENCE + "/final-source/controller.py", b"# repaired\n")
        self.write(EVIDENCE + "/raw.log", b"original failure\n")
        self.result = {
            "status": "fixed_and_verified_locally", "frozen_hardware_baseline": BASELINE,
            "production_rtl_modified": False, "controller_runtime_runs": dict.fromkeys(RUNS, {}),
            "source_sha256": {"controller.py": digest(b"# repaired\n")},
            "evidence_files": {EVIDENCE + "/raw.log": digest(b"original failure\n")},
            "committed": False, "pushed": False,
        }
        self.save_result()

    def write(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value if isinstance(value, bytes) else json.dumps(value).encode())

    def save_result(self):
        self.write(RESULT, self.result)

    def test_complete_capture_preserves_historical_metadata(self):
        before = (self.root / RESULT).read_bytes()
        result, closure = check_capture(self.root, self.root)
        self.assertEqual(closure, self.closure)
        self.assertFalse(result["pushed"])
        self.assertEqual((self.root / RESULT).read_bytes(), before)

    def test_changed_original_failure_rejected(self):
        self.write(EVIDENCE + "/raw.log", b"now passed\n")
        with self.assertRaisesRegex(ValueError, "Saved evidence differs"):
            check_capture(self.root, self.root)

    def test_missing_final_snapshot_rejected(self):
        (self.evidence / RUNS[1] / "source/file03.py").unlink()
        with self.assertRaisesRegex(ValueError, "Missing regular file"):
            check_capture(self.root, self.root)

    def test_changed_final_snapshot_rejected(self):
        self.write(EVIDENCE + "/" + RUNS[2] + "/source/file03.py", b"# changed\n")
        with self.assertRaisesRegex(ValueError, "Saved evidence differs"):
            check_capture(self.root, self.root)

    def test_mismatched_final_closure_rejected(self):
        changed = dict(self.closure, extra=digest(b"x"))
        self.write(EVIDENCE + "/" + RUNS[2] + "/sources.json", changed)
        with self.assertRaisesRegex(ValueError, "closures differ"):
            check_capture(self.root, self.root)

    def test_missing_intermediate_snapshot_rejected(self):
        (self.evidence / INTERMEDIATE[0] / "source/file05.py").unlink()
        with self.assertRaisesRegex(ValueError, "Missing regular file"):
            check_capture(self.root, self.root)

    def test_changed_hardware_identity_rejected(self):
        self.result["frozen_hardware_baseline"] = "0" * 40
        self.save_result()
        with self.assertRaisesRegex(ValueError, "identity"):
            check_capture(self.root, self.root)

    def test_missing_final_runtime_rejected(self):
        self.result["controller_runtime_runs"].pop(RUNS[0])
        self.save_result()
        with self.assertRaisesRegex(ValueError, "three final"):
            check_capture(self.root, self.root)

    def test_escaping_receipt_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unsafe"):
            checked_map(self.root, {"../outside": "0" * 64})

    def test_linked_snapshot_rejected(self):
        path = self.evidence / RUNS[0] / "source/file03.py"
        path.unlink()
        path.symlink_to(self.evidence / RUNS[1] / "source/file03.py")
        with self.assertRaisesRegex(ValueError, "Linked"):
            check_capture(self.root, self.root)

    def test_corpus_includes_failed_sources_but_excludes_caches(self):
        self.write(EVIDENCE + "/controller/attempted-close-fix/loader.py", b"# rejected fix")
        self.write(EVIDENCE + "/venv/site-packages/unrelated.py", b"cached dependency")
        self.write(EVIDENCE + "/rtl/__pycache__/x.pyc", b"cache")
        self.write(EVIDENCE + "/" + RUNS[0] + "/sim_build/sim.vvp", b"generated")
        included, excluded = corpus_files(self.root)
        self.assertIn(EVIDENCE + "/controller/attempted-close-fix/loader.py", included)
        self.assertIn(EVIDENCE + "/" + INTERMEDIATE[0] + "/source/file03.py", included)
        self.assertFalse(any("venv/" in n or "__pycache__" in n for n in included))
        self.assertIn(EVIDENCE + "/" + RUNS[0] + "/sim_build/sim.vvp", excluded)
        self.assertEqual(excluded[EVIDENCE + "/" + RUNS[0] + "/sim_build/sim.vvp"]["sha256"], digest(b"generated"))

    def test_linked_corpus_entry_rejected(self):
        (self.evidence / "shortcut").symlink_to(self.evidence / "raw.log")
        with self.assertRaisesRegex(ValueError, "Linked audit"):
            corpus_files(self.root)


class OutcomeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.path = self.root / "tests.xml"

    def result(self, rows):
        self.path.write_text("<testsuite>" + "".join(rows) + "</testsuite>")
        return {"software_regression": {"passed": 448, "failures": 0, "errors": 0, "skips": 0,
            "junit": {"path": "tests.xml", "sha256": digest(self.path.read_bytes())}}}

    def test_short_regression_rejected_before_pin_audit(self):
        result = self.result(["<testcase/>" for _ in range(447)])
        with patch("experiments.micropython_controller.audit.audit") as runtime:
            with self.assertRaisesRegex(ValueError, "regression is incomplete"):
                check_outcomes(result, self.root)
            runtime.assert_not_called()

    def test_failure_error_and_skip_rejected_despite_claimed_pass(self):
        for marker in ("failure", "error", "skipped"):
            with self.subTest(marker=marker):
                result = self.result(["<testcase/>" for _ in range(447)] +
                                     ["<testcase><%s/></testcase>" % marker])
                with self.assertRaisesRegex(ValueError, "regression is incomplete"):
                    check_outcomes(result, self.root)

    def test_changed_junit_rejected(self):
        result = self.result(["<testcase/>" for _ in range(448)])
        self.path.write_text("<testsuite/>")
        with self.assertRaisesRegex(ValueError, "JUnit checksum"):
            check_outcomes(result, self.root)


class ExtractedInventoryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.payload = self.root / "trace.json"
        self.payload.write_bytes(b"[]\n")
        self.payload.chmod(0o644)
        manifest = {"schema": "buscraft-bug-review-files-v1", "files": {
            "trace.json": {"bytes": 3, "sha256": digest(b"[]\n"), "mode": 0o644}}}
        (self.root / "MANIFEST.json").write_text(json.dumps(manifest))

    def test_extra_file_rejected(self):
        (self.root / "extra").write_text("unbound")
        with self.assertRaisesRegex(ValueError, "inventory"):
            audit_packet(self.root)

    def test_missing_file_rejected(self):
        self.payload.unlink()
        with self.assertRaisesRegex(ValueError, "inventory"):
            audit_packet(self.root)

    def test_changed_payload_rejected(self):
        self.payload.write_bytes(b"{}\n")
        with self.assertRaisesRegex(ValueError, "bytes differ"):
            audit_packet(self.root)

    def test_changed_executable_mode_rejected(self):
        self.payload.chmod(0o755)
        with self.assertRaisesRegex(ValueError, "mode differs"):
            audit_packet(self.root)

    def test_linked_payload_rejected(self):
        self.payload.unlink()
        self.payload.symlink_to(self.root / "MANIFEST.json")
        with self.assertRaisesRegex(ValueError, "Linked"):
            audit_packet(self.root)


if __name__ == "__main__":
    unittest.main()
