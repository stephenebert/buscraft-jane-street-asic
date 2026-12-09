# SPDX-License-Identifier: Apache-2.0
"""Malformed controller packets must fail before extraction or execution."""
import hashlib
import json
from pathlib import Path
import stat
import tempfile
import unittest
import warnings
import zipfile

from tools.package_controller_review import PROBE, VM_SHA, probe_record, verify


class ControllerPacketTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "packet.zip"

    def packet(self, name="evidence/trace.json", data=b"{}\n", recorded=b"{}\n",
               mode=stat.S_IFREG | 0o644, duplicate=False, unlisted=False):
        manifest = {"files": {name: {
            "bytes": len(recorded), "sha256": hashlib.sha256(recorded).hexdigest(),
            "mode": 0o644, "origin": "test fixture"}}}
        with zipfile.ZipFile(self.path, "w") as archive:
            for item, content, permissions in ((name, data, mode),
                    ("MANIFEST.json", json.dumps(manifest).encode(), stat.S_IFREG | 0o644)):
                info = zipfile.ZipInfo(item)
                info.create_system = 3
                info.external_attr = permissions << 16
                archive.writestr(info, content)
            if duplicate:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", UserWarning)
                    archive.writestr(name, data)
            if unlisted:
                info = zipfile.ZipInfo("extra.json")
                info.create_system = 3
                info.external_attr = (stat.S_IFREG | 0o644) << 16
                archive.writestr(info, b"{}")

    def test_valid_packet(self):
        self.packet()
        self.assertTrue(verify(self.path)["verified"])

    def test_changed_observation(self):
        self.packet(data=b"[]\n")
        with self.assertRaisesRegex(ValueError, "checksum"):
            verify(self.path)

    def test_escaped_name(self):
        self.packet(name="../trace.json")
        with self.assertRaisesRegex(ValueError, "Unsafe"):
            verify(self.path)

    def test_link_rejected(self):
        self.packet(mode=stat.S_IFLNK | 0o644)
        with self.assertRaisesRegex(ValueError, "Nonregular"):
            verify(self.path)

    def test_undeclared_executable(self):
        self.packet(mode=stat.S_IFREG | 0o755)
        with self.assertRaisesRegex(ValueError, "mode"):
            verify(self.path)

    def test_duplicate_rejected(self):
        self.packet(duplicate=True)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            verify(self.path)

    def test_extra_member_rejected(self):
        self.packet(unlisted=True)
        with self.assertRaisesRegex(ValueError, "inventory"):
            verify(self.path)


class MemoryHelperEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.folder = self.root / PROBE
        self.source = self.folder / "source/demo/asic-bringup/memory_check.py"
        self.source.parent.mkdir(parents=True)
        self.source.write_bytes(b"# fixture\n")
        self.execution = {"exit_code": 0, "sources_unchanged": True,
                          "unit_tests_exit": 0, "unit_tests": 7,
                          "actual_board_run": False, "runtime_sha256": VM_SHA,
                          "command": ["micropython", "-X", "heapsize=128K"]}
        self.observation = {"status": "completed", "implementation": "micropython",
                            "board_qualification": False, "rp2_port_observed": False,
                            "sdk_module_already_loaded": False,
                            "reserve_requested": 2048, "reserve_obtained": 2048}
        self.write("source-manifest.json", {"demo/asic-bringup/memory_check.py":
                   hashlib.sha256(self.source.read_bytes()).hexdigest()})
        self.write("execution.json", self.execution)
        self.write("micropython.log", self.observation)

    def write(self, name, value):
        (self.folder / name).write_text(json.dumps(value))

    def test_helper_is_separate_and_not_board_qualification(self):
        result = probe_record(self.root)
        self.assertFalse(result["actual_board_run"])
        self.assertIn("helper-only", result["scope"])

    def test_changed_helper_source_rejected(self):
        self.source.write_bytes(b"# changed\n")
        with self.assertRaisesRegex(ValueError, "source differs"):
            probe_record(self.root)

    def test_board_claim_rejected(self):
        self.observation["board_qualification"] = True
        self.write("micropython.log", self.observation)
        with self.assertRaisesRegex(ValueError, "scope differs"):
            probe_record(self.root)

    def test_different_heap_rejected(self):
        self.execution["command"][-1] = "heapsize=256K"
        self.write("execution.json", self.execution)
        with self.assertRaisesRegex(ValueError, "heap differs"):
            probe_record(self.root)


if __name__ == "__main__":
    unittest.main()
