#!/usr/bin/env python3
"""Assemble a local, committed-source candidate from explicitly named evidence.

No network, experiment execution, publication, tool downloads or device access.
Old measurements retain their source identities. Refuse existing output paths.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import zipfile


ROOT = Path(__file__).resolve().parents[1]
ENV = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
           GIT_NO_REPLACE_OBJECTS="1")
DECLARATIONS = ("c8b3645", "4c62b91", "25e5c3e", "32d4ccb", "4ec3801")


def git(*args, cwd=ROOT):
    return subprocess.check_output(
        ["git", "-c", "core.hooksPath=/dev/null", *args], cwd=cwd, env=ENV,
        stderr=subprocess.STDOUT)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def safe_name(name):
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "\\" in name:
        raise ValueError(f"Unsafe archive path: {name}")
    return path


def check_zip(path):
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)):
            raise ValueError(f"Duplicate archive members: {path.name}")
        for name in names:
            safe_name(name)
        bad = archive.testzip()
        if bad is not None:
            raise ValueError(f"Failed ZIP CRC: {path.name}:{bad}")
        return len(names)


def copy_checked(source, target, expected):
    if file_digest(source) != expected:
        raise ValueError(f"Source hash mismatch: {source}")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    if file_digest(target) != expected:
        raise ValueError(f"Copy hash mismatch: {target}")


def package_readme(commit, reviewer_name, qualification_name, pilot_name):
    return f"""# Protocol emulator ASIC: local release candidate

Source: `{commit}`. This is a prepared private package, not a published release,
completed submission or new experiment. GitHub work is deferred until October.

Start with [the judge's brief](source/docs/judges-brief.md) and
[the 90-second walkthrough](source/docs/reviewer-walkthrough.md).
The walkthrough is a script, not a recorded video.

## Read the saved demonstration

Extract `evidence/{reviewer_name}` into a fresh directory. Its README identifies
the saved combined HTML report and manifest. The EEPROM, SPI and UART results
were measured at `32d4ccb`, with authentic isolated C helpers and digital RTL.
Fresh packaging does not redate those measurements. Runtime/source notices
travel with the native helper binaries. No Docker image or toolchain is included.

The saved reviewer report's `physical-evidence.json` is **historical 83f1680**.
It is retained exactly as measured. Current reset-compatible layout evidence is
in `evidence/{qualification_name}` and `layout-current/`, as described below.
The larger raw historical physical ZIP is an optional separately preserved
companion, not included here. The reviewer command does not rebuild the layout.

## Reproduce from local full Git history

With Git, Bash and local Docker installed, from this directory:

```sh
git clone --branch main source.bundle reviewer-source
cd reviewer-source
git checkout --detach {commit}
./demo/reviewer/run.sh
```

This clone needs no GitHub access. Initial Docker/dependency setup can download
pinned public dependencies; subsequent experiment execution is offline. The
tested runtime is Linux ARM64 on this Apple-silicon laptop. Cached dependency
availability and other hosts are separate limits; this archive is not a complete
offline toolchain installation. See `source/demo/reviewer/README.md` and
`source/docs/reset-integration-review.md` for runtime and test scope.

`source/` is an exact committed-file reading mirror. It has no `.git` history;
run history-dependent experiments from the bundle clone, not this mirror.
Working-tree changes and untracked experiments have been excluded.

## Current physical evidence

The qualification ZIP preserves the `25e5c3e` checkpoint, isolated candidate,
reports, final views and upstream notices. That candidate was adopted at
`32d4ccb`. Its five physical input hashes match this package's source, including
production top `d761b29c…`. `layout-current/` contains byte-identical GDS, LEF,
mapped netlist, SDC and nominal SPEF, current metadata/datasheet and attribution.
These convenience views supplement the full qualification archive; they are
not a final shuttle submission format.

For saved checks or a physical rerun, make **another** bundle clone, check out
`25e5c3e`, and extract the qualification ZIP there. Read its
`QUALIFICATION-EVIDENCE.md` and recorded qualification commands first. The ZIP
contains baseline source files: never overlay it onto the current checkout.
Physical tools/PDK caches need separate pinned setup and substantial resources.

The evidence supports a complete local CMOS5L flow, 28 physical checks, nine
official prechecks, mapped functional replay and timing review. It does not
measure real boards or silicon. Mapped simulations have no delay annotation;
reset recovery/removal relies on the recorded timing assumptions. Consult
`source/docs/reset-integration-review.md` for separately recorded hosted CI.
This ZIP's physical artifacts remain the local qualification; later hosted
artifacts are not retroactively included.

## Diagnostic-value experiment and attribution

`evidence/{pilot_name}` retains the frozen `4ec3801` diagnostic pilot,
packets, raw answers, scores and notices. All four AI participants scored
16/16: **no added diagnostic accuracy was demonstrated**. This is not evidence
of human productivity or a selection probability. Follow
`source/docs/diagnostic-pilot-review.md` for scope and replay limitations:
historical absolute paths are retained and an existing score output is refused.

Root LICENSE/NOTICE govern project-authored material. Preserve nested upstream
notices with their artifacts; see `source/docs/third-party-materials.md` and
`layout-current/ATTRIBUTION.md`. No claim of universal uniqueness or award is made.

`MANIFEST.json` binds every other file's SHA-256, byte length and mode. The
external packaging report supplies this ZIP's hash and local clone checks.
No seller was contacted, hardware bought, board programmed or asset published.
See `source/docs/archive/reviews/parts-readiness-update.md` for the remaining purchase decisions.
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=False)
    stage = output / "candidate"
    stage.mkdir()
    commit = git("rev-parse", "--verify", "HEAD").decode().strip()
    if git("rev-parse", "refs/heads/main").decode().strip() != commit:
        raise ValueError("Package the committed main branch; HEAD/main differ")
    packager = "tools/package_release_candidate.py"
    if git("show", f"{commit}:{packager}") != (ROOT / packager).read_bytes():
        raise ValueError("Commit this packager before creating the candidate")

    # Read committed blobs, never copy the working tree. Regular files only.
    source_files = {}
    for row in git("ls-tree", "-r", "-z", commit).split(b"\0"):
        if not row:
            continue
        metadata, raw_name = row.split(b"\t", 1)
        mode, kind, oid = metadata.decode().split()
        name = raw_name.decode()
        safe_name(name)
        if kind != "blob" or mode not in ("100644", "100755"):
            raise ValueError(f"Unsupported source tree entry: {name} {mode}")
        data = git("cat-file", "blob", oid)
        target = stage / "source" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(0o755 if mode == "100755" else 0o644)
        source_files[name] = {"sha256": digest(data), "mode": mode}
    write_json(stage / "SOURCE.json", {"commit": commit, "files": source_files})
    for name in ("LICENSE", "NOTICE"):
        shutil.copyfile(stage / "source" / name, stage / name)

    git("bundle", "create", str(stage / "source.bundle"), "refs/heads/main")
    bundle_verify = git("bundle", "verify", str(stage / "source.bundle"))
    (output / "bundle-verify.txt").write_bytes(bundle_verify)

    evidence = {}
    for label, record_name in (
        ("reviewer", "results/release_reviewer_evidence.json"),
        ("qualification", "results/reset_qualification_evidence.json"),
        ("diagnostic_pilot", "results/diagnostic_pilot.json"),
    ):
        record = json.loads((stage / "source" / record_name).read_text())
        archive = record["archive"]
        source = ROOT / archive["path"]
        safe_name(archive["path"])
        target = stage / "evidence" / source.name
        copy_checked(source, target, archive["sha256"])
        if target.stat().st_size != archive["bytes"]:
            raise ValueError(f"Archive length mismatch: {source}")
        members = check_zip(target)
        expected_members = archive.get("members", archive.get("members_including_manifest"))
        if members != expected_members:
            raise ValueError(f"Archive inventory count mismatch: {source}")
        evidence[label] = {"path": str(target.relative_to(stage)),
                           "sha256": archive["sha256"], "bytes": archive["bytes"],
                           "members": members, "source_record": record_name}

    qualification = json.loads((stage / "source/results/reset_qualification.json").read_text())
    for name, expected in qualification["physical_input_sha256"].items():
        if source_files[name]["sha256"] != expected:
            raise ValueError(f"Current source is not the qualified physical input: {name}")
    identity_path = ROOT / "build/reset-physical-02/final-export-identity.json"
    identity_relative = str(identity_path.relative_to(ROOT))
    if file_digest(identity_path) != qualification["supplementary_records"][identity_relative]:
        raise ValueError("Export identity digest differs from the committed qualification record")
    identity = json.loads(identity_path.read_text())
    if not identity["all_byte_identical"]:
        raise ValueError("Final exports do not match completed stages")
    qualified_exports = {entry["final_path"]: entry["sha256"]
                         for entry in qualification["final_export_identity"].values()}
    observed_exports = {}
    for record in identity["bindings"].values():
        relative = "build/" + record["final_path"].split("/build/", 1)[1]
        safe_name(relative)
        observed_exports[relative] = record["final_sha256"]
    if observed_exports != qualified_exports:
        raise ValueError("Export identity differs from the committed qualification record")
    layout = stage / "layout-current"
    layout.mkdir()
    for record in identity["bindings"].values():
        if not record["byte_identical"] or record["final_sha256"] != record["completed_stage_sha256"]:
            raise ValueError("Final export binding mismatch")
        # Resolve recorded repository-relative suffix, not a former user's home.
        relative = "build/" + record["final_path"].split("/build/", 1)[1]
        source = ROOT / relative
        copy_checked(source, layout / source.name, record["final_sha256"])
    shutil.copyfile(identity_path, layout / "final-export-identity.json")
    write_json(layout / "current-source-binding.json", {
        "source_commit": commit, "qualified_inputs": qualification["physical_input_sha256"],
        "qualification_checkpoint": "25e5c3e921c143291704d2bf7df807c4a6b8289f",
        "adoption_commit": "32d4ccb9e2078ff45f69417aff20820809711abb",
        "full_evidence": evidence["qualification"], "new_physical_run": False,
    })
    for source_name, target_name in (("info.yaml", "info.yaml"), ("docs/info.md", "datasheet.md")):
        shutil.copyfile(stage / "source" / source_name, layout / target_name)
    with zipfile.ZipFile(stage / evidence["qualification"]["path"]) as archive:
        (layout / "IHP-PDK-LICENSE").write_bytes(archive.read("build/physical-closure-tools/pdk/LICENSE"))
    (layout / "ATTRIBUTION.md").write_text(
        "# Current layout attribution\n\n"
        "Project design: Stephen Ebert; see ../LICENSE and ../NOTICE.\n\n"
        "Generated CMOS5L views incorporate IHP Open PDK cells from revision "
        "2bbec755dc67ca3db0261c3d6163e15735d66710. Copyright 2025 IHP PDK Authors; "
        "Apache-2.0, retained in IHP-PDK-LICENSE. Keep this attribution with the views. "
        "The full qualification archive contains physical tool/PDK provenance and "
        "additional upstream notices. Historical absolute paths in export identity "
        "are provenance; these adjacent files retain the same bytes and hashes.\n")

    (stage / "README.md").write_text(package_readme(
        commit, Path(evidence["reviewer"]["path"]).name,
        Path(evidence["qualification"]["path"]).name,
        Path(evidence["diagnostic_pilot"]["path"]).name))
    files = {}
    for path in sorted(stage.rglob("*")):
        if path.is_file():
            files[str(path.relative_to(stage))] = {
                "sha256": file_digest(path), "bytes": path.stat().st_size,
                "mode": oct(path.stat().st_mode & 0o777),
            }
    manifest = {"schema": "local-release-candidate-v1", "source_commit": commit,
                "evidence": evidence, "files": files,
                "excludes_self": True, "published": False, "uploaded": False,
                "new_experiments_run": False}
    write_json(stage / "MANIFEST.json", manifest)
    archive_path = output / f"protocol-emulator-release-candidate-{commit[:7]}.zip"
    with zipfile.ZipFile(archive_path, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(stage.rglob("*")):
            if path.is_file():
                compression = zipfile.ZIP_STORED if path.suffix == ".zip" else zipfile.ZIP_DEFLATED
                archive.write(path, str(path.relative_to(stage)), compress_type=compression)
    members = check_zip(archive_path)
    with zipfile.ZipFile(archive_path) as archive:
        if set(archive.namelist()) != set(files) | {"MANIFEST.json"}:
            raise ValueError("Final ZIP inventory mismatch")
        for name, record in files.items():
            data = archive.read(name)
            if len(data) != record["bytes"] or digest(data) != record["sha256"]:
                raise ValueError(f"Final ZIP payload mismatch: {name}")

    clone = output / "verified-clone"
    (output / "clone.log").write_bytes(git("-c", "protocol.allow=never", "-c",
        "protocol.file.allow=always", "clone", "--branch", "main", "--",
        str(stage / "source.bundle"), str(clone)))
    if git("rev-parse", "HEAD", cwd=clone).decode().strip() != commit:
        raise ValueError("Bundle clone resolved wrong commit")
    git("remote", "remove", "origin", cwd=clone)
    for name, record in source_files.items():
        if file_digest(clone / name) != record["sha256"]:
            raise ValueError(f"Cloned source differs: {name}")
    history = {}
    for declaration in DECLARATIONS:
        resolved = git("rev-parse", f"{declaration}^{{commit}}", cwd=clone).decode().strip()
        git("merge-base", "--is-ancestor", resolved, commit, cwd=clone)
        history[declaration] = resolved
    if git("status", "--porcelain", cwd=clone).strip():
        raise ValueError("Bundle clone is not clean")
    report = {"schema": "local-release-packaging-check-v1", "status": "passed",
        "source_commit": commit, "archive": {"path": str(archive_path.relative_to(ROOT))
            if archive_path.is_relative_to(ROOT) else str(archive_path),
            "sha256": file_digest(archive_path), "bytes": archive_path.stat().st_size,
            "members": members}, "manifest_sha256": file_digest(stage / "MANIFEST.json"),
        "source_files_verified": len(source_files), "clone_clean": True,
        "clone_remote_removed": True, "history_verified": history,
        "payload_hashes_verified": len(files), "nested_archives_checked": evidence,
        "physical_inputs_match": True, "new_experiments_run": False,
        "published": False, "uploaded": False, "hardware_accessed": False}
    write_json(output / "report.json", report)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
