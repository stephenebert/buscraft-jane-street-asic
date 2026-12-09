#!/usr/bin/env bash
set -euo pipefail
candidate_work=$1
candidate_environment=$2
candidate_gds=$3
case "$candidate_work" in /work/build/reset-precheck-*) ;; *) exit 2;; esac
case "$candidate_environment" in /work/build/reset-precheck-*) ;; *) exit 2;; esac
export PDK=ihp-sg13cmos5l
export PDK_ROOT=/work/build/physical-closure-tools/pdk
export PATH="/work/build/official-precheck-local/runtime/bin:$PATH"
unset PYTHONPATH NIX_PYTHONPATH
export PYTHONDONTWRITEBYTECODE=1
"$candidate_environment/venv/bin/python" "$candidate_work/verify_environment.py" "$candidate_work"
cd "$candidate_work/tools/precheck"
exec timeout --signal=KILL 180m "$candidate_environment/venv/bin/python" precheck.py \
  --gds "$candidate_gds" --tech ihp-sg13cmos5l
