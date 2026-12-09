#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Retain and restore pre-initialization comparison evidence, including failures.

Verify imports the retained project Python source in an isolated subprocess.
Use it only for a trusted project packet. Hashes establish packet consistency,
not source authenticity. Verification re-audits saved wire observations; it
does not rerun RTL/Linux or recheck omitted simulator binaries. Any linux/
subfolder is retained and hash-checked but not independently re-audited here.
"""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tarfile

SCHEMA = "preinit-pulse-evidence-v1"
MANIFEST = "_evidence_manifest.json"
MAX_FILES, MAX_FILE, MAX_TOTAL = 4000, 128*1024*1024, 512*1024*1024


def require(value, message):
    if not value:
        raise ValueError(message)


def read(path):
    return json.loads(Path(path).read_text())


def encoded(value):
    return (json.dumps(value, indent=2, sort_keys=True)+"\n").encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sha(path):
    value = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1048576), b""):
            value.update(block)
    return value.hexdigest()


def safe(name):
    require(type(name) is str and name and "\\" not in name and "\x00" not in name, "invalid path")
    path = PurePosixPath(name)
    require(str(path) == name and not path.is_absolute() and ".." not in path.parts and name != ".",
            "unsafe path: "+name)


def omit(name):
    path = PurePosixPath(name)
    return ("__pycache__" in path.parts or "sim_build" in path.parts or
            path.name == "sim.vvp" or path.suffix in (".pyc", ".pyo"))


def bindings(run):
    declaration = read(run/"declaration.json")
    frozen = declaration["frozen_inputs"]
    require(type(frozen) is dict and frozen, "missing frozen inputs")
    for name, expected in frozen.items():
        safe(name)
        require(not omit(name) and (run/name).is_file() and not (run/name).is_symlink()
                and sha(run/name) == expected, "frozen input differs: "+name)
    source = read(run/"source-manifest.json")
    actual = {p.relative_to(run/"source").as_posix():sha(p)
              for p in (run/"source").rglob("*") if p.is_file()}
    require(actual == source, "retained source manifest differs")
    require(all("source/"+name in frozen for name in source), "source missing from input freeze")
    if (run/"preservation-before.json").exists():
        require(read(run/"preservation-before.json") == read(run/"preservation-after.json"),
                "baseline or earlier evidence changed")
    report = read(run/"audit.json")
    require(report.get("status") in ("qualified_tie", "inconclusive"),
            "unexpected retained comparison status")
    return dict(frozen_inputs=len(frozen), source_files=len(source), audit_sha256=sha(run/"audit.json"))


def reaudit(run):
    command = [sys.executable, "-I", "-B", str(run/"source/experiments/preinit_pulse/run.py"),
               "audit", "--output", str(run), "--reaudit"]
    result = subprocess.run(command, capture_output=True, text=True, timeout=1200)
    require(result.returncode in (0,1), "retained re-audit failed:\n"+result.stderr)
    report = json.loads(result.stdout)
    require(result.returncode == 0 or report.get("status") == "inconclusive", "unexpected re-audit exit")
    require(report == read(run/"audit.json"), "re-audited result differs from retained audit")
    return report


def pack(run, archive):
    run, archive = run.resolve(), archive.absolute()
    require(run.is_dir() and not archive.exists() and run not in archive.parents,
            "run must exist; archive must be new and outside run")
    binding = bindings(run)
    report = reaudit(run)
    files, omissions = {}, []
    for path in sorted(run.rglob("*")):
        require(not path.is_symlink(), "symlink in evidence run: "+str(path))
        if path.is_dir():
            continue
        name = path.relative_to(run).as_posix()
        safe(name)
        require(name != MANIFEST and path.is_file(), "reserved or nonregular evidence path")
        if omit(name):
            omissions.append(dict(path=name, bytes=path.stat().st_size, sha256=sha(path)))
        else:
            require(path.stat().st_size <= MAX_FILE, "oversized evidence file")
            files[name] = path.read_bytes()
    require(len(files) <= MAX_FILES and sum(map(len, files.values())) <= MAX_TOTAL, "packet too large")
    manifest = dict(schema=SCHEMA, files={n:dict(bytes=len(v),sha256=digest(v)) for n,v in files.items()},
                    omitted=omissions, binding=binding)
    archive.parent.mkdir(parents=True, exist_ok=True)
    with archive.open("xb") as stream, gzip.GzipFile(filename="",fileobj=stream,mode="wb",mtime=0) as zipped:
        with tarfile.open(fileobj=zipped,mode="w",format=tarfile.USTAR_FORMAT) as tar:
            for name, data in [(MANIFEST,encoded(manifest)),*files.items()]:
                item = tarfile.TarInfo(name)
                item.size, item.mode, item.mtime = len(data), 0o644, 0
                item.uid = item.gid = 0
                item.uname = item.gname = ""
                tar.addfile(item,io.BytesIO(data))
    require(bindings(run) == binding and all(sha(run/n) == digest(v) for n,v in files.items()),
            "run changed during export")
    return dict(schema=SCHEMA,status="packed",comparison_status=report["status"],files=len(files),
                omitted_files=len(omissions),archive_sha256=sha(archive),bytes=archive.stat().st_size)


def unpack(archive):
    with gzip.open(archive,"rb") as stream:
        payload = stream.read(MAX_TOTAL+16*1024*1024+1)
    require(len(payload) <= MAX_TOTAL+16*1024*1024, "archive exceeds extraction bound")
    with tarfile.open(fileobj=io.BytesIO(payload),mode="r:") as tar:
        members = tar.getmembers()
        require(1 < len(members) <= MAX_FILES+1, "invalid member count")
        require(len({m.name for m in members}) == len(members), "duplicate archive member")
        files = {}
        for member in members:
            safe(member.name)
            require(member.isfile() and 0 <= member.size <= MAX_FILE, "unsafe archive member")
            files[member.name] = tar.extractfile(member).read()
        end = max(m.offset_data+((m.size+511)//512)*512 for m in members)
        require(not any(payload[end:]), "hidden data after tar members")
    require(MANIFEST in files, "missing archive manifest")
    manifest = json.loads(files.pop(MANIFEST))
    require(manifest.get("schema") == SCHEMA and type(manifest.get("files")) is dict, "invalid manifest")
    require(set(files) == set(manifest["files"]), "missing or extra archive member")
    require(sum(map(len,files.values())) <= MAX_TOTAL, "archive payload too large")
    for name, data in files.items():
        require(manifest["files"][name] == dict(bytes=len(data),sha256=digest(data)),
                "archive member identity differs: "+name)
    return manifest, files


def verify(archive, output):
    archive, output = archive.resolve(), output.absolute()
    require(not output.exists(), "refusing existing restoration output")
    manifest, files = unpack(archive)
    run = output/"run"
    run.mkdir(parents=True,exist_ok=False)
    for name, data in files.items():
        destination = run/name
        destination.parent.mkdir(parents=True,exist_ok=True)
        with destination.open("xb") as stream:
            stream.write(data)
    require(bindings(run) == manifest["binding"], "restored binding differs")
    report = reaudit(run)
    result = dict(schema="preinit-pulse-restoration-v1",status="passed",files=len(files),
                  comparison_status=report["status"],archive_sha256=sha(archive),**manifest["binding"],
                  simulation_rerun=False,linux_rerun=False,linux_subfolder_hash_only=True,
                  omitted_binaries_rechecked=False,source_authenticity_established=False)
    (output/"verification.json").write_bytes(encoded(result))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="operation",required=True)
    create = sub.add_parser("pack")
    create.add_argument("--run",type=Path,required=True)
    create.add_argument("--archive",type=Path,required=True)
    check = sub.add_parser("verify")
    check.add_argument("--archive",type=Path,required=True)
    check.add_argument("--output",type=Path,required=True)
    args = parser.parse_args()
    result = pack(args.run,args.archive) if args.operation == "pack" else verify(args.archive,args.output)
    print(json.dumps(result,indent=2))


if __name__ == "__main__":
    main()
