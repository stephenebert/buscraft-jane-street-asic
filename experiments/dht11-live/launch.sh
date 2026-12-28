#!/bin/sh
# Build the kernel and two initramfs images in one disposable offline container.
set -eu
cd "$(dirname "$0")"
: "${LINUX_TAR:?Set LINUX_TAR to the absolute path of linux-7.3.8.tar.xz}"
test -f "$LINUX_TAR"
image=${DHT_IMAGE:-sha256:1c39bf6279c1a3286f7fa1552d69fa9c638bcf142a75f23a761fc5e750fcdb02}
mkdir out
docker run --rm --pull never --network none --cpus 7 --memory 5g --platform linux/arm64 \
    -v "$PWD/linux:/study:ro" -v "$PWD/out:/out" -v "$LINUX_TAR:/archive/linux-7.3.8.tar.xz:ro" \
    -w /study "$image" sh -c 'sh /study/prep.sh && sh /study/build.sh'
