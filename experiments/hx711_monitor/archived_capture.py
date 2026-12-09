# SPDX-License-Identifier: Apache-2.0
"""Authenticate the original HX711 recordings, which predate the capture-end row."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile


RECORDINGS_SHA256 = "a40213d6e687a18b94ec46e5f68fd33abd23733b68919bb1d854fb6359fadf35"


def verify_archived_folder(folder: Path, prefix: str) -> None:
    """Require an exact copy of one capture directory in the frozen archive."""
    if prefix not in ("linux", "rtl", "routed"):
        raise ValueError(f"unknown archived capture directory: {prefix}")
    archive_bytes = Path(__file__).with_name("recordings.zip").read_bytes()
    if sha256(archive_bytes).hexdigest() != RECORDINGS_SHA256:
        raise ValueError("recordings.zip does not match the frozen archive SHA256")

    folder = Path(folder)
    if not folder.is_dir():
        raise ValueError(f"missing archived capture directory: {folder}")
    with ZipFile(BytesIO(archive_bytes)) as archive:
        base = prefix + "/"
        expected = {name.removeprefix(base) for name in archive.namelist() if name.startswith(base)}
        actual = {
            path.relative_to(folder).as_posix()
            for path in folder.rglob("*")
            if path.is_symlink() or not path.is_dir()
        }
        if actual != expected:
            raise ValueError(f"{prefix} archive file list differs: {sorted(actual ^ expected)}")
        for name in sorted(expected):
            path = folder / name
            if path.is_symlink() or not path.is_file() or path.read_bytes() != archive.read(base + name):
                raise ValueError(f"file differs from the frozen recording: {prefix}/{name}")
