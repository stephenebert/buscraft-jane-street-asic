#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
task_root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd -P)
exec python3 -I -B "$task_root/experiments/stalled_host_linux/reproduce.py" "$@"
