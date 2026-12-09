#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Export this accepted development experiment as an additive reviewer packet."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[2]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    if ROOT / "build" not in output.parents or not output.name.startswith("witness-reduction-"):
        raise ValueError("Use a new build/witness-reduction-* directory")
    inputs = {
        "ordinary": ROOT / "build/witness-reduction-ordinary-01",
        "event_priority": ROOT / "build/witness-reduction-event-01",
    }
    reports = {name: ROOT / "build/witness-reduction-audit-01" / (name + ".json") for name in inputs}
    audits = {name: read(path) for name, path in reports.items()}
    for name, run in inputs.items():
        report = audits[name]
        if report["status"] != "accepted" or report["algorithm"] != name:
            raise ValueError("missing accepted independent audit")
        for field, file in (("result_sha256", "result.json"), ("requests_sha256", "requests.jsonl"),
                            ("execution_sha256", "execution.json"), ("source_manifest_sha256", "source-manifest.json")):
            if report[field] != sha(run / file):
                raise ValueError("audited run changed: " + file)
        if read(run / "witness.json") != read(run / "result.json")["final_actions"]:
            raise ValueError("standalone witness differs from audited final history")
        for source, digest in read(run / "source-manifest.json").items():
            if sha(run / "source" / source) != digest:
                raise ValueError("source snapshot changed")
    if read(inputs["ordinary"] / "source-manifest.json") != read(inputs["event_priority"] / "source-manifest.json"):
        raise ValueError("algorithms did not execute identical sources")
    if audits["ordinary"]["final_actions"] != audits["event_priority"]["final_actions"]:
        raise ValueError("this packet expects the actual common final witness")
    output.mkdir(parents=True, exist_ok=False)
    shutil.copytree(inputs["ordinary"] / "source", output / "project")
    # Preserve per-file SPDX notices and supply both licenses present in the
    # source snapshot. The historical repair runner is GPL-2.0-only.
    shutil.copyfile(ROOT / "experiments/robust_trigger/LICENSE.GPL-2.0", output / "project/LICENSE.GPL-2.0")
    for name, run in inputs.items():
        shutil.copytree(run, output / "evidence" / name)
        shutil.copyfile(reports[name], output / "evidence" / (name + "-audit.json"))
    shutil.copyfile(inputs["ordinary"] / "witness.json", output / "witness.json")
    shutil.copyfile(ROOT / "demo/reviewer/runtime-manifest.json", output / "runtime-reference.json")
    shutil.copyfile(__file__, output / "package-builder.py")
    (output / "verify_inputs.py").write_text('''#!/usr/bin/env python3
import hashlib, json
from pathlib import Path
root = Path(__file__).resolve().parent
manifest = json.loads((root / "MANIFEST.json").read_text())
for name, expected in manifest["files"].items():
    path = (root / name).resolve()
    if root not in path.parents or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise SystemExit("Packet input changed: " + name)
print("Verified %d packet inputs" % len(manifest["files"]))
''')
    (output / "reproduce.sh").write_text('''#!/bin/sh
set -eu
cd "$(dirname "$0")"
tag="${1:-replay-01}"
case "$tag" in ''|*[!a-zA-Z0-9_-]*) echo "Use a simple new run name" >&2; exit 2;; esac
python3 -B verify_inputs.py
cd project
python3 -B experiments/witness_reduction/reduce.py --algorithm ordinary --output "build/witness-reduction-ordinary-$tag"
python3 -B experiments/witness_reduction/audit.py --run "build/witness-reduction-ordinary-$tag" --output "build/witness-reduction-audits-$tag/ordinary.json"
python3 -B experiments/witness_reduction/reduce.py --algorithm event_priority --output "build/witness-reduction-event-$tag"
python3 -B experiments/witness_reduction/audit.py --run "build/witness-reduction-event-$tag" --output "build/witness-reduction-audits-$tag/event_priority.json"
''')
    (output / "reproduce.sh").chmod(0o755)
    (output / "README.md").write_text('''# Automatically reduced I2C firmware regression

This additive reviewer packet contains a real known firmware defect, automatic
reduction, the existing firmware repair, raw public-port observations and an
independent audit. It does not replace the previous full reviewer release.

The unpadded seed reads one byte from register 0x0e at address 0x20, ends that
read with NACK/STOP, then performs a two-byte read at unrelated address 0x22.
The original 61-word trigger incorrectly fires on the second address bit of
the following transaction. Both reducers replace the following read with a
complete NACKed address probe. The result uses 45 clocked bits instead of 81.

The original firmware still fails; the existing 64-word repair passes on the
identical traffic. Neither action alone triggers the event. All three smaller
single-operation neighbors pass. This is one-minimal under the declared grammar,
not a claim that no shorter waveform can exist.

## Replay

Run `./reproduce.sh` from any working directory. Use a different argument such
as `./reproduce.sh replay-02` to keep another execution beside the first.
The script verifies input hashes, reruns both reductions and audits the newly
recorded raw evidence. It does not reuse stored simulation answers. Results go
under `project/build/`. Simulation uses only a local Docker Unix socket,
`$HOME/.docker/run/docker.sock`, with container networking disabled.

Prerequisites: Python 3.9 or newer, Docker, and the existing Linux ARM64 image
`sha256:2865102e90dd6dcb7295bb74f0a0d6f486e33621f386987c1ffb97dad970e80f`.
The image is not included and is not pulled automatically. `runtime-reference.json`
records its dependency versions. Validation here uses the already cached runtime
on the development laptop. A fresh-machine installation, alternate image and
other platforms have not been validated by this packet.

For a single final-history replay, from `project/` run:

```
python3 -B experiments/witness_reduction/replay.py --actions ../witness.json --variant original --output build/witness-reduction-single-original
python3 -B experiments/witness_reduction/replay.py --actions ../witness.json --variant repaired --output build/witness-reduction-single-repaired
```

Inspect `classification.json` and `raw/witness.csv` in each replay's case directory.
The complete reduction audit provides stronger provenance and minimality checks
than those two convenience commands alone.

## Evidence and limits

`evidence/` retains both full executions and their independently accepted audit
reports. The ordinary structure-aware search used 10 uncached search replays;
the event-priority ordering used 5. Both found the same witness. Each then used
one additional repaired replay. Certification reused already executed cases;
every cache hit and rejected candidate is recorded.

This is one known development defect, discovered earlier through source review.
The order was designed with that defect known. The counts establish only the
recorded outcome on this seed; elapsed times also reflect serial execution on
one laptop and uncontrolled host/runtime warming. No general speed advantage,
unseen-bug discovery, new reduction algorithm or superiority over another ASIC
is established. Legal resolved-wire fixtures are used here; no native driver
or physical chip executes in this experiment. Existing native-driver evidence
belongs to the separate 220-case firmware-repair study.

Source files retain their SPDX license notices. Apache-2.0 and GPL-2.0 license
texts are in `project/`; preserve the relevant notices when reusing files.
''')
    files = {str(path.relative_to(output)): sha(path) for path in sorted(output.rglob("*")) if path.is_file()}
    manifest = dict(schema="witness-reduction-packet-v1", files=files,
                    source_manifest_sha256=audits["ordinary"]["source_manifest_sha256"],
                    input_audits={name: sha(path) for name, path in reports.items()},
                    runtime_image_included=False)
    (output / "MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(dict(output=str(output), files=len(files), manifest_sha256=sha(output / "MANIFEST.json"))))


if __name__ == "__main__":
    main()
