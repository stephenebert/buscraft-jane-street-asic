#!/usr/bin/env bash
# Run the pinned precheck using an explicitly patched, diagnostic PDK copy.
set -euo pipefail
: "${GITHUB_WORKSPACE:?}"
: "${PDK_ROOT:?}"
cd "$GITHUB_WORKSPACE/tt/precheck"
mapfile -t layouts < <(find "$GITHUB_WORKSPACE/build/download" -name '*.gds' -type f)
if [ "${#layouts[@]}" -ne 1 ]; then
  echo "Expected exactly one downloaded submission GDS" >&2
  exit 1
fi
submission_dir="$(dirname "${layouts[0]}")"
python - "$submission_dir" "$GITHUB_WORKSPACE/build/diagnostic-source-commit.txt" <<'PY'
import json
import re
import sys
from pathlib import Path
directory = Path(sys.argv[1])
metadata = json.loads((directory / 'pdk.json').read_text())
assert metadata['PDK'] == 'ihp-sg13cmos5l'
assert metadata['PDK_VERSION'] == '2bbec755dc67ca3db0261c3d6163e15735d66710'
commit = json.loads((directory / 'commit_id.json').read_text())['commit']
assert re.fullmatch(r'[0-9a-f]{40}', commit)
Path(sys.argv[2]).write_text(commit + '\n')
PY
# Use metadata from the source build, rather than the diagnostic checkout.
source_commit="$(cat "$GITHUB_WORKSPACE/build/diagnostic-source-commit.txt")"
git -C "$GITHUB_WORKSPACE" fetch --no-tags --depth=1 origin "$source_commit"
git -C "$GITHUB_WORKSPACE" show "${source_commit}:info.yaml" > "$submission_dir/info.yaml"
sha256sum "${layouts[0]}" | tee "$GITHUB_WORKSPACE/build/diagnostic-layout.sha256"
# Report liveness while the pinned checker has no progress messages. Record
# executable names and resource statistics, never arguments or environment data.
(
  while sleep 30; do
    date -u '+Precheck heartbeat %Y-%m-%dT%H:%M:%SZ'
    ps -eo pid=,comm=,etime=,pcpu=,rss=,stat= | awk '$2 ~ /klayout/ { print }' || true
  done
) &
heartbeat_pid=$!
trap 'kill "$heartbeat_pid" 2>/dev/null || true' EXIT
# Kill the process group at the deadline. A TERM-first timeout can lose its
# later KILL timer when Python exits before its KLayout child closes the pipe.
# Timeout remains failure; the workflow independently bounds this whole step.
timeout --verbose --signal=KILL 20m python precheck.py --gds "${layouts[0]}" --tech ihp-sg13cmos5l
