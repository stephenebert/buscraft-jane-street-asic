#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")"
image=${WARM_IMAGE:-protocol-linux-integration:20261004}
rev="$(cat revision)"
test -f "linux-$rev.tar.gz"
mkdir -p boot/mainline
exec docker run --rm --pull never --network none --cpus 2 --memory 2400m --platform linux/arm64 \
   -e "LOCALVERSION=-mainline-$(head -c 12 revision)" \
   -v "$PWD:/study:ro" -v "$PWD/boot/mainline:/out" -w /study "$image" sh -c 'sh kernel.sh "$1" && sh guest.sh "$1"' sh "$rev"
