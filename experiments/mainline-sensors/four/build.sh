#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
set -eu
cd "$(dirname "$0")"
umask 077
archive=${LINUX_TAR:-"$(cd .. && pwd -P)/linux.tar"}
[ -f "$archive" ]
mkdir stock fixed
exec docker run --rm --name "bc-four-a79543c10-$$" --pull never --network none --cpus 8 --memory 5g --platform linux/arm64 \
    -v "$PWD:/study:ro" -v "$PWD/stock:/out" -v "$PWD/fixed:/fixed" \
    -v "$archive:/archive/linux.tar:ro" -w /study \
    sha256:1c39bf6279c1a3286f7fa1552d69fa9c638bcf142a75f23a761fc5e750fcdb02 sh /study/kernel.sh
