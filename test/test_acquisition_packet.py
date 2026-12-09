"""External archive pin and complete inventory are required before re-auditing."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from tools.check_acquisition_packet import check, check_manifest, extract_packet, sha


class PacketChecks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def packet(self, extra=None):
        payload = b"actual observation\n"
        manifest = {"files": {"samples.csv": {"bytes": len(payload),
                    "sha256": hashlib.sha256(payload).hexdigest()}}}
        path = self.root / "packet.tar.gz"
        with tarfile.open(path, "w:gz") as bundle:
            for name, data in [("capture/samples.csv", payload),
                               ("capture/packet-manifest.json", json.dumps(manifest).encode())]:
                member = tarfile.TarInfo(name); member.size = len(data)
                bundle.addfile(member, io.BytesIO(data))
            if extra is not None:
                bundle.addfile(extra, io.BytesIO(b"x") if extra.isfile() else None)
        return path

    def restored(self):
        archive = self.packet()
        return extract_packet(archive, self.root / "out", sha(archive), "capture")

    def test_valid_inventory(self):
        self.assertEqual(check_manifest(self.restored()), 1)

    def test_external_pin_rejects_coherent_rewrite(self):
        archive = self.packet(); original = sha(archive)
        archive.write_bytes(archive.read_bytes() + b"new archive bytes")
        with self.assertRaisesRegex(ValueError, "repository pin"):
            extract_packet(archive, self.root / "out", original, "capture")
        self.assertFalse((self.root / "out").exists())

    def test_missing_manifest(self):
        folder = self.restored(); (folder / "packet-manifest.json").unlink()
        with self.assertRaisesRegex(ValueError, "manifest missing"):
            check_manifest(folder)

    def test_missing_or_extra_file(self):
        folder = self.restored(); (folder / "samples.csv").unlink()
        with self.assertRaisesRegex(ValueError, "inventory"):
            check_manifest(folder)
        (folder / "samples.csv").write_bytes(b"actual observation\n")
        (folder / "unrecorded.log").write_bytes(b"unexpected")
        with self.assertRaisesRegex(ValueError, "inventory"):
            check_manifest(folder)

    def test_same_length_changed_file(self):
        folder = self.restored(); (folder / "samples.csv").write_bytes(b"edited observation\n")
        with self.assertRaisesRegex(ValueError, "hash differs"):
            check_manifest(folder)

    def test_no_overwrite(self):
        archive = self.packet(); destination = self.root / "out"; destination.mkdir()
        with self.assertRaisesRegex(ValueError, "already exists"):
            extract_packet(archive, destination, sha(archive), "capture")

    def test_path_escape_rejected(self):
        entry = tarfile.TarInfo("capture/../outside"); entry.size = 1
        archive = self.packet(entry)
        with self.assertRaisesRegex(ValueError, "unsafe member"):
            extract_packet(archive, self.root / "out", sha(archive), "capture")
        self.assertFalse((self.root / "out").exists())

    def test_symlink_rejected(self):
        entry = tarfile.TarInfo("capture/link"); entry.type = tarfile.SYMTYPE; entry.linkname = "/tmp"
        archive = self.packet(entry)
        with self.assertRaisesRegex(ValueError, "links"):
            extract_packet(archive, self.root / "out", sha(archive), "capture")

    def test_reaudit_cannot_rewrite_file_and_manifest_together(self):
        archive = self.packet()
        pin = (archive.name, sha(archive), "capture", False)
        def altered_verifier(folder, **kwargs):
            payload = b"coherently altered observation\n"
            (folder / "samples.csv").write_bytes(payload)
            manifest = {"files": {"samples.csv": {"bytes": len(payload),
                        "sha256": hashlib.sha256(payload).hexdigest()}}}
            (folder / "packet-manifest.json").write_text(json.dumps(manifest))
            return {"cases": []}
        with patch.dict("tools.check_acquisition_packet.PACKETS", {"fresh-runtime": pin}), \
             patch("experiments.reply_sequence_acquisition.verify.verify", altered_verifier):
            with self.assertRaisesRegex(ValueError, "changed the captured manifest"):
                check("fresh-runtime", self.root / "out", archive)

    def test_cli_pin_enforced_under_optimization(self):
        archive = self.packet()
        result = subprocess.run([sys.executable, "-B", "-O", "tools/check_acquisition_packet.py",
                                 "--archive", str(archive), "--output", str(self.root / "out")],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("repository pin", result.stderr)
        self.assertFalse((self.root / "out").exists())


if __name__ == "__main__":
    unittest.main()
