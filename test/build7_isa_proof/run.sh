#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# A new directory keeps all generated files clear of the frozen sources.
set -eu
if [ "$#" -ne 1 ]; then
    echo "usage: $0 NEW_WORK_DIRECTORY" >&2
    exit 2
fi
here=$(CDPATH= cd "$(dirname "$0")" && pwd)
mkdir "$1"
w=$(CDPATH= cd "$1" && pwd)
run() {
    tool=$1
    out=$2
    shift 2
    "${PYTHON:-python3}" -B "$here/$tool.py" --out "$w/$out" "$@"
}
run prove core &
proof=$!
run campaign mutations --jobs 2
wait "$proof"
run survivors contracts --campaign "$w/mutations/campaign.json" --jobs 2 &
contracts=$!
run supplement supplement --campaign "$w/mutations/campaign.json" --jobs 1
wait "$contracts"
run projection projection --supplement "$w/supplement/supplement.json" --jobs 2
mkdir "$w/evidence"
cp "$w/core/proof.json" "$w/mutations/campaign.json" "$w/contracts/survivors.json" \
   "$w/supplement/supplement.json" "$w/projection/projection.json" "$w/evidence/"
"${PYTHON:-python3}" -B "$here/check.py" --results "$w/evidence"
