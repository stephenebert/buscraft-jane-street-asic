#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check a pinned acquisition archive and re-audit it with repository code.

The trust anchor is this checkout, not code or checksums supplied by the archive.
Existing evidence is never changed. This checks saved observations, not a new boot.
"""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

PACKETS = {
    "fresh-runtime": ("linux_acquisition_fresh_runtime_20261031_evidence.tar.gz",
        "29a2c0539e374f4beffb7fabea3bd905b66c1b2df418167f55b43316df50b957", "fresh-runtime-01", False),
    "clean": ("reply_sequence_acquisition_clean_20261031_evidence.tar.gz",
        "8f02380540be87df289a582c0ee3d01e08b329e8e97de4a89077f52b1306948c", "clean-reproduction-01", False),
    "retained-attempt": ("reply_sequence_acquisition_20261030_evidence.tar.gz",
        "b764bc64154f8de3c6c2857e02e0c153bc71f01ed34377d722576ddcd27146ca", "full-linux-01", True),
}


def need(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        need(key not in result, "duplicate JSON key: " + key)
        result[key] = value
    return result


def relative_name(name):
    need(isinstance(name, str) and name and "\\" not in name and "\x00" not in name,
         "invalid member name")
    need(not name.startswith("/") and all(p not in ("", ".", "..") for p in name.split("/")),
         "unsafe member name: " + name)
    return PurePosixPath(name)


def extract_packet(archive, destination, expected_sha, root_name):
    """Authenticate before parsing, then extract regular files without overwrites."""
    need(sha(archive) == expected_sha, "archive SHA-256 differs from the repository pin")
    destination = Path(destination)
    need(not destination.exists() and not destination.is_symlink(), "output already exists")
    with tarfile.open(archive, "r:gz") as bundle:
        members = bundle.getmembers()
        seen = set()
        for member in members:
            path = relative_name(member.name.rstrip("/") if member.isdir() else member.name)
            need(path.parts[0] == root_name, "unexpected packet root")
            need(str(path) not in seen, "duplicate archive member")
            seen.add(str(path))
            need(member.isfile() or member.isdir(), "links and special archive members are refused")
            need(member.size <= 64 * 1024 * 1024, "archive member exceeds size limit")
        need(sum(m.size for m in members) <= 512 * 1024 * 1024, "archive exceeds size limit")
        destination.mkdir(parents=True)
        for member in members:
            target = destination / member.name
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.extractfile(member) as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output)
                target.chmod(0o755 if member.mode & 0o111 else 0o644)
    return destination / root_name


def check_manifest(folder):
    folder = Path(folder)
    manifest = folder / "packet-manifest.json"
    need(manifest.is_file() and not manifest.is_symlink(), "packet manifest missing")
    value = json.loads(manifest.read_text(), object_pairs_hook=unique_object)
    files = value.get("files")
    need(isinstance(files, dict) and files, "manifest inventory missing")
    entries = list(folder.rglob("*"))
    need(not any(p.is_symlink() for p in entries), "packet contains a link")
    actual = {str(p.relative_to(folder)) for p in entries if p.is_file()}
    need(actual == set(files) | {"packet-manifest.json"}, "manifest file inventory differs")
    for name, record in files.items():
        relative_name(name)
        need(isinstance(record, dict), "invalid manifest record")
        path = folder / name
        length = record.get("bytes", record.get("size"))
        need(type(length) is int and length >= 0 and path.stat().st_size == length,
             "manifest length differs: " + name)
        need(sha(path) == record.get("sha256"), "manifest hash differs: " + name)
        if "mode" in record:
            need(path.stat().st_mode & 0o777 == record["mode"], "manifest mode differs: " + name)
    return len(files)


def check(packet, output, archive=None):
    name, expected_sha, root_name, retained = PACKETS[packet]
    archive = Path(archive) if archive else ROOT / "results" / name
    folder = extract_packet(archive, output, expected_sha, root_name)
    count = check_manifest(folder)
    manifest_sha = sha(folder / "packet-manifest.json")
    # Import only from the trusted checkout. Never add the extracted source to sys.path.
    from experiments.reply_sequence_acquisition.verify import verify
    proof = verify(folder, review_completed_attempt=retained,
                   output=Path(output) / "observations.json")
    # The re-audit must not add or change any captured file.
    need(sha(folder / "packet-manifest.json") == manifest_sha,
         "re-audit changed the captured manifest")
    need(check_manifest(folder) == count, "re-audit changed the captured packet")
    result = dict(schema="buscraft-pinned-acquisition-check-v1", status="passed",
                  packet=packet, archive_sha256=expected_sha, manifest_files=count,
                  verifier="repository/experiments/reply_sequence_acquisition/verify.py",
                  checker_sha256=sha(Path(__file__)), observations=proof,
                  limits=["Saved evidence check; no Linux boot or new hardware execution."])
    (Path(output) / "verification.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packet", choices=PACKETS, default="fresh-runtime")
    parser.add_argument("--archive", type=Path, help="optional path to the same pinned archive")
    parser.add_argument("--output", type=Path, required=True, help="new directory")
    args = parser.parse_args(argv)
    try:
        result = check(args.packet, args.output, args.archive)
    except (ValueError, OSError, KeyError, TypeError, tarfile.TarError) as error:
        print("acquisition check failed: " + str(error), file=sys.stderr)
        return 1
    print(json.dumps({"status": result["status"], "packet": result["packet"],
                      "manifest_files": result["manifest_files"],
                      "cases": len(result["observations"]["cases"]),
                      "report": str(args.output / "verification.json")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
