#!/usr/bin/env python3
"""Assert the exact official Python/CLI prerequisites in the isolated runtime."""
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

output = Path(sys.argv[1])
requirements = {}
for line in (output / "tools/precheck/requirements.txt").read_text().splitlines():
    if "==" in line and not line.lstrip().startswith("#"):
        name, version = line.strip().split("==")
        assert importlib.metadata.version(name) == version, (name, version)
        requirements[name] = version
assert len(requirements) == 8
assert sys.version_info[:3] == (3, 11, 14), sys.version
assert platform.machine() in ("aarch64", "arm64"), platform.machine()
import gdstk
import klayout.db
import klayout.rdb
import yaml
import numpy

def command(argv):
    return subprocess.check_output(argv, text=True).strip()

versions = {"klayout": command(["klayout", "-v"]), "magic": command(["magic", "--version"])}
assert versions == {"klayout": "KLayout 0.30.4", "magic": "8.3.568"}, versions
pdk = Path(os.environ["PDK_ROOT"])
assert command(["git", "-C", str(pdk), "rev-parse", "HEAD"]) == "2bbec755dc67ca3db0261c3d6163e15735d66710"
subprocess.run(["git", "-C", str(pdk), "diff", "--quiet", "HEAD", "--"], check=True)
tools = {name: dict(path=shutil.which(name), realpath=str(Path(shutil.which(name)).resolve()),
                   sha256=hashlib.sha256(Path(shutil.which(name)).read_bytes()).hexdigest())
         for name in ("klayout", "magic")}
report = dict(status="ready", python=sys.version, architecture=platform.machine(),
              requirements=requirements, cli_versions=versions, tools=tools,
              imported_modules={name: str(mod.__file__) for name, mod in
                  (("gdstk", gdstk), ("klayout.db", klayout.db), ("klayout.rdb", klayout.rdb),
                   ("yaml", yaml), ("numpy", numpy))},
              pdk_commit="2bbec755dc67ca3db0261c3d6163e15735d66710", pdk_tracked_files_clean=True,
              limitations=["Native Linux ARM64 build of the exact pinned Python source versions; prior hosted CI used Linux x86-64.",
                           "Same version does not establish cross-architecture binary identity."])
(output / "environment.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
