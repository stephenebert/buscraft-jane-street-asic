#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")"
image=${WARM_IMAGE:-protocol-linux-integration:20261004}
mkdir -p boot
exec docker run --rm --pull never --network none --platform linux/arm64 \
   -v "$PWD:/study:ro" -v "$PWD/../linux/boot:/original:ro" -v "$PWD/boot:/out" \
   -w /study "$image" sh guest.sh
