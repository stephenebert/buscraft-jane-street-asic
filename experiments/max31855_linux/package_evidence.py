#!/usr/bin/env python3
"""Package retained MAX31855/Linux observations and verify a fresh extraction.

This does not rerun Linux or RTL, and deliberately retains failed predictions.
Executable bytes stay local; recorded hashes alone do not verify those bytes.
"""

import argparse
import gzip
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tarfile


ROOT = Path(__file__).resolve().parents[2]
BASELINE = "39baefd6d366a2acd9d109141b951e8599530738"
PLAN = "ece755b9d43e9e7e5ffcf79165c54be4c5d32152084f19ebffa6291439fb0008"
PREFIX = "max31855-linux-evidence"
PROFILES = ["room", "negative", "hot", "cold", "zero", "open",
            "short_ground", "short_supply"]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def include_observation(path):
    parts = path.parts
    if "__pycache__" in parts or "module" in parts:
        return False
    if "binaries" in parts and path.name != "config":
        return False
    if "rootfs" in parts and path.name != "init":
        return False
    return path.name != "initramfs.cpio.gz" and path.suffix != ".vvp"


def safe_extract(archive, destination):
    destination.mkdir(exist_ok=False)
    seen = set()
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar:
            path = PurePosixPath(member.name)
            if (not member.isfile() or path.is_absolute() or ".." in path.parts
                    or not path.parts or path.parts[0] != PREFIX
                    or member.name in seen):
                raise ValueError(f"Unsafe or duplicate archive member: {member.name}")
            seen.add(member.name)
            target = destination.joinpath(*path.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(member) as source, target.open("xb") as output:
                shutil.copyfileobj(source, output)
    return destination / PREFIX


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True,
                        help="Fresh work directory containing licenses/ only")
    args = parser.parse_args()
    work = args.work.resolve()
    stage = work / "stage" / PREFIX
    stage.mkdir(parents=True, exist_ok=False)
    results = ROOT / "results"
    archive = results / "max31855_linux_evidence.tar.gz"
    index_path = results / "max31855_linux.json"
    verification_path = results / "max31855_linux_verification.json"
    for path in [archive, index_path, verification_path]:
        if path.exists():
            raise FileExistsError(path)
    origins = {}

    def copy_file(source, name):
        if source.is_symlink() or not source.is_file():
            raise ValueError(f"Expected regular source file: {source}")
        target = stage / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            raise FileExistsError(target)
        shutil.copyfile(source, target)
        try:
            origin = str(source.relative_to(ROOT))
        except ValueError:
            origin = f"packaging-work/{source.relative_to(work)}"
        origins[name] = origin

    def copy_tree(source, name, accept=lambda path: True):
        if not source.is_dir():
            raise FileNotFoundError(source)
        for path in sorted(source.rglob("*")):
            if path.is_file() and accept(path.relative_to(source)):
                copy_file(path, str(PurePosixPath(name) / path.relative_to(source)))

    full = ROOT / "build/max31855-linux-full-02"
    copy_tree(full, "full", include_observation)
    for run in ["smoke-01", "smoke-02", "smoke-03", "full-01"]:
        copy_tree(ROOT / f"build/max31855-linux-{run}",
                  f"development/{run}", include_observation)
    copy_tree(ROOT / "build/max31855-linux-validation", "development/observers")
    copy_tree(ROOT / "build/max31855-linux-scale-lookup-01", "scale-lookup",
              lambda path: path.name != "scale_lookup_probe")
    copy_tree(ROOT / "build/max31855-linux-sources", "source-inspection")
    copy_tree(ROOT / "build/max31855-linux-kernel-01", "kernel-build",
              lambda path: path.name != "linux-source.tar.gz" and
              ("binaries" not in path.parts or path.name == "config"))
    copy_tree(work / "licenses", "licenses/linux")
    for name in ["LICENSE", "NOTICE"]:
        copy_file(ROOT / name, f"licenses/buscraft/{name}")
    copy_file(ROOT / "build/max31855-linux-full-02-audit.json",
              "receipts/full-local-audit.json")
    for path in sorted((ROOT / "build").glob("max31855-linux-*.log")):
        copy_file(path, f"receipts/{path.name}")
    for name in ["test_max31855_audit.py", "test_max31855_linux_audit.py",
                 "test_max31855_program.py"]:
        copy_file(ROOT / "test" / name, f"tests/{name}")
    copy_file(Path(__file__), "tools/package_evidence.py")

    readme = stage / "README.md"
    readme.write_text("""# MAX31855/Linux retained observations

The eight-profile run completed 64 SPI reads with a real pinned Linux driver and
the unmodified upstream example utility connected to Buscraft RTL. Execution
integrity passed. The original numerical prediction did **not** pass: seven
profiles displayed an ambient temperature four times the predicted value. All
21 affected display rows remain in the evidence. The raw buffered words retain
fault flags; the example's temperature-only output does not display them.

`full/` contains captured experiment sources, upstream source files, kernel
configuration, console output and public-pin observations. `receipts/` retains
the original local audit, which verified executable and initramfs bytes too.
Those binary bytes are omitted from this archive. Its replay verifies saved
observations and hash consistency, not Linux execution or executable contents.

From this directory, with Python 3 and no third-party packages:

```sh
python3 -I -B full/source/experiments/max31855_linux/audit.py --input full --observations-only --output ../restored-audit.json
```

Exit status **1 is expected**: `execution_integrity` must be true,
`prediction_matched` false, and the seven `generic_values` discrepancies must
remain. The output path must not already exist. Compare its case metrics and
prediction errors with `receipts/full-local-audit.json`. The package manifest
records SHA-256 and byte size for every other file in this archive.

`development/` preserves the failed first smoke and first full attempt, and the
successful smoke runs. A fixture enable barrier was then added; the final run
uses it without modifying the driver or example utility. `kernel-build/`
retains setup failures, build logs, corrected header setup and source receipts.
`scale-lookup/` is a post-observation, ten-case check of the unmodified scale
lookup helper, with actual directory orders retained. `source-inspection/`
includes pinned recent source comparisons; no recent kernel was executed.

The frozen RTL baseline is 39baefd6d366a2acd9d109141b951e8599530738.
RTL time freezes between explicit bus requests. This is a digital, preloaded
frame experiment, not wall-clock or physical sensor timing, SDF, electrical or
silicon measurement, or a new Linux bug or tool-superiority claim.

Source files retain their own licenses. Linux source notices and license texts
are under `licenses/linux/`; Buscraft notices are under `licenses/buscraft/`.
No kernel image, module, executable utility, guest image, compiled simulation,
Docker image or full Linux archive is redistributed here.
""")
    origins["README.md"] = "generated package description"
    files = {}
    for path in sorted(stage.rglob("*")):
        if not path.is_file():
            continue
        magic = path.read_bytes()[:4]
        if magic == b"\x7fELF":
            raise ValueError(f"Unexpected executable: {path}")
        name = str(path.relative_to(stage))
        files[name] = {"sha256": sha(path), "bytes": path.stat().st_size,
                       "origin": origins[name]}
    manifest = {
        "schema": "max31855-linux-observation-manifest-v1",
        "baseline": BASELINE, "plan_sha256": PLAN,
        "files": files,
        "excluded": ["kernel and guest executables", "initramfs and module binaries",
                     "compiled RTL simulation", "full Linux archive and container image"],
    }
    write_json(stage / "manifest.json", manifest)
    with archive.open("xb") as output, gzip.GzipFile(fileobj=output, mode="wb", mtime=0) as zipped:
        with tarfile.open(fileobj=zipped, mode="w") as tar:
            for path in sorted(stage.rglob("*")):
                if path.is_file():
                    info = tar.gettarinfo(str(path), arcname=f"{PREFIX}/{path.relative_to(stage)}")
                    info.mtime = 0
                    info.uid = info.gid = 0
                    info.uname = info.gname = ""
                    info.mode = 0o644
                    with path.open("rb") as source:
                        tar.addfile(info, source)

    restored = safe_extract(archive, work / "restored")
    actual = {str(p.relative_to(restored)) for p in restored.rglob("*") if p.is_file()}
    assert actual == set(files) | {"manifest.json"}
    assert (restored / "manifest.json").read_bytes() == (stage / "manifest.json").read_bytes()
    for name, item in files.items():
        path = restored / name
        assert path.stat().st_size == item["bytes"] and sha(path) == item["sha256"], name
    restored_receipt = work / "restored-audit.json"
    command = [sys.executable, "-I", "-B", str(restored / "full/source/experiments/max31855_linux/audit.py"),
               "--input", str(restored / "full"), "--observations-only",
               "--output", str(restored_receipt)]
    process = subprocess.run(command, capture_output=True, text=True)
    (work / "restored-audit.log").write_text(process.stdout + process.stderr)
    write_json(work / "restored-audit-command.json", {"command": command, "returncode": process.returncode})
    saved = json.loads(restored_receipt.read_text())
    local = json.loads((restored / "receipts/full-local-audit.json").read_text())
    for receipt in [saved, local]:
        assert receipt["execution_integrity"] is True
        assert receipt["passed"] is False and receipt["prediction_matched"] is False
        assert [case["profile"] for case in receipt["metrics"]["cases"]] == PROFILES
        assert len(receipt["prediction_errors"]) == 7
        assert all(error["code"] == "generic_values" for error in receipt["prediction_errors"])
    assert process.returncode == 1
    assert saved["binary_bytes_verified"] is False and local["binary_bytes_verified"] is True
    assert saved["metrics"]["cases"] == local["metrics"]["cases"]
    assert saved["prediction_errors"] == local["prediction_errors"]
    assert saved["errors"] == local["errors"]
    assert saved["metrics"]["spi_reads"] == local["metrics"]["spi_reads"] == 64
    assert saved["auditor_sha256"] == local["auditor_sha256"]
    assert {str(p.relative_to(restored)) for p in restored.rglob("*") if p.is_file()} == actual
    for name, item in files.items():
        assert sha(restored / name) == item["sha256"], name
    scale = json.loads((restored / "scale-lookup/result/result.json").read_text())
    assert len(scale["cases"]) == 10 and scale["order_dependence_demonstrated"] is True
    assert scale["original_linux_prediction_unchanged"] is True
    for name, digest in scale["source_hashes"].items():
        assert sha(restored / "scale-lookup/source" / name) == digest
    cases = saved["metrics"]["cases"]
    limits = local["metrics"]["limits"] + [
        "Archived replay checks retained observations, not fresh Linux or RTL execution",
        "Executable bytes verified locally are omitted; archived binary hashes only check consistency",
        "Pinned Linux 5.13-rc1 execution; recent mainline comparison is source inspection only",
        "Scale lookup follow-up was designed after observing the discrepancy",
    ]
    index = {
        "schema": "max31855-linux-index-v1", "baseline": BASELINE,
        "status": "execution verified; original numerical prediction partly disproved",
        "execution_integrity": True, "prediction_matched": False,
        "plan_sha256": PLAN,
        "linux_revision": "50bdc4d44110acb5f45670227b16b9fbbaf08527",
        "source_manifest_sha256": sha(full / "source-manifest.json"),
        "full_local_audit_sha256": sha(restored / "receipts/full-local-audit.json"),
        "auditor_sha256": saved["auditor_sha256"],
        "observations": {
            "profiles": 8, "spi_reads": 64, "direct_results": 16,
            "raw_scans": 24, "displayed_scans": 24,
            "sampled_bits": sum(c["wire"]["metrics"]["sampled_bits"] for c in cases),
            "uart_frames": sum(c["wire"]["metrics"]["uart_frames"] for c in cases),
            "profiles_with_unexpected_ambient_scale": 7,
            "display_rows_with_unexpected_ambient_scale": 21,
            "scale_lookup_followup_cases": 10, "unit_tests": 45,
        },
        "prediction_errors": saved["prediction_errors"],
        "evidence": {"filename": archive.name, "sha256": sha(archive),
                     "bytes": archive.stat().st_size, "files": len(files) + 1,
                     "manifest_sha256": sha(stage / "manifest.json")},
        "verification": verification_path.name,
        "limits": limits,
    }
    write_json(index_path, index)
    write_json(verification_path, {
        "schema": "max31855-linux-packaged-observations-verification-v1",
        "status": "saved observations verified; original prediction failure retained",
        "archive_sha256": sha(archive), "index_sha256": sha(index_path),
        "manifest_sha256": sha(stage / "manifest.json"),
        "verified_archive_files": len(files) + 1,
        "restored_audit_sha256": sha(restored_receipt),
        "full_local_audit_sha256": sha(restored / "receipts/full-local-audit.json"),
        "auditor_sha256": saved["auditor_sha256"],
        "packager_sha256": sha(Path(__file__)),
        "restored_audit_exit_status": process.returncode,
        "execution_integrity": True, "prediction_matched": False,
        "prediction_discrepancies": 7,
        "case_metrics_match_full_local_audit": True,
        "prediction_errors_match_full_local_audit": True,
        "archive_binary_bytes_verified": False,
        "original_local_binary_bytes_verified": True,
        "baseline": BASELINE, "limits": limits,
    })
    print(json.dumps({"archive": str(archive), "sha256": sha(archive),
                      "files": len(files) + 1, "bytes": archive.stat().st_size,
                      "execution_integrity": True, "prediction_matched": False,
                      "prediction_discrepancies": 7}, indent=2))


if __name__ == "__main__":
    main()
