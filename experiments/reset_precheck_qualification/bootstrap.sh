#!/usr/bin/env bash
# Run within the new pinned build shell in the existing local ARM container.
# Does not write the historical runtime, source archives or tools checkout.
set -euo pipefail
candidate_work=$1
case "$candidate_work" in /work/build/reset-precheck-*) ;; *) exit 2;; esac
candidate_runtime=/work/build/official-precheck-local/runtime
unset PYTHONPATH NIX_PYTHONPATH
export PYTHONDONTWRITEBYTECODE=1
export PIP_DISABLE_PIP_VERSION_CHECK=1
export PIP_CACHE_DIR="$candidate_work/pip-cache"
export TMPDIR="$candidate_work/tmp"
export CMAKE_BUILD_PARALLEL_LEVEL=2
export KLAYOUT_SETUP_MULTICORE=2
mkdir -p "$TMPDIR" "$candidate_work/wheels" "$candidate_work/src"
"$candidate_runtime/bin/python3" -m venv "$candidate_work/venv"
candidate_python="$candidate_work/venv/bin/python"
"$candidate_python" -m pip install --only-binary=:all: --no-deps \
  setuptools==70.3.0 wheel==0.45.1 scikit_build_core==0.11.6 pathspec==0.12.1 \
  numpy==1.26.4 packaging==24.1 iniconfig==2.0.0 pluggy==1.5.0 \
  pytest==8.2.2 pyyaml==6.0.1 > "$candidate_work/python-deps.log" 2>&1
tar -xzf "$candidate_work/source-packages/gdstk-0.9.52.tar.gz" -C "$candidate_work/src"
tar -xzf "$candidate_work/source-packages/klayout-0.28.17.post1.tar.gz" -C "$candidate_work/src"
"$candidate_python" -m pip wheel --no-deps --no-build-isolation \
  "$candidate_work/src/gdstk-0.9.52" -w "$candidate_work/wheels" \
  > "$candidate_work/gdstk-build.log" 2>&1
"$candidate_python" -m pip wheel --no-deps --no-build-isolation \
  "$candidate_work/src/klayout-0.28.17.post1" -w "$candidate_work/wheels" \
  > "$candidate_work/klayout-build.log" 2>&1
"$candidate_python" -m pip install --no-index --no-deps "$candidate_work/wheels/"*.whl \
  > "$candidate_work/install-built-wheels.log" 2>&1
"$candidate_python" -m pip freeze --all > "$candidate_work/python-freeze.txt"
"$candidate_python" - "$candidate_work" <<'PY'
import importlib.metadata, json, platform, subprocess, sys
from pathlib import Path
base=Path(sys.argv[1])
requirements={}
for line in (base/'tools/precheck/requirements.txt').read_text().splitlines():
    if '==' in line and not line.lstrip().startswith('#'):
        name,version=line.strip().split('==')
        assert importlib.metadata.version(name)==version,(name,version)
        requirements[name]=version
import gdstk, klayout.db, klayout.rdb, yaml, numpy
assert sys.version_info[:2]==(3,11),sys.version
base.joinpath('python-ready.json').write_text(json.dumps(dict(status='ready',python=sys.version,
    architecture=platform.machine(),requirements=requirements),indent=2)+'\n')
PY
