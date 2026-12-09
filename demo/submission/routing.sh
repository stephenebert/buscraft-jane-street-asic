#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Current configurable-routing release. Historical entry points remain separate.
set -euo pipefail
script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
repo_dir=$(CDPATH= cd -- "$script_dir/../.." && pwd -P)
if [[ -n $(git -C "$repo_dir" status --porcelain --untracked-files=all) ]]; then
    printf 'Commit the complete release first; only a clean checkout is accepted.\n' >&2
    exit 2
fi
python3 -B "$repo_dir/tools/check_routing_submission.py"
python3 -B "$repo_dir/tools/check_routing_board_migration.py"
python3 -B "$repo_dir/tools/check_routing_ocaml.py"
for argument in "$@"; do
    if [[ "$argument" == --hardware-profile ]]; then
        printf 'This entry point always selects flex-v3. Use historical entry points for older profiles.\n' >&2
        exit 2
    fi
done
exec "$repo_dir/demo/reviewer/run.sh" --hardware-profile flex-v3 "$@"
