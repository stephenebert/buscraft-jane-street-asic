#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Match the seven files from a Buscraft Build 7 release to this checkout."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
LOAD_KIT = "Buscraft-build7-under-load.zip"
NAMES = {
    LOAD_KIT, "Buscraft-receive-retry.zip",
    "Buscraft-quick-review.zip", "Buscraft-physical.zip", "Buscraft-equivalence.zip",
}
DOWNLOADS = NAMES | {"Build7-release.json", "SHA256SUMS.txt"}


def require(condition, message):
    if not condition:
        raise SystemExit("Mismatch: " + message)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def check_receive_retry(archive, hardware):
    """Match receiver sources and generated retry guests to the recorded trials."""
    receiver = ROOT / "experiments/build7/ethernet_rx"
    with ZipFile(archive) as z:
        study = json.loads(z.read("ethernet/verified.json"))
        require(study["netlist"] == hardware["design_files"]["v"], "receiver netlist")
        for name, expected in study["scripts"].items():
            require(digest(receiver / name) == expected, name)
        for name in [*study["scripts"], "crctest/check.py"]:
            require((receiver / name).read_bytes() == z.read("ethernet/" + name), name)
    subprocess.run(
        [sys.executable, "-B", "-m", "experiments.build7.linux_retry.check_sources", archive.resolve()],
        cwd=ROOT, check=True,
    )


def check_sources(build, checkout):
    """Check the hosted inputs and the one editorial change in the review copy."""
    manifest = build.read("qualification-inputs.sha256")
    lines = manifest.decode().splitlines()
    require(len(lines) == 18, "registered inputs")
    for line in lines:
        expected, name = line.split(None, 1)
        data = build.read("sources/" + name)
        require(sha256(data).hexdigest() == expected, "hosted " + name)
        if name == "info.yaml":
            old = b'"description": "Private four-engine 16-bit arithmetic and full-cycle SRAM fetch experiment."'
            new = b'"description": "Four programmable engines emulate peripherals and check their replies on the same pins."'
            require(data.count(old) == 1, "hosted description")
            data = data.replace(old, new, 1)
            manifest = manifest.replace(expected.encode(), sha256(data).hexdigest().encode(), 1)
        if checkout is not None:
            require((checkout / name).read_bytes() == data, "checkout " + name)
    if checkout is not None:
        path = checkout / "experiments/build7/qualification-inputs.sha256"
        require(path.read_bytes() == manifest, "checkout input list")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("downloads", type=Path)
    folder = parser.parse_args().downloads
    for name in sorted(DOWNLOADS):
        require((folder / name).is_file(), "missing " + name)
    require(not (folder / "Buscraft-paper.pdf").exists(), "old paper download")
    release = json.loads((folder / "Build7-release.json").read_text())
    record = json.loads((ROOT / "results/build7/submission.json").read_text())
    require("paper" not in record, "paper metadata in submission")
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=ROOT).strip()
    require(
        release["commit"] == head,
        f"checkout revision {head}. Run this verifier from tag {record['tag']} "
        f"({release['commit']}). See docs/current-release.md#check-the-tagged-checkout.",
    )
    paper = subprocess.check_output(
        ["git", "ls-tree", "--name-only", head, "--", "docs/submission-writeup.pdf"], cwd=ROOT,
    )
    require(not paper, "paper in release commit")
    require(release["tag"] == record["tag"] == "buscraft-review-50mhz-r2", "review tag")
    require(release["hardware"] == record["hardware"], "hardware identity")
    require(release == dict(record, commit=head), "release metadata")
    assets = release["files"]
    require(set(assets) == NAMES and assets == record["files"], "asset inventory")
    sums = (folder / "SHA256SUMS.txt").read_text().splitlines()
    expected = dict(assets, **{"Build7-release.json": digest(folder / "Build7-release.json")})
    require(sorted(sums) == sorted(f"{h}  {n}" for n, h in expected.items()), "checksums")
    for name, value in assets.items():
        require(digest(folder / name) == value, name)
    # The kit contains saved evidence. Exercise the documented checkout commands too.
    for check in ("run", "supplement", "commits"):
        subprocess.run([sys.executable, "-B", "-m", "experiments.build7.reactive." + check],
                       cwd=ROOT, check=True)
    check_receive_retry(folder / "Buscraft-receive-retry.zip", record["hardware"])
    require(digest(ROOT / "results/build7/under_load" / LOAD_KIT) == assets[LOAD_KIT], "checkout load kit")
    with ZipFile(folder / "Buscraft-physical.zip") as kit:
        with ZipFile(BytesIO(kit.read("build7-qualification.zip"))) as build:
            hosted = build.read("qualification-inputs.sha256")
            require(sha256(hosted).hexdigest() == record["hardware"]["input_manifest"], "hosted input list")
            check_sources(build, ROOT)
        with ZipFile(BytesIO(kit.read("tt_submission.zip"))) as layout:
            for ext, value in record["hardware"]["design_files"].items():
                data = layout.read("tt_submission/tt_um_stephen_ebert_flex6." + ext)
                require(sha256(data).hexdigest() == value, ext)
    print("PASS", head, "verified seven downloads, both study kits, "
          "18 inputs with the description update, and layout.")


if __name__ == "__main__":
    main()
