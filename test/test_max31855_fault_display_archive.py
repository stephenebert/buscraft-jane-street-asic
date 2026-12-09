"""Archive security controls for the new additive evidence lane."""
import io
from pathlib import Path
import tarfile
import tempfile
import unittest

from experiments.max31855_fault_display.package import PREFIX, safe_extract


class FaultDisplayArchiveTests(unittest.TestCase):
    def test_regular_file_round_trip(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with tarfile.open(root / "good.tgz", "w:gz") as tar:
                info = tarfile.TarInfo(PREFIX + "/receipt.json")
                info.size = 2
                tar.addfile(info, io.BytesIO(b"{}"))
            restored = safe_extract(root / "good.tgz", root / "restored")
            self.assertEqual((restored / "receipt.json").read_bytes(), b"{}")

    def test_unsafe_archive_members_are_rejected(self):
        for kind in ("traversal", "absolute", "symlink", "hardlink", "duplicate", "wrong_prefix", "directory"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                name = {"traversal": PREFIX + "/../escape", "absolute": "/escape",
                        "wrong_prefix": "another/file"}.get(kind, PREFIX + "/file")
                with tarfile.open(root / "bad.tgz", "w:gz") as tar:
                    info = tarfile.TarInfo(name)
                    if kind in ("symlink", "hardlink", "directory"):
                        info.type = {"symlink": tarfile.SYMTYPE, "hardlink": tarfile.LNKTYPE,
                                     "directory": tarfile.DIRTYPE}[kind]
                        info.linkname = "/escape"
                    tar.addfile(info)
                    if kind == "duplicate":
                        tar.addfile(info)
                with self.assertRaises(ValueError):
                    safe_extract(root / "bad.tgz", root / "restored")


if __name__ == "__main__":
    unittest.main()
