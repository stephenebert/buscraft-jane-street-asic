# SPDX-License-Identifier: Apache-2.0
"""Rebuild programs and regrade the archived pins, optionally decoding afresh."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

from . import model
from .trial import ROLES, base, build, case, summarize
from .lock import OUT, read, validate, inventory

BUNDLE = OUT / "traces.zip"


def archive(work):
    with ZipFile(BUNDLE, "x", compression=ZIP_DEFLATED, compresslevel=9) as pack:
        root = work / "captures"
        for p in sorted(root.rglob("*")):
            if p.is_file():
                payload = p.read_bytes()
                if p.name == "simulation.log":
                    payload = payload.replace((str(base.ROOT) + "/").encode(), b"")
                pack.writestr(p.relative_to(root).as_posix(), payload)
    base.save(OUT / "report.json", read(work / "report.json"))


def unpack(z, root):
    with ZipFile(z) as f:
        base.require(len(set(f.namelist())) == len(f.namelist()), "duplicate path")
        for info in f.infolist():
            path = (root / info.filename).resolve()
            base.require(
                root.resolve() in path.parents and not info.is_dir(), "invalid path"
            )
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as out:
                out.write(f.read(info))


def verify(pairing=False, decode=False):
    seed = validate(pairing)
    lock = read(OUT / "lock.json")
    if decode:
        base.require(inventory.image() == lock["decoder_image"], "decoder image")
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        unpack(BUNDLE, folder)
        pairs = [
            (role, i)
            for role in ROLES
            if "words" in lock["programs"][role]
            for i in range(2)
        ]

        def replay(key):
            role, i = key
            result = case(folder, None, seed, role, i, replay=True, decode=decode)
            words, end, _ = build(role)
            model.match(folder / role / str(i) / "rtl", words, result["x"], end)
            return result

        with ThreadPoolExecutor(3) as pool:
            results = dict(zip(pairs, pool.map(replay, pairs)))
        report = summarize(folder, results)
        base.require(read(OUT / "report.json") == report, "scorecard differs")
    print(
        "First submissions",
        sum(item["passed"] for item in report.values()),
        "/",
        len(report),
        "roles. Checked",
        len(pairs),
        "paired captures and model traces.",
    )
    print(
        "External decode:",
        "rerun" if decode else "SKIPPED (regraded saved annotations)",
    )
    print(
        "BLS signature check:",
        "rerun" if pairing else "SKIPPED (checked round and digest only)",
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--decode", action="store_true")
    ap.add_argument("--pairing", action="store_true")
    ap.add_argument("--pack", type=Path, help="create new evidence from a fresh trial")
    args = ap.parse_args()
    if args.pack:
        archive(args.pack)
    verify(args.pairing, args.decode)
