# SPDX-License-Identifier: GPL-2.0-only
"""Integrity, controls, and transport checks for the native excerpt experiment."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments"))
import mcp23017_debugfs_source as experiment


class NativeDebugfsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(tempfile.mkdtemp(prefix="mcp23017-debugfs-tests-", dir=ROOT / "build"))
        cls.output = cls.root / "native"
        cls.source_dir = ROOT / "build/auto-regression-sources"
        cls.license_path = ROOT / "build/application-search-20261002/Linux-GPL-2.0.txt"
        cls.binary, cls.manifest = experiment.build_native(cls.source_dir, cls.license_path, cls.output)
        cls.report = experiment.run_matrix(cls.binary, cls.output)

    def run_case(self, variant="old", dump="dump", event="event", transport="native",
                 model="read_clears_irq", input_text=None):
        command = [str(self.binary), variant, dump, event, transport, model]
        return subprocess.run(command, input=input_text, text=True, capture_output=True, timeout=5)

    def test_predeclared_causal_controls_pass(self):
        self.assertEqual(len(self.report["cases"]), 16)
        self.assertEqual(len(self.report["checks"]), 54)
        self.assertTrue(self.report["passed"])
        self.assertFalse(self.report["full_linux_tested"])
        self.assertFalse(self.report["rtl_tested"])
        self.assertFalse(self.report["comparative_advantage_established"])

    def test_changed_precious_range_is_the_only_driver_difference_used(self):
        before = (self.source_dir / experiment.SOURCES["before_driver"][3]).read_text()
        after = (self.source_dir / experiment.SOURCES["after_driver"][3]).read_text()
        for name in ("mcp_read", "mcp23s08_irq"):
            self.assertEqual(experiment.function(before, name), experiment.function(after, name))
        self.assertNotEqual(experiment.declaration(before, "mcp23x17_precious_range"),
                            experiment.declaration(after, "mcp23x17_precious_range"))

    def test_every_executed_upstream_function_is_byte_identical(self):
        labels = {"regmap.inc": ("regmap", experiment.FILTER_FUNCTIONS),
                  "debugfs.inc": ("debugfs", experiment.DEBUGFS_FUNCTIONS),
                  "driver.inc": ("after_driver", ["mcp_read", "mcp23s08_irq"])}
        for filename, (label, names) in labels.items():
            raw = (self.source_dir / experiment.SOURCES[label][3]).read_text()
            compiled = (self.output / filename).read_text()
            for name in names:
                self.assertIn(experiment.function(raw, name), compiled)
        for filename, digest in self.manifest["excerpts"].items():
            self.assertEqual(hashlib.sha256((self.output / filename).read_bytes()).hexdigest(), digest)

    def test_source_extraction_ignores_comment_and_call_occurrences(self):
        sample = "/*\n * target() is described here.\n */\nstatic int target(void)\n{\n return 3;\n}\nstatic int other(void)\n{\n return target();\n}\n"
        self.assertEqual(experiment.function(sample, "target"), "static int target(void)\n{\n return 3;\n}\n")
        with self.assertRaises(ValueError):
            experiment.function(sample + sample, "target")

    def test_source_hash_mismatch_rejected_before_output_or_compile(self):
        corrupt = self.root / "corrupt"
        corrupt.mkdir()
        for _, _, _, filename in experiment.SOURCES.values():
            shutil.copyfile(self.source_dir / filename, corrupt / filename)
        chosen = corrupt / experiment.SOURCES["before_driver"][3]
        chosen.write_bytes(chosen.read_bytes() + b"\n/* modified */\n")
        output = self.root / "must-not-exist"
        with self.assertRaisesRegex(ValueError, "Source hash mismatch"):
            experiment.build_native(corrupt, self.license_path, output)
        self.assertFalse(output.exists())

    def test_cache_avoids_invented_configuration_bus_reads(self):
        rows = [json.loads(x) for x in self.run_case().stdout.splitlines()]
        reads = [(r["phase"], r["register"]) for r in rows if r["kind"] == "bus_read"]
        self.assertEqual(reads, [("dump", 14), ("dump", 16),
                                 ("handler", 14), ("handler", 16), ("handler", 18)])

    def test_stdio_replies_reproduce_native_old_fixed_and_controls(self):
        for variant, dump, event in [("old", "dump", "event"), ("fixed", "dump", "event"),
                                     ("old", "no_dump", "event"), ("fixed", "dump", "no_event")]:
            native = self.run_case(variant, dump, event)
            self.assertEqual(native.returncode, 0, native.stderr)
            expected = [json.loads(x) for x in native.stdout.splitlines()]
            bus = [r for r in expected if r["kind"] == "bus_read"]
            replies = "".join(f"{r['bytes'][0]} {r['bytes'][1]} {r['irq_after']}\n" for r in bus)
            bridged = self.run_case(variant, dump, event, "stdio", input_text=replies)
            self.assertEqual(bridged.returncode, 0, bridged.stderr)
            rows = [json.loads(x) for x in bridged.stdout.splitlines()]
            requests = [r for r in rows if r["kind"] == "bus_read_request"]
            self.assertEqual([(r["phase"], r["register"], r["count"]) for r in requests],
                             [(r["phase"], r["register"], 2) for r in bus])
            self.assertEqual([r for r in rows if r["kind"] != "bus_read_request"], expected)

    def test_stdio_rejects_missing_malformed_or_out_of_range_data(self):
        for data in ["", "-1 0 1\n", "256 0 1\n", "0 0 2\n", "0 0 1 extra\n", "0 0\n"]:
            result = self.run_case(transport="stdio", input_text=data)
            self.assertEqual(result.returncode, 3)
            self.assertIn("invalid transport reply", result.stderr)
            self.assertNotIn('"kind":"summary"', result.stdout)

    def test_existing_output_is_not_overwritten(self):
        before = (self.output / "manifest.json").read_bytes()
        with self.assertRaises(FileExistsError):
            experiment.build_native(self.source_dir, self.license_path, self.output)
        self.assertEqual((self.output / "manifest.json").read_bytes(), before)

    def test_license_and_corresponding_sources_packaged(self):
        self.assertEqual(experiment.sha((self.output / "LICENSE.GPL-2.0").read_bytes()),
                         experiment.LICENSE_SHA256)
        for info in experiment.SOURCES.values():
            self.assertEqual(experiment.sha((self.output / "upstream" / info[3]).read_bytes()), info[2])
        self.assertIn("Wolfson Microelectronics", (self.output / "ATTRIBUTION.txt").read_text())


if __name__ == "__main__":
    unittest.main()
