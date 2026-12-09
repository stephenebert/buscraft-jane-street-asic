"""Candidate source boundaries and actual native compilation; no network or Docker.

The source fixtures below are authored minimal C, not copied upstream helpers.
Cache identities are substituted only for these isolated tests. Integration runs
must use the real upstream hashes and license enforced by the builder.
"""

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from experiments import at24_candidate_source as builder


HEADER = """/* Synthetic test fixture, not upstream code.
 * Expected attribution marker: Vestas Wind Systems A/S.
 * SPDX-License-Identifier: Apache-2.0
 */
#include <not_actually_compiled.h>
#define OUTSIDE_CONFIG 1
"""
FUNCTIONS = """
static size_t eeprom_at2x_limit_write_count(struct device *dev, off_t offset, size_t len)
{
    (void)dev;
    (void)offset;
    return len;
}

#ifdef CONFIG_EEPROM_AT24
static int eeprom_at24_read(struct device *dev, off_t offset, void *buf, size_t len)
{
    const struct eeprom_at2x_config *config = dev->config_info;
    struct eeprom_at2x_data *data = dev->driver_data;
    uint8_t addr[2];
    sys_put_be16((uint16_t)offset, addr);
    addr[0] = (uint8_t)offset;
    if (k_uptime_get() < 0) {
        k_sleep(K_MSEC(1));
    }
    return i2c_write_read(data->bus_dev, config->bus_addr, addr, 1, buf, len);
}

static int eeprom_at24_write(struct device *dev, off_t offset, const void *buf, size_t len)
{
    const struct eeprom_at2x_config *config = dev->config_info;
    struct eeprom_at2x_data *data = dev->driver_data;
    size_t count = eeprom_at2x_limit_write_count(dev, offset, len);
    uint8_t bytes[2];
    bytes[0] = (uint8_t)offset;
    bytes[1] = *(const uint8_t *)buf;
    int err = i2c_write(data->bus_dev, bytes, 2, config->bus_addr);
    return err < 0 ? err : (int)count;
}
#endif
"""


def sha(data):
    return hashlib.sha256(data).hexdigest()


class At24CandidateSourceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="at24-candidate-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.cache = self.root / "cache"
        self.cache.mkdir()
        self.license = b"Synthetic license fixture, never valid for an actual run.\n"
        (self.cache / "LICENSE.Apache-2.0").write_bytes(self.license)
        self.reference = (HEADER + FUNCTIONS).encode()
        for variant in ("old", "fixed"):
            directory = self.cache / variant
            directory.mkdir()
            (directory / "eeprom_at2x.c").write_bytes(self.reference)
        sources = {variant: dict(info, sha256=sha(self.reference))
                   for variant, info in builder.upstream.SOURCES.items()}
        for target, attribute, value in (
            (builder, "ROOT", self.root),
            (builder.upstream, "SOURCES", sources),
            (builder.upstream, "LICENSE_SHA256", sha(self.license)),
        ):
            patcher = mock.patch.object(target, attribute, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(builder.upstream.urllib.request, "urlopen",
                                    side_effect=AssertionError("Unexpected network"))
        self.network = patcher.start()
        self.addCleanup(patcher.stop)
        self.candidate = self.root / "external-candidate.c"
        self.candidate.write_bytes(self.reference)

    def build(self, name="run"):
        return builder.build_candidate(self.root / "build" / name, self.candidate, self.cache)

    def test_real_external_candidate_compiles_exact_changed_helpers_and_records_scope(self):
        if shutil.which("cc") is None:
            self.skipTest("A local C compiler is required for actual compile coverage")
        changed = self.reference.replace(b"return len;", b"return len > 1 ? 1 : len;")
        self.candidate.write_bytes(changed)
        result = self.build()
        record = result["sources"]["candidate"]
        self.assertEqual(result["status"], "compiled")
        self.assertEqual(record["sha256"], sha(changed))
        self.assertEqual(Path(record["local_source"]).read_bytes(), changed)
        self.assertTrue(record["modified_relative_to_all_references"])
        self.assertEqual(record["matches_complete_reference_sources"], [])
        self.assertNotIn("commit", record)
        self.assertIn("candidate", result["paths"])
        self.assertEqual(sha(Path(result["paths"]["candidate"]).read_bytes()),
                         record["executable_sha256"])
        extracted = Path(record["extracted_source"]).read_bytes()
        for name in builder.upstream.FUNCTIONS:
            text, _ = builder.upstream._extract(changed.decode(), name)
            self.assertIn(text.encode(), extracted)
        self.assertEqual(record["extracted_functions"][0]["matches_reference_helpers"], [])
        self.assertEqual(result, json.loads((self.root / "build/run/manifest.json").read_text()))
        self.assertEqual((self.root / "build/run/at24_driver_shim.c").read_bytes(),
                         builder.upstream.SHIM.read_bytes())
        self.network.assert_not_called()

    def test_missing_or_duplicate_helper_refused_before_compiler(self):
        exact, _ = builder.upstream._extract(self.reference.decode(), builder.upstream.FUNCTIONS[0])
        variants = [self.reference.replace(exact.encode(), b""),
                    self.reference + exact.encode()]
        with mock.patch.object(builder.shutil, "which") as compiler:
            for index, candidate in enumerate(variants):
                self.candidate.write_bytes(candidate)
                with self.assertRaisesRegex(RuntimeError, "Expected one exact upstream function"):
                    self.build(str(index))
            compiler.assert_not_called()

    def test_outside_macros_guards_types_includes_and_extra_functions_are_refused(self):
        variants = [
            self.reference.replace(b"#define OUTSIDE_CONFIG 1", b"#define OUTSIDE_CONFIG 2"),
            self.reference.replace(b"#ifdef CONFIG_EEPROM_AT24", b"#if 0"),
            self.reference.replace(b"not_actually_compiled.h", b"different.h"),
            self.reference + b"struct added_layout { long flag; };\n",
            self.reference + b"static int ignored_function(void) { return 0; }\n",
        ]
        with mock.patch.object(builder.shutil, "which") as compiler:
            for index, candidate in enumerate(variants):
                self.candidate.write_bytes(candidate)
                with self.assertRaisesRegex(ValueError, "Unsupported edits outside"):
                    self.build(str(index))
            compiler.assert_not_called()

    def test_preprocessor_body_and_alternate_directive_spellings_are_refused(self):
        with mock.patch.object(builder.shutil, "which") as compiler:
            for index, introducer in enumerate((b"#", b"%:", b"??=")):
                self.candidate.write_bytes(self.reference.replace(
                    b"    return len;", introducer + b"define SIZE 1\n    return SIZE;"))
                with self.assertRaisesRegex(ValueError, "Preprocessor syntax"):
                    self.build(str(index))
            compiler.assert_not_called()

    def test_invalid_license_refused_before_compiler(self):
        (self.cache / "LICENSE.Apache-2.0").write_bytes(b"Wrong license")
        with mock.patch.object(builder.shutil, "which") as compiler:
            with self.assertRaisesRegex(RuntimeError, "Offline source hash mismatch"):
                self.build()
            compiler.assert_not_called()

    def test_incompatible_candidate_rejected_by_actual_compiler_and_log_preserved(self):
        if shutil.which("cc") is None:
            self.skipTest("A local C compiler is required for actual compile coverage")
        self.candidate.write_bytes(self.reference.replace(b"return len;", b"return dev->unsupported_field;"))
        with self.assertRaisesRegex(RuntimeError, "Candidate helper compilation failed"):
            self.build()
        result = json.loads((self.root / "build/run/manifest.json").read_text())
        self.assertEqual(result["status"], "compile-failed")
        self.assertNotEqual(result["compile_returncode"], 0)
        self.assertNotIn("candidate", result["paths"])
        self.assertIn("unsupported_field", (self.root / "build/run/candidate/compiler.log").read_text())

    def test_changed_helper_call_signature_rejected_by_actual_compiler(self):
        if shutil.which("cc") is None:
            self.skipTest("A local C compiler is required for actual compile coverage")
        self.candidate.write_bytes(self.reference.replace(
            b"eeprom_at24_read(struct device *dev, off_t offset, void *buf, size_t len)",
            b"eeprom_at24_read(struct device *dev, off_t offset, void *buf, size_t len, int extra)"))
        with self.assertRaisesRegex(RuntimeError, "Candidate helper compilation failed"):
            self.build()
        self.assertEqual(json.loads((self.root / "build/run/manifest.json").read_text())["status"],
                         "compile-failed")

    def test_compile_timeout_preserves_partial_log_and_failure_manifest(self):
        if shutil.which("cc") is None:
            self.skipTest("Compiler identity is needed for this timeout control")
        with mock.patch.object(builder.subprocess, "check_output", return_value="Synthetic cc identity"), \
                mock.patch.object(builder.subprocess, "run", side_effect=subprocess.TimeoutExpired(
                    cmd="cc", timeout=30, output=b"partial diagnostic\n")):
            with self.assertRaisesRegex(RuntimeError, "Candidate compilation timed out"):
                self.build()
        result = json.loads((self.root / "build/run/manifest.json").read_text())
        self.assertEqual(result["status"], "compile-timeout")
        self.assertTrue(result["timed_out"])
        self.assertEqual((self.root / "build/run/candidate/compiler.log").read_text(), "partial diagnostic\n")


if __name__ == "__main__":
    unittest.main()
