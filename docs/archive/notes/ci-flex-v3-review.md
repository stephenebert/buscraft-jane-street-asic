# Current-design CI check

The Buscraft test workflow now selects `flex-v3`, including its pin-routing
tests and release-evidence rejection controls. It previously selected the
historical fixed-bank `flex-v2` circuit. Legacy RTL and reset tests remain
explicitly labeled. The physical configuration's stale description was also
corrected; no RTL or physical setting changed.

All six verification blocks in the updated workflow passed locally on
October 11, 2026:

| Check | Result |
| --- | --- |
| Firmware and validation tools | 109 pytest tests passed |
| Reviewer acceptance gates | 42 pytest tests passed |
| Routing source binding and release rejection controls | 40 unittest tests passed |
| Current Buscraft RTL | 5 passed, including routing conflicts and reset |
| Retained legacy RTL | 15 passed |
| Retained legacy reset | 24 cases / 898 checks; default-SDK subset 2 cases / 42 checks |

The [result record](../../../results/ci_flex_v3_verification.json) identifies the
compact evidence archive (`results/ci_flex_v3_evidence.tar.gz`, not included). It contains
the exact commands, logs, RTL results XML, reset receipts, runtime recipes,
image identities and source manifest. All 1,754 tested source files match
`89085e966ec6fc76b6359b25a2984078b355b9cd` except the two files reproduced in
`tested-source.patch`: `.github/workflows/test.yaml` and `src/config.json`.
The latter difference changes only its `//` description.

This was **local ARM64 verification, not a hosted GitHub Actions run**.
The base reviewer image was reused; `test/requirements.txt` was installed in
a new derivative image. Python 3.11.14, cocotb 2.0.1 and pytest 8.4.2 were
used. The pytest transitive versions are recorded but are not hash-pinned by
that requirements file. Tests ran offline with two container CPUs and 4 GB
memory. They do not rerun the physical flow, gate simulation or timing.

Two setup failures remain in the archive. The first harness extracted no
commands because its regular expression was greedy; that attempt is marked
invalid, and the corrected harness requires six blocks. The next attempt
passed the unit tests but could not launch Icarus because a symlink changed
the packaged compiler wrapper's base directory. A forwarding script fixed
the launch. Neither attempt is counted as a passing RTL run.

## Restore and inspect

From a full-history repository checkout, use Python 3.11.14 or newer, Git and
a local Docker engine. The recorded environment is Apple-silicon macOS with
Linux ARM64 containers. These commands create a new directory; keep an
existing attempt and choose a different name if it already exists.

```sh
ci_repo="$(pwd)"
ci_run="$ci_repo/build/ci-flex-v3-reproduce"
mkdir -p "$ci_repo/build"
mkdir "$ci_run"
mkdir "$ci_run/evidence" "$ci_run/source" "$ci_run/observed"

python3 - "$ci_repo" "$ci_run" <<'PY'
import hashlib, json, pathlib, sys, tarfile
repo, run = map(pathlib.Path, sys.argv[1:])
receipt = json.loads((repo / "results/ci_flex_v3_verification.json").read_text())
archive = repo / receipt["evidence"]["path"]
assert hashlib.sha256(archive.read_bytes()).hexdigest() == receipt["evidence"]["sha256"]
with tarfile.open(archive, "r:gz") as tar:
    tar.extractall(run / "evidence", filter="data")
manifest = json.loads((run / "evidence/manifest.json").read_text())
for name, expected in manifest["files"].items():
    data = (run / "evidence" / name).read_bytes()
    assert len(data) == expected["bytes"]
    assert hashlib.sha256(data).hexdigest() == expected["sha256"], name
print("Evidence files match their recorded hashes.")
PY

git archive 89085e966ec6fc76b6359b25a2984078b355b9cd | tar -x -C "$ci_run/source"
git -C "$ci_run/source" apply "$ci_run/evidence/tested-source.patch"

python3 - "$ci_run" <<'PY'
import hashlib, json, pathlib, sys
run = pathlib.Path(sys.argv[1])
manifest = json.loads((run / "evidence/tested-source-manifest.json").read_text())
for name, expected in manifest["files"].items():
    data = (run / "source" / name).read_bytes()
    assert len(data) == expected["bytes"]
    assert hashlib.sha256(data).hexdigest() == expected["sha256"], name
print("All 1,754 tested source files restored exactly.")
PY
```

The archive omits VCDs, simulator products, image layers and the full source
copy. `omitted-artifacts.json` identifies those omissions; source files are
restored above. The unmodified reset receipt still names its omitted waveform
and executable artifacts. The compact archive does not independently supply
those bytes.

## Execute the recorded commands

The successful run used the cached base image identified in
`base-image-inspect.json`. If that image is unavailable, first build its
recorded dependency recipe. This requires internet access for installation:

```sh
docker build --platform linux/arm64 \
  -t protocol-emulator-reviewer:c23ef8aecb69-arm64 \
  "$ci_run/source/demo/reviewer"
```

The receipt does not claim this base rebuild was performed for the CI check.
The [runtime manifest](../../../demo/reviewer/runtime-manifest.json) identifies its
pinned tools and downloads. A rebuild's image ID may differ; retain that
identity with the new observations.

Build the small CI layer, then execute the six workflow verification blocks
offline. The runner reads the restored workflow itself; it does not substitute
a separate test list. The archived observations remain untouched.

```sh
docker build --platform linux/arm64 -t protocol-ci-flex-v3:reproduce \
  "$ci_run/evidence/runtime"
docker image inspect protocol-ci-flex-v3:reproduce \
  > "$ci_run/observed/image-inspect.json"
docker run --rm --network none --cpus 2 --memory 4g \
  --mount "type=bind,source=$ci_run/source,target=/work" \
  --mount "type=bind,source=$ci_run/evidence,target=/evidence,readonly" \
  --mount "type=bind,source=$ci_run/observed,target=/receipt" \
  protocol-ci-flex-v3:reproduce python /evidence/run.py
```

`observed/report.json` must contain six zero-exit steps and `status: passed`.
The current RTL XML is `source/test/output/flex-v3-results.xml`: expect five
tests, no failures and no skips. The legacy XML contains fifteen tests. The
reset details are in `source/build/reset-interface/report.json`. Package
installation and artifact upload are not among these six verification blocks;
no hosted job or artifact upload is asserted by this result.
