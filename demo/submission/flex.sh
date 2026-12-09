#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Current two-engine submission. The original nine-chapter runner is retained.
set -euo pipefail
script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
repo_dir=$(CDPATH= cd -- "$script_dir/../.." && pwd -P)
if [[ -n $(git -C "$repo_dir" status --porcelain --untracked-files=all) ]]; then
    printf 'Commit the complete release first; only a clean checkout is accepted.\n' >&2
    exit 2
fi
python3 -B "$repo_dir/tools/check_flex_submission.py"
python3 -B "$repo_dir/tools/check_flex_migration_evidence.py"
for argument in "$@"; do
    if [[ "$argument" == --hardware-profile ]]; then
        printf 'This entry point always selects flex-v2. Use the historical runner for legacy-v1.\n' >&2
        exit 2
    fi
done
exec "$repo_dir/demo/reviewer/run.sh" --hardware-profile flex-v2 "$@"
