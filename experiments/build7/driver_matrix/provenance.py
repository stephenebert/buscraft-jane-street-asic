# SPDX-License-Identifier: Apache-2.0
"""Bind the guest build and compare the read paths with a pinned source snapshot."""

import argparse
from pathlib import Path
from .firmware import DRIVERS
from .guest import IMAGE
from .verify import OUT, HERE, digest, save, require

REVISION = "292ac9b693fa0ccb541abb54c60a8507507ce364"


def snapshot(work, linux, other):
    def sha(path):
        return digest(path.read_bytes())

    record = dict(
        image=IMAGE,
        linux_archive_sha256="b1a2562be56e42afb3f8489d4c2a7ac472ac23098f1ef1c1e40da601f54625eb",
        guest={
            f: sha(work / f)
            for f in (
                "kernel/Image",
                "kernel/fixture.ko",
                "kernel/.config",
                "guest.aarch64",
                "guest.cpio.gz",
            )
        },
        sources={
            f: sha(HERE / f)
            for f in (
                "kernel.requested",
                "kernel.sh",
                "guest.sh",
                "init",
                "guest.c",
                "wire.h",
                "fixture.c",
                "Kbuild",
                "pins_tb.sv",
                "firmware.py",
                "run.py",
                "guest.py",
            )
        },
        drivers={d: sha(linux / (d + ".c")) for d in DRIVERS},
        upstream_snapshot=REVISION,
        common_sections={},
    )
    for d, start, end in [("ds1621", 123, 231), ("lm77", 77, 140)]:
        name = d + ".c"
        a, b = [
            p.read_bytes().splitlines(keepends=True)[start - 1 : end]
            for p in (linux / name, other / name)
        ]
        require(
            len(a) == end - start + 1 and a == b, "read and conversion functions differ"
        )
        record["common_sections"][d] = dict(
            lines=[start, end],
            sha256=digest(b"".join(a)),
            snapshot_file_sha256=sha(other / name),
        )
    return record


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for n in ("work", "hwmon_612", "hwmon_snapshot"):
        ap.add_argument(n, type=Path)
    args = ap.parse_args()
    result = snapshot(args.work, args.hwmon_612, args.hwmon_snapshot)
    OUT.mkdir(exist_ok=True, parents=True)
    save(OUT / "guest.json", result)
    (OUT / "kernel.config").write_bytes((args.work / "kernel/.config").read_bytes())
