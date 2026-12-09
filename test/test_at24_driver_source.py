"""Exercise source transport and hash gates without network or a C toolchain.

Small synthetic upstream files and a fake compiler keep these tests independent
of previous build products. They test source handling, not native driver behavior.
"""

import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]


def digest(data):
    return hashlib.sha256(data).hexdigest()


class At24DriverSourceTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location(
            "at24_source_under_test", ROOT / "experiments/at24_driver_source.py")
        self.builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.builder)
        temporary = tempfile.TemporaryDirectory(prefix="at24-source-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.cache = self.root / "cache"
        self.cache.mkdir()
        self.payloads = {"LICENSE.Apache-2.0": b"Synthetic license fixture.\n"}
        for index, variant in enumerate(("old", "fixed")):
            functions = ["static int " + name + "(void)\n{\n\treturn "
                         + str(index) + ";\n}\n" for name in self.builder.FUNCTIONS]
            self.payloads[variant + "/eeprom_at2x.c"] = (
                "/* Copyright (c) 2019 Vestas Wind Systems A/S.\n"
                " * Synthetic test fixture, not upstream driver code. */\n\n"
                + "\n".join(functions)).encode("utf-8")
        for name, data in self.payloads.items():
            path = self.cache / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(data)
        shim = self.root / "shim.c"
        shim.write_bytes(b"/* synthetic shim fixture */\n")
        compiler = self.root / "cc"
        compiler.write_bytes(b"synthetic compiler identity\n")
        sources = {variant: dict(info, sha256=digest(
            self.payloads[variant + "/eeprom_at2x.c"]))
                   for variant, info in self.builder.SOURCES.items()}

        def patch(target, name, **kwargs):
            patcher = mock.patch.object(target, name, **kwargs)
            result = patcher.start()
            self.addCleanup(patcher.stop)
            return result

        patch(self.builder, "ROOT", new=self.root)
        patch(self.builder, "SHIM", new=shim)
        patch(self.builder, "SOURCES", new=sources)
        patch(self.builder, "LICENSE_SHA256",
              new=digest(self.payloads["LICENSE.Apache-2.0"]))
        self.which = patch(self.builder.shutil, "which", return_value=str(compiler))
        self.version = patch(self.builder.subprocess, "check_output",
                             return_value="synthetic cc 1\n")

        def compile_fixture(command, **kwargs):
            Path(command[command.index("-o") + 1]).write_bytes(b"synthetic executable\n")
            return subprocess.CompletedProcess(command, 0, stdout="")

        self.compile = patch(self.builder.subprocess, "run", side_effect=compile_fixture)
        self.network = patch(self.builder.urllib.request, "urlopen",
                             side_effect=AssertionError("Unexpected network request"))

    def assert_copied_sources(self, output, manifest):
        self.assertEqual(json.loads((output / "manifest.json").read_text()), manifest)
        for name, data in self.payloads.items():
            self.assertEqual((output / name).read_bytes(), data)
        for variant in ("old", "fixed"):
            info = manifest["sources"][variant]
            self.assertEqual(info["sha256"], digest(self.payloads[variant + "/eeprom_at2x.c"]))
            self.assertEqual(info["local_source"], str(output / variant / "eeprom_at2x.c"))
            self.assertEqual(len(info["extracted_functions"]), 3)
            self.assertTrue(all(row["body_modified"] is False
                                for row in info["extracted_functions"]))
            self.assertEqual(Path(manifest["paths"][variant]).read_bytes(),
                             b"synthetic executable\n")
        self.assertEqual(self.compile.call_count, 2)

    def test_explicit_cache_copies_verified_bytes_without_network(self):
        output = self.root / "build" / "offline"
        manifest = self.builder.build_drivers(output, source_dir=self.cache)
        self.assert_copied_sources(output, manifest)
        self.assertEqual(manifest["source_input"],
                         {"mode": "offline", "directory": str(self.cache.resolve())})
        self.network.assert_not_called()

    def test_each_missing_cache_input_refuses_before_any_compiler_or_network(self):
        for index, name in enumerate(self.payloads):
            with self.subTest(name=name):
                path = self.cache / name
                path.unlink()
                try:
                    with self.assertRaises(FileNotFoundError):
                        self.builder.build_drivers(self.root / "build" / str(index),
                                                   source_dir=self.cache)
                finally:
                    path.write_bytes(self.payloads[name])
        self.which.assert_not_called()
        self.version.assert_not_called()
        self.compile.assert_not_called()
        self.network.assert_not_called()

    def test_each_changed_cache_input_refuses_before_any_compiler_or_network(self):
        for index, name in enumerate(self.payloads):
            with self.subTest(name=name):
                path = self.cache / name
                path.write_bytes(self.payloads[name] + b"changed\n")
                try:
                    with self.assertRaisesRegex(RuntimeError, "Offline source hash mismatch"):
                        self.builder.build_drivers(self.root / "build" / str(index),
                                                   source_dir=self.cache)
                finally:
                    path.write_bytes(self.payloads[name])
        self.which.assert_not_called()
        self.version.assert_not_called()
        self.compile.assert_not_called()
        self.network.assert_not_called()

    def test_default_downloads_the_same_pinned_inputs_and_builds_both_variants(self):
        base = "https://raw.githubusercontent.com/zephyrproject-rtos/zephyr/"
        responses = {base + self.builder.FIX + "/LICENSE": self.payloads["LICENSE.Apache-2.0"]}
        responses.update({base + info["commit"] + "/" + self.builder.UPSTREAM_PATH:
                          self.payloads[variant + "/eeprom_at2x.c"]
                          for variant, info in self.builder.SOURCES.items()})

        def download(url, timeout):
            self.assertEqual(timeout, 30)
            return io.BytesIO(responses[url])

        self.network.side_effect = download
        output = self.root / "build" / "online"
        manifest = self.builder.build_drivers(output)
        self.assert_copied_sources(output, manifest)
        self.assertEqual(manifest["source_input"], {"mode": "download", "directory": None})
        self.assertEqual(self.network.call_count, 3)
        self.assertEqual({call.args[0] for call in self.network.call_args_list}, set(responses))


if __name__ == "__main__":
    unittest.main()
