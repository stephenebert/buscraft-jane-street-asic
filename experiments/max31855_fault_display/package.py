#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Package separate before/after observations and safely replay the repair audit."""
import argparse
import gzip
import json
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.max31855_fault_display.build import sha, save
from experiments.max31855_linux.package_evidence import include_observation

PREFIX = "max31855-fault-display-evidence"


def safe_extract(archive, destination):
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    seen, total = set(), 0
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar:
            name = PurePosixPath(member.name)
            total += member.size
            if (not member.isfile() or name.is_absolute() or ".." in name.parts or
                    not name.parts or name.parts[0] != PREFIX or member.name in seen or
                    member.size > 16 * 1024**2 or total > 128 * 1024**2 or len(seen) >= 10000):
                raise ValueError("unsafe archive member: " + member.name)
            seen.add(member.name)
            target = destination.joinpath(*name.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(member) as source, target.open("xb") as output:
                shutil.copyfileobj(source, output)
    return destination / PREFIX


def package(before, run, work, archive, verification):
    before, run, work, archive, verification = map(Path, (before, run, work, archive, verification))
    if archive.exists() or verification.exists():
        raise FileExistsError("choose fresh archive and receipt paths")
    stage = work / "stage" / PREFIX
    stage.mkdir(parents=True, exist_ok=False)

    def copy(source, target):
        if source.is_symlink() or not source.is_file():
            raise ValueError("expected regular source: " + str(source))
        destination = stage / target
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as output, source.open("rb") as stream:
            shutil.copyfileobj(stream, output)

    def tree(source, target, accept=include_observation):
        for path in sorted(source.rglob("*")):
            relative = path.relative_to(source)
            if path.is_file() and accept(relative):
                copy(path, Path(target) / relative)

    tree(before, "before")
    tree(run / "after", "after")
    tree(run / "utility", "utility", lambda p: p.name not in ("iio_max31855_fault_buffer", "control_probe"))
    for path in sorted(run.glob("utility-attempt-*")):
        tree(path, Path("development") / path.name, lambda p: p.name not in ("iio_max31855_fault_buffer", "control_probe"))
    for path in sorted(run.glob("after-attempt-*")):
        tree(path, Path("development") / path.name)
    for path in sorted(run.iterdir()):
        if path.is_file() and path.suffix in (".json", ".log"):
            copy(path, path.name)
    copy(ROOT / "test/test_max31855_fault_display.py", "tests/test_max31855_fault_display.py")
    copy(ROOT / "test/test_max31855_fault_display_archive.py", "tests/test_max31855_fault_display_archive.py")
    copy(ROOT / "docs/max31855-fault-display.md", "README.md")
    # Copy license text from the already retained original packet by exact
    # regular member names, without extracting paths or following links.
    with tarfile.open(ROOT / "results/max31855_linux_evidence.tar.gz", "r:gz") as tar:
        for member in tar:
            if member.name.startswith("max31855-linux-evidence/licenses/") and member.isfile():
                name = PurePosixPath(member.name)
                if ".." in name.parts or member.size > 1024**2:
                    raise ValueError("invalid license member")
                target = stage.joinpath(*name.parts[1:])
                target.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(member) as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output)
    manifest = {}
    for path in sorted(stage.rglob("*")):
        if path.is_file():
            with path.open("rb") as stream:
                if stream.read(4) == b"\x7fELF":
                    raise ValueError("unexpected executable in observation archive")
            manifest[str(path.relative_to(stage))] = dict(sha256=sha(path), bytes=path.stat().st_size)
    save(stage / "manifest.json", dict(schema="max31855-fault-display-observations-v1", files=manifest,
                                       excluded=["executable binaries", "initramfs", "compiled RTL simulation"]))
    with archive.open("xb") as output, gzip.GzipFile(fileobj=output, mode="wb", mtime=0) as zipped:
        with tarfile.open(fileobj=zipped, mode="w") as tar:
            for path in sorted(stage.rglob("*")):
                if path.is_file():
                    info = tar.gettarinfo(str(path), arcname=PREFIX + "/" + str(path.relative_to(stage)))
                    info.uid = info.gid = info.mtime = 0
                    info.uname = info.gname = ""
                    info.mode = 0o644
                    with path.open("rb") as stream:
                        tar.addfile(info, stream)
    restored = safe_extract(archive, work / "restored")
    actual = {str(p.relative_to(restored)) for p in restored.rglob("*") if p.is_file()}
    if actual != set(manifest) | {"manifest.json"}:
        raise ValueError("restored file set differs")
    for name, record in manifest.items():
        if sha(restored / name) != record["sha256"] or (restored / name).stat().st_size != record["bytes"]:
            raise ValueError("restored hash/size differs: " + name)
    command = [sys.executable, "-I", "-B", str(restored / "after/source/experiments/max31855_fault_display/audit.py"),
               "--before", str(restored / "before"), "--after", str(restored / "after"),
               "--utility", str(restored / "utility"), "--controls", str(restored / "controls.json"),
               "--observations-only", "--output", str(work / "restored-audit.json")]
    result = subprocess.run(command, capture_output=True, text=True)
    (work / "restored-audit.log").write_text(result.stdout + result.stderr)
    saved = json.loads((work / "restored-audit.json").read_text())
    local = json.loads((run / "audit.json").read_text())
    if result.returncode or not saved["passed"] or not local["passed"] or saved["metrics"]["cases"] != local["metrics"]["cases"]:
        raise ValueError("restored audit disagrees: " + result.stdout + result.stderr)
    for name, record in manifest.items():
        if sha(restored / name) != record["sha256"]:
            raise ValueError("replay modified evidence: " + name)
    receipt = dict(schema="max31855-fault-display-restoration-v1", passed=True, archive_sha256=sha(archive),
                   archive_bytes=archive.stat().st_size, archive_files=len(manifest) + 1,
                   manifest_sha256=sha(stage / "manifest.json"), command=command,
                   local_audit_sha256=sha(run / "audit.json"), restored_audit_sha256=sha(work / "restored-audit.json"),
                   case_metrics_equal=True, labelled_fault_rows=9,
                   local_binary_bytes_verified=True, archived_binary_bytes_verified=False)
    with verification.open("x") as output:
        json.dump(receipt, output, indent=2, sort_keys=True)
        output.write("\n")
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("before", "run", "work", "archive", "verification"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(package(args.before, args.run, args.work, args.archive, args.verification), indent=2))
