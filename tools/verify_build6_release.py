#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Match the nine files from a Buscraft Build 6 release to this checkout."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
NAMES = {
    "Buscraft-quick-review.zip", "Buscraft-physical.zip", "Buscraft-equivalence.zip",
    "Buscraft-serial-timing.zip", "Buscraft-carryover.zip", "Buscraft-paper-source.zip",
    "Buscraft-full-report.pdf",
}


def require(condition, message):
    if not condition:
        raise SystemExit("Mismatch: " + message)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("downloads", type=Path)
    folder = parser.parse_args().downloads
    release = json.loads((folder / "Build6-release.json").read_text())
    record = json.loads((ROOT / "results/build6/submission.json").read_text())
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=ROOT).strip()
    require(release["commit"] == head, "checkout revision")
    require(release["tag"] == record["tag"] == "buscraft-review-build6-quad", "review tag")
    require(release["hardware"] == record["hardware"], "hardware identity")
    assets = release["files"]
    require(set(assets) == NAMES and assets == record["files"], "asset inventory")
    sums = (folder / "SHA256SUMS.txt").read_text().splitlines()
    expected = dict(assets, **{"Build6-release.json": digest(folder / "Build6-release.json")})
    require(sorted(sums) == sorted(f"{h}  {n}" for n, h in expected.items()), "checksums")
    for name, value in assets.items():
        require(digest(folder / name) == value, name)
    require(digest(ROOT / "docs/submission-writeup.pdf") == assets["Buscraft-full-report.pdf"], "paper")
    source = ROOT / "docs/tex/8 x 4 Build 6 Submission"
    with ZipFile(folder / "Buscraft-paper-source.zip") as z:
        require(sorted(z.namelist()) == sorted(p.name for p in source.iterdir() if p.is_file()), "paper sources")
        for name in z.namelist():
            require(z.read(name) == (source / name).read_bytes(), name)
    manifest = ROOT / "experiments/build6/qualification-inputs.sha256"
    lines = manifest.read_text().splitlines()
    require(len(lines) == 18 and digest(manifest) == record["hardware"]["input_manifest"], "input list")
    with ZipFile(folder / "Buscraft-physical.zip") as kit:
        with ZipFile(BytesIO(kit.read("build6-qualification.zip"))) as build:
            for line in lines:
                expected, name = line.split(None, 1)
                require(digest(ROOT / name) == expected, name)
                require(build.read("sources/" + name) == (ROOT / name).read_bytes(), "hosted " + name)
        with ZipFile(BytesIO(kit.read("tt_submission.zip"))) as layout:
            for ext, value in record["hardware"]["design_files"].items():
                data = layout.read("tt_submission/tt_um_stephen_ebert_flex6." + ext)
                require(sha256(data).hexdigest() == value, ext)
    print("PASS", head, "matches all nine downloads, paper sources, 18 build inputs and layout.")


if __name__ == "__main__":
    main()
