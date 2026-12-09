#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Run at repository root with an existing Linux 6.12 archive and local tool image.
set -eu
: "${1:?pass a new workspace path}" "${2:?pass a directory containing linux-6.12.tar.xz}"
mkdir "$1"
wk=$(cd "$1" && pwd -P)
host=$(cd "$2" && pwd -P)
img=${MATRIX_IMAGE:-sha256:1c39bf6279c1a3286f7fa1552d69fa9c638bcf142a75f23a761fc5e750fcdb02}
for step in kernel.sh guest.sh; do
  docker run --rm --network none --platform linux/arm64 --pull never --cpus 4 --memory 5g \
    -v "$host:/archive:ro" -v "$PWD/experiments/build7/driver_matrix:/study:ro" \
    -v "$wk:/out" --entrypoint sh "$img" "/study/$step"
done
