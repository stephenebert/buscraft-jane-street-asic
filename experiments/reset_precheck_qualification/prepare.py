#!/usr/bin/env python3
"""Snapshot exact cached official sources for a fresh local native build."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--output", type=Path, required=True)
parser.add_argument("--container", default="protocol-physical-closure")
args = parser.parse_args()
output = args.output.resolve()
assert output.parent == ROOT / "build" and output.name.startswith("reset-precheck-")
output.mkdir(exist_ok=False)
old = ROOT / "build/official-precheck-local"
baseline = json.loads((old / "readiness.json").read_text())
(output / "source-packages").mkdir()
for name, expected in baseline["source_archives_sha256"].items():
    path = old / "source-packages" / name
    assert sha(path) == expected, name
    shutil.copyfile(path, output / "source-packages" / name)
shutil.copytree(old / "tools", output / "tools", ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".git"))
for name, expected in baseline["tool_copy_sha256"].items():
    assert sha(output / "tools" / name) == expected, name
for name in ("build-shell.nix", "bootstrap.sh"):
    shutil.copyfile(HERE / name, output / name)
(output / "baseline.json").write_text(json.dumps(baseline, indent=2) + "\n")
internal = str(Path("/work") / output.relative_to(ROOT))
command = ["docker", "exec", args.container, "bash", "-lc",
           f'nix-shell {internal}/build-shell.nix --run "bash {internal}/bootstrap.sh {internal}"']
# Names are passed into a shell in this one command; allow only a simple suffix.
assert all(c.isalnum() or c in "-_" for c in output.name), "Unsafe output name"
report = dict(schema="isolated-reset-precheck-native-preparation-v1", status="prepared",
              source_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
              original_readiness_sha256=sha(old / "readiness.json"),
              copied_source_archives_sha256=baseline["source_archives_sha256"],
              copied_official_tools_sha256=baseline["tool_copy_sha256"], command=command,
              scripts_sha256={name: sha(output / name) for name in ("build-shell.nix", "bootstrap.sh")})
(output / "preparation.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
print(json.dumps(command))
