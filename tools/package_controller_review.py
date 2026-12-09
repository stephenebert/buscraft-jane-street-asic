#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Package saved controller qualifications without rerunning or changing them."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BASELINE = "39baefd6d366a2acd9d109141b951e8599530738"
RESULT = "results/micropython_memory_repair_20261017.json"
NEW = "build/micropython-memory-20261017-01"
OLD = "build/micropython-controller-20261017-01"
PROBE = "build/board-memory-probe-20261017-02"
EARLIER_PROBE = "build/board-memory-probe-20261017-01"
RUNS = ("micropython-128k-01", "micropython-256k-01", "cpython-01")
VM_SHA = "289fea435e23c025598b4983ea19d2962a0cdab916d853b8ddeb1cf0c03dd9d8"
UPSTREAM = {
    ".": "647c8b96cae7e202c7a020395b7cfe65e5b8ce04",
    "lib/berkeley-db-1.xx": "0f3bb6947c2f57233916dccd7bb425d7bf86e5a6",
    "lib/mbedtls": "107ea89daaefb9867ea9121002fbbdf926780e98",
    "lib/micropython-lib": "34c4ee1647ac4b177ae40adf0ec514660e433dc0",
}
READING = (
    "LICENSE", "NOTICE", "docs/micropython-controller-check.md", RESULT,
    "results/micropython_controller_20261017.json",
    "experiments/micropython_controller/README.md",
    "test/test_controller_program_memory.py",
    "test/test_micropython_controller_audit.py",
    "tools/package_controller_review.py", "test/test_package_controller_review.py",
    "demo/asic-bringup/memory_check.py", "docs/board-memory-check.md",
    "test/test_board_memory_check.py",
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def safe_name(name):
    require(isinstance(name, str) and name and "\\" not in name and "\0" not in name,
            "Unsafe archive name")
    require(not PurePosixPath(name).is_absolute()
            and all(p not in ("", ".", "..") for p in name.split("/")),
            "Unsafe archive name: " + name)
    return name


def sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def encode(value):
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()


def git(root, *args):
    return subprocess.check_output(
        ["git", "-c", "core.hooksPath=/dev/null", *args], cwd=root,
        env=dict(os.environ, GIT_NO_REPLACE_OBJECTS="1"))


def regular(root, name):
    path = root
    for part in safe_name(name).split("/"):
        path = path / part
        require(not path.is_symlink(), "Linked evidence: " + str(path))
    require(path.is_file(), "Missing regular file: " + str(path))
    return path


def verify(path):
    """Read and hash every member; never extract or execute archive contents."""
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        names = [i.filename for i in infos]
        require(len(names) == len(set(names)), "Duplicate archive member")
        for info in infos:
            safe_name(info.filename)
            require(stat.S_ISREG(info.external_attr >> 16), "Nonregular archive member")
        manifest = json.loads(archive.read("MANIFEST.json"))
        require(set(names) == set(manifest["files"]) | {"MANIFEST.json"},
                "Archive inventory differs")
        for name, expected in manifest["files"].items():
            digest = hashlib.sha256()
            size = 0
            with archive.open(name) as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    size += len(block)
                    digest.update(block)
            require(size == expected["bytes"] and digest.hexdigest() == expected["sha256"],
                    "Archive checksum differs: " + name)
            require(archive.getinfo(name).external_attr >> 16 == stat.S_IFREG | expected["mode"],
                    "Archive mode differs: " + name)
    return {"archive": str(path), "bytes": path.stat().st_size,
            "sha256": sha(path), "files": len(names), "verified": True}


def probe_record(evidence_root):
    """Validate the separate helper run without expanding controller qualification."""
    folder = evidence_root / PROBE
    execution = json.loads(regular(folder, "execution.json").read_text())
    observation = json.loads(regular(folder, "micropython.log").read_text())
    sources = json.loads(regular(folder, "source-manifest.json").read_text())
    require(execution["exit_code"] == 0 and execution["sources_unchanged"] is True
            and execution["unit_tests_exit"] == 0 and execution["unit_tests"] == 7,
            "Memory helper execution did not pass")
    require(execution["actual_board_run"] is False and execution["runtime_sha256"] == VM_SHA,
            "Memory helper runtime or scope differs")
    command = execution["command"]
    require(command[command.index("-X") + 1] == "heapsize=128K", "Memory helper heap differs")
    require(observation["status"] == "completed" and observation["implementation"] == "micropython"
            and observation["board_qualification"] is False and observation["rp2_port_observed"] is False
            and observation["sdk_module_already_loaded"] is False
            and observation["reserve_requested"] == observation["reserve_obtained"] == 2048,
            "Memory helper observation or scope differs")
    require("demo/asic-bringup/memory_check.py" in sources, "Missing memory helper source")
    for name, expected in sources.items():
        require(sha(regular(folder, "source/" + name)) == expected,
                "Memory helper captured source differs: " + name)
    return {"evidence": PROBE, "earlier_revision": EARLIER_PROBE,
            "scope": "Separate Unix helper-only check; not a board or 13-case requalification",
            "actual_board_run": False, "heap": "128K", "unit_tests": 7,
            "runtime_sha256": VM_SHA, "source_manifest": sources}


def readme(commit):
    return f"""# Buscraft controller evidence

This additive packet records controller software checks from source snapshots
that match commit `{commit}`. The frozen hardware remains `{BASELINE}`.
It contains all three repaired 13-case runs, their public-pin observations,
audits and regressions, and the earlier failures and baseline observations.
No simulation is run during packaging. Earlier review and engineering releases
are unchanged. The original receipts retain their capture-time paths and claims;
in particular the earlier attribution of the 128 KiB failure to receipt hashing
was wrong. See `evidence/{NEW}/diagnosis.json` and the updated report at
`source/docs/micropython-controller-check.md` for the corrected diagnosis.

The full workload passes in the actual MicroPython Unix VM at 128 KiB and
256 KiB, and in CPython, with identical public traces. An invalid 129-word
image previously reached a temporary tuple allocation before capacity checking.
The repair validates the bounded image first. The client, retained case reports
and 13-case plan were not reduced. At the last checkpoint the 128 KiB run had
36,224 bytes free after collection; that is not a peak-memory measurement.

## Inspect and independently re-audit the saved runs

Verify this ZIP before extraction with the package tool in the full repository:

```sh
python3 -B tools/package_controller_review.py verify /path/to/controller-evidence.zip
```

Extract to a new directory. From its root, Python 3.10+ and the standard library
can re-audit all three observations without a simulator or network. These calls
leave the original audit files intact:

```sh
PYTHONPATH=source python3 -B - <<'PY'
from pathlib import Path
from experiments.micropython_controller.audit import audit
for run in {RUNS!r}:
    print(run, audit(Path("evidence/{NEW}") / run))
PY
```

`MANIFEST.json` binds every other member's bytes, mode and origin; `SOURCE.json`
records source/runtime identities, exclusions and preservation checks. These
hashes are integrity checks, not a third-party attestation. All three new run
source snapshots are preserved. Current runnable source closure is in `source/`;
use the release's complete Git bundle for the full repository and history.

## Fresh execution and runtime sources

Follow `source/experiments/micropython_controller/README.md` in a full checkout.
Mount it at `/work` in the documented Linux dependency container. This packet
does not include that container, Icarus, cocotb, CPython or Tiny Tapeout firmware.
The exact tested MicroPython Linux aarch64 executable is included at
`runtime/micropython` (SHA-256 `{VM_SHA}`); use the matching Linux architecture,
not macOS or an x86-only runtime.
Place that binary at a chosen Linux path and pass its absolute path to `--runtime`.
Its upstream source archives, embedded license notices, commit identities and
recorded build logs are included. The build used `MICROPY_PY_FFI=0`; FFI is unused
here. A different compiler/path can produce a different binary hash and requires
explicit provenance review before changing the auditor's reviewed identity.

`runtime/sources/micropython.tar` contains the main upstream Git archive. The
other three source archives fill `lib/berkeley-db-1.xx`, `lib/mbedtls`, and
`lib/micropython-lib` at their recorded commits. Uninitialized submodules, Git
metadata, object caches and simulator-generated executables are not included;
they are not inputs to the saved-observation auditor. MicroPython's MIT and
third-party notices remain in its sources; see `runtime/LICENSE` and
`runtime/ATTRIBUTION.md`. Authored project material retains LICENSE and NOTICE.

## Limits

This tests actual Unix MicroPython controller code against an SDK-shaped socket
facade and unchanged RTL. It does not execute the RP2350 port or board SDK,
PWM registers, USB or physical pins. Modeled API timing is not interpreter wall
time. It qualifies this workload, not every heap state or available board RAM.
Digital RTL checks have no SDF; there are no pad, package, supply, thermal,
physical board or silicon measurements. The 32 KiB negative remains a failure.

## Separate board-memory measurement helper

`source/docs/board-memory-check.md` describes the opt-in probe intended for a
future quiescent board session. Its seven unit tests and helper-only Unix
128 KiB run are preserved at `evidence/{PROBE}/`; the earlier helper revision
is retained at `evidence/{EARLIER_PROBE}/`. The final run imports the controller
modules and receipt dependencies and obtains one 2,048-byte allocation. It does
not construct the board SDK or a controller, touch GPIO, or qualify board RAM.
The operator must separately run the intended workload after the actual SDK's
normal startup. This new helper was not part of the preserved 26-source,
13-case qualification; those snapshots and memory figures are unchanged.
"""


def package(root, evidence_root, commit_arg, output):
    commit = git(root, "rev-parse", "--verify", commit_arg + "^{commit}").decode().strip()
    require(not output.exists() and output.suffix == ".zip", "Use a new ZIP path")
    result = json.loads(regular(root, RESULT).read_text())
    require(result["status"] == "passed" and result["frozen_hardware_baseline"] == BASELINE,
            "Unexpected result identity")
    require(set(result["qualifications"]) == set(RUNS)
            and all(v["passed"] and v["cases"] == 13 for v in result["qualifications"].values()),
            "Expected all three complete qualifications")
    files = {}
    excluded = {}

    def add(name, value, origin, mode=0o644):
        safe_name(name)
        require(name not in files, "Duplicate payload member: " + name)
        files[name] = (value, origin, mode)

    for name, expected in result["evidence_sha256"].items():
        require(sha(regular(evidence_root, NEW + "/" + name)) == expected,
                "Result evidence differs: " + name)
    closure = json.loads(regular(evidence_root, NEW + "/" + RUNS[0] + "/sources.json").read_text())
    for run in RUNS:
        source_record = json.loads(regular(evidence_root, NEW + "/" + run + "/sources.json").read_text())
        require(source_record == closure, "Qualification source closures differ")
        for name, expected in closure.items():
            require(sha(regular(evidence_root, NEW + "/" + run + "/source/" + name)) == expected,
                    "Captured source differs: " + name)
    probe = probe_record(evidence_root)
    selected = set(closure) | set(READING) | set(probe["source_manifest"])
    for name in sorted(selected):
        data = git(root, "show", commit + ":" + safe_name(name))
        require(regular(root, name).read_bytes() == data, "Selected source differs from commit: " + name)
        if name in closure:
            require(hashlib.sha256(data).hexdigest() == closure[name], "Committed execution source differs: " + name)
        if name in probe["source_manifest"]:
            require(hashlib.sha256(data).hexdigest() == probe["source_manifest"][name],
                    "Committed memory helper source differs: " + name)
        add("source/" + name, data, "commit:" + commit + ":" + name)
    for name in ("src/flex_core.v", "src/flex_loader.v", "src/flex_top.v"):
        require(git(root, "show", BASELINE + ":" + name) == files["source/" + name][0],
                "Frozen RTL differs: " + name)
    for folder in (NEW, OLD, PROBE, EARLIER_PROBE):
        base = evidence_root / folder
        require(base.is_dir() and not base.is_symlink(), "Missing evidence folder")
        for path in sorted(base.rglob("*")):
            relative = path.relative_to(base)
            if relative.parts[0] == "micropython" or "__pycache__" in relative.parts:
                continue
            require(not path.is_symlink(), "Linked evidence entry: " + str(path))
            if not path.is_file():
                continue
            name = path.relative_to(evidence_root).as_posix()
            if "sim_build" in relative.parts:
                excluded[name] = {"sha256": sha(path), "bytes": path.stat().st_size,
                                  "reason": "Generated simulator executable/cache; raw observations and sources retained"}
                continue
            add("evidence/" + name, path, "saved:" + name)
    for row in json.loads(regular(evidence_root, OLD + "/retained-observations.json").read_text()):
        require(sha(regular(evidence_root, OLD + "/" + row["path"])) == row["sha256"],
                "Retained failure differs: " + row["path"])
    upstream = evidence_root / OLD / "micropython"
    binary = regular(upstream, "ports/unix/build-standard/micropython")
    require(sha(binary) == VM_SHA, "Reviewed runtime identity differs")
    add("runtime/micropython", binary, "reviewed Unix VM", 0o755)
    add("runtime/LICENSE", regular(upstream, "LICENSE"), "MicroPython upstream license")
    add("runtime/ATTRIBUTION.md", b"MicroPython v1.26.1 by Damien P. George and contributors.\n"
        b"Includes Berkeley DB 1.xx, Mbed TLS and micropython-lib sources and their notices.\n"
        b"MicroPython LICENSE identifies additional bundled components; full pinned source archives\n"
        b"are provided for their copyright and license notices. See SOURCE.json for exact revisions.\n",
        "package attribution")
    with tempfile.TemporaryDirectory(prefix="buscraft-controller-") as temporary:
        runtime_sources = {}
        for folder, revision in UPSTREAM.items():
            checkout = upstream / folder
            require(git(checkout, "rev-parse", "HEAD").decode().strip() == revision,
                    "Upstream revision differs: " + folder)
            require(not git(checkout, "status", "--porcelain", "--untracked-files=no").strip(),
                    "Modified upstream source: " + folder)
            name = "micropython" if folder == "." else folder.split("/")[-1]
            archive = Path(temporary) / (name + ".tar")
            git(checkout, "archive", "--format=tar", "--output=" + str(archive), revision)
            add("runtime/sources/" + archive.name, archive, "upstream:" + folder + ":" + revision)
            runtime_sources[folder] = {"commit": revision, "archive": "runtime/sources/" + archive.name}
        source = {"schema": "buscraft-controller-review-v1", "documentation_commit": commit,
                  "documentation_tree": git(root, "rev-parse", commit + "^{tree}").decode().strip(),
                  "frozen_hardware_baseline": BASELINE, "captured_sources_match_commit": closure,
                  "runtime_sha256": VM_SHA, "runtime_sources": runtime_sources,
                  "runtime_platform": "Linux aarch64, dynamically linked glibc ELF",
                  "runtime_build_flags": ["MICROPY_PY_FFI=0"], "excluded_files": excluded,
                  "separate_memory_probe": probe,
                  "archive_scope": "Controller qualification only; no thermal or routed Linux study"}
        add("SOURCE.json", encode(source), "package identity")
        add("README.md", readme(commit).encode(), "package instructions")
        manifest = {"schema": "buscraft-controller-files-v1", "files": {}}
        for name, (value, origin, mode) in sorted(files.items()):
            size = value.stat().st_size if isinstance(value, Path) else len(value)
            digest = sha(value) if isinstance(value, Path) else hashlib.sha256(value).hexdigest()
            manifest["files"][name] = {"bytes": size, "sha256": digest, "mode": mode, "origin": origin}
        add("MANIFEST.json", encode(manifest), "archive manifest")
        output.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for name, (value, _, mode) in sorted(files.items()):
                info = zipfile.ZipInfo(name, (2026, 10, 17, 0, 0, 0))
                info.create_system = 3
                info.external_attr = (stat.S_IFREG | mode) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                if isinstance(value, Path):
                    with value.open("rb") as src, archive.open(info, "w") as dst:
                        for block in iter(lambda: src.read(1024 * 1024), b""):
                            dst.write(block)
                else:
                    archive.writestr(info, value)
        report = verify(output)
    report.update(source_commit=commit, source_files=len(selected), preserved_previous_evidence=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    build = actions.add_parser("build")
    build.add_argument("--source-commit", required=True)
    build.add_argument("--evidence-root", type=Path, default=ROOT)
    build.add_argument("--output", required=True, type=Path)
    check = actions.add_parser("verify")
    check.add_argument("archive", type=Path)
    args = parser.parse_args()
    report = (package(ROOT, args.evidence_root.resolve(), args.source_commit, args.output.resolve())
              if args.action == "build" else verify(args.archive.resolve()))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
