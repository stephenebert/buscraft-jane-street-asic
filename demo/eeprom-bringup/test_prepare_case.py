#!/usr/bin/env python3
"""Offline package checks using explicitly synthetic build artifacts. No devices."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import prepare_case as p

TEST_OUTPUT = None


def save(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory() if TEST_OUTPUT is None else None
        self.root = Path(self.temp.name) if self.temp else TEST_OUTPUT / self._testMethodName
        if not self.temp:
            self.root.mkdir()
        self.build = self.root / "synthetic-build"
        self.build.mkdir()
        (self.build / "firmware").mkdir()
        (self.build / "notices").mkdir()
        self.cases = self.root / "synthetic-cases.json"
        self.cases.write_bytes((HERE / "cases.json").read_bytes())
        self.firmware = {}
        for target in p.EXPECTED_TARGETS:
            for ext in ("elf", "bin", "uf2", "elf.map"):
                name = "firmware/" + target + "." + ext
                (self.build / name).write_bytes(("SYNTHETIC TEST ARTIFACT, NEVER FLASH: " + name + "\n").encode())
                self.firmware[name] = p.sha(self.build / name)
        self.notices = dict(schema="eeprom-bringup-firmware-notices-v1", status="complete",
                            source_revision="a" * 40, firmware_unchanged=True,
                            firmware={Path(k).name: v for k, v in self.firmware.items() if not k.endswith(".map")},
                            files={})
        for name in p.NOTICE_FILES:
            source = self.build / "notices" / name
            source.write_bytes(("SYNTHETIC NOTICE FIXTURE: " + name + "\n").encode())
            self.notices["files"][name] = {"sha256": p.sha(source), "source": "synthetic test"}
        self.report = dict(status="passed", source_commit="a" * 40, targets=sorted(p.EXPECTED_TARGETS),
                           firmware_sha256=self.firmware, source_sha256={p.SOURCE_CASES: p.sha(self.cases)})
        self.refresh()
        self.output = self.root / "case-package"

    def tearDown(self):
        if self.temp:
            self.temp.cleanup()

    def refresh(self):
        save(self.build / "notices/manifest.json", self.notices)
        self.report["notices_manifest_sha256"] = p.sha(self.build / "notices/manifest.json")
        save(self.build / "report.json", self.report)

    def package(self, case="paired_busy", output=None):
        return p.package_case(self.build / "report.json", case, output or self.output, case_manifest=self.cases)

    def reject(self, message):
        with self.assertRaisesRegex((ValueError, FileNotFoundError), message):
            self.package()
        report = json.loads((self.output / "manifest.json").read_text())
        self.assertEqual(report["status"], "error")
        self.assertFalse(report["package_hashes_verified"])
        self.assertFalse(report["device_programmed"])

    def test_every_case_copy_mapping_receipt_and_complete_notices(self):
        original = {str(f.relative_to(self.build)): (p.sha(f), f.stat().st_mtime_ns)
                    for f in self.build.rglob("*") if f.is_file()}
        cases = json.loads(self.cases.read_text())["cases"]
        for case_id, case in cases.items():
            with self.subTest(case=case_id):
                output = self.root / case_id
                manifest = self.package(case_id, output)
                self.assertEqual(manifest["status"], "complete")
                self.assertEqual(manifest["case"], case)
                self.assertEqual(set(manifest["images"]), {"host", "controller", "recorder", "host_calibration"})
                self.assertEqual(manifest["images"]["host"]["target"], case["host_target"])
                self.assertEqual(manifest["images"]["controller"]["target"], case["controller_target"])
                self.assertEqual(manifest["images"]["recorder"]["target"], case["recorder_target"])
                self.assertEqual(manifest["images"]["host_calibration"]["target"], "eeprom_host_probe")
                self.assertEqual(len(list(output.glob("*.uf2"))), 4)
                for name, expected in manifest["files"].items():
                    self.assertEqual(p.sha(output / name), expected)
                for info in manifest["images"].values():
                    self.assertEqual((output / info["path"]).read_bytes(), (self.build / info["source_path"]).read_bytes())
                self.assertEqual({f.name for f in (output / "notices").iterdir()}, p.NOTICE_FILES | {"manifest.json"})
                receipt = json.loads((output / "flash-receipt-template.json").read_text())
                self.assertFalse(receipt["verified"])
                for key in ("actual_flash_performed", "actual_board_revision", "actual_header", "actual_bank_voltage_v"):
                    self.assertIsNone(receipt[key])
                self.assertTrue(all(value is None for value in receipt["ports"].values()))
                self.assertFalse(manifest["device_accessed"])
                self.assertFalse(manifest["physical_acceptance_verified"])
        after = {str(f.relative_to(self.build)): (p.sha(f), f.stat().st_mtime_ns)
                 for f in self.build.rglob("*") if f.is_file()}
        self.assertEqual(original, after)

    def test_missing_requested_uf2(self):
        (self.build / "firmware/eeprom_host_busy.uf2").unlink()
        self.reject("Missing artifact")

    def test_mismatched_requested_uf2(self):
        (self.build / "firmware/eeprom_host_busy.uf2").write_bytes(b"corrupt image")
        self.reject("Firmware digest mismatch")

    def test_other_reported_elf_must_also_match(self):
        (self.build / "firmware/eeprom_recorder.elf").write_bytes(b"corrupt ELF")
        self.reject("Firmware digest mismatch")

    def test_build_not_passed(self):
        self.report["status"] = "incomplete"
        self.refresh()
        self.reject("Build report is not passed")

    def test_build_wrong_targets(self):
        self.report["targets"][-1] = self.report["targets"][0]
        self.refresh()
        self.reject("target inventory")

    def test_case_manifest_not_build_source(self):
        self.cases.write_bytes(self.cases.read_bytes() + b"\n")
        self.reject("Case manifest differs")

    def test_case_role_mismatch(self):
        cases = json.loads(self.cases.read_text())
        cases["cases"]["paired_busy"]["controller_target"] = "eeprom_host_probe"
        save(self.cases, cases)
        self.report["source_sha256"][p.SOURCE_CASES] = p.sha(self.cases)
        self.refresh()
        self.reject("wrong role")

    def test_missing_notice(self):
        (self.build / "notices/GCC-COPYING.RUNTIME").unlink()
        self.reject("Notice folder inventory")

    def test_bad_notice_bytes(self):
        (self.build / "notices/NEWLIB-COPYING.txt").write_bytes(b"not the reviewed terms")
        self.reject("Notice digest mismatch")

    def test_missing_required_notice_in_manifest_and_tree(self):
        del self.notices["files"]["GCC-COPYING3"]
        (self.build / "notices/GCC-COPYING3").unlink()
        self.refresh()
        self.reject("Required license/notice missing")

    def test_unbound_extra_notice_file(self):
        (self.build / "notices/extra.bin").write_bytes(b"unreviewed content")
        self.reject("Notice folder inventory")

    def test_notice_manifest_digest_mismatch(self):
        path = self.build / "notices/manifest.json"
        path.write_bytes(path.read_bytes() + b"\n")
        self.reject("Notice manifest digest differs")

    def test_notice_firmware_inventory_mismatch(self):
        self.notices["firmware"]["eeprom_host_probe.uf2"] = "0" * 64
        self.refresh()
        self.reject("Notice firmware identities disagree")

    def test_notice_commit_mismatch(self):
        self.notices["source_revision"] = "b" * 40
        self.refresh()
        self.reject("Notice source revision differs")

    def test_notice_symlink_refused(self):
        path = self.build / "notices/PROJECT-NOTICE"
        outside = self.root / "outside-notice"
        outside.write_bytes(path.read_bytes())
        path.unlink()
        path.symlink_to(outside)
        self.reject("Symlink artifact refused")

    def test_source_changes_during_copy(self):
        original = p.copy_verified
        def mutate(source, destination, expected):
            if source.name == "eeprom_host_busy.uf2":
                source.write_bytes(b"changed after preflight")
            return original(source, destination, expected)
        with patch.object(p, "copy_verified", side_effect=mutate):
            self.reject("Source changed or differs while copying")

    def test_already_copied_source_changes_before_final_check(self):
        original = p.copy_verified
        changed = False
        def mutate(source, destination, expected):
            nonlocal changed
            original(source, destination, expected)
            if source.name == "eeprom_host_probe.uf2" and not changed:
                (self.build / "firmware/eeprom_host_busy.uf2").write_bytes(b"changed after copy")
                changed = True
        with patch.object(p, "copy_verified", side_effect=mutate):
            self.reject("Input changed during packaging")

    def test_existing_output_preserves_every_file_and_mtime(self):
        self.package()
        before = {str(f.relative_to(self.output)): (p.sha(f), f.stat().st_mtime_ns)
                  for f in self.output.rglob("*") if f.is_file()}
        with patch.object(p, "load_json", side_effect=AssertionError("Should refuse before reading inputs")):
            with self.assertRaises(FileExistsError):
                self.package()
        after = {str(f.relative_to(self.output)): (p.sha(f), f.stat().st_mtime_ns)
                 for f in self.output.rglob("*") if f.is_file()}
        self.assertEqual(before, after)

    def test_dangling_output_symlink_refused(self):
        target = self.root / "must-not-create"
        self.output.symlink_to(target)
        with self.assertRaises(FileExistsError):
            self.package()
        self.assertFalse(target.exists())
        self.assertTrue(self.output.is_symlink())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--output", type=Path)
    args, rest = parser.parse_known_args()
    if args.output:
        TEST_OUTPUT = args.output.resolve()
        TEST_OUTPUT.mkdir(parents=True, exist_ok=False)
    result = unittest.main(argv=[sys.argv[0], *rest], verbosity=2, exit=False).result
    if TEST_OUTPUT:
        save(TEST_OUTPUT / "tests.json", dict(status="passed" if result.wasSuccessful() else "failed",
             tests_run=result.testsRun, failures=[str(t) for t, _ in result.failures], errors=[str(t) for t, _ in result.errors],
             scope="Synthetic fake build files only; not valid firmware and never flashed.", device_accessed=False,
             source_sha256={name: p.sha(HERE / name) for name in ("prepare_case.py", "test_prepare_case.py", "cases.json")}))
    raise SystemExit(0 if result.wasSuccessful() else 1)
