#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Rebuild only the kernel. Boot both variants with the same stock initramfs.
set -eu
: "${1:?new work directory}" "${2:?directory with linux-6.12.tar.xz}" "${3:?stock work directory}"
mkdir "$1"
wk=$(cd "$1" && pwd -P)
host=$(cd "$2" && pwd -P)
stock=$(cd "$3" && pwd -P)
img=${MATRIX_IMAGE:-sha256:1c39bf6279c1a3286f7fa1552d69fa9c638bcf142a75f23a761fc5e750fcdb02}
docker run --rm -i --network none --platform linux/arm64 --pull never --cpus 4 --memory 5g \
    -v "$host:/archive:ro" -v "$PWD/experiments/build7/driver_matrix:/study:ro" \
    -v "$wk:/out" --entrypoint sh "$img" -eu <<'BUILD'
echo 'b1a2562be56e42afb3f8489d4c2a7ac472ac23098f1ef1c1e40da601f54625eb  /archive/linux-6.12.tar.xz' | sha256sum -c -
mkdir /tmp/linux-matrix /out/kernel
cd /tmp/linux-matrix
tar xf /archive/linux-6.12.tar.xz
src=$PWD/linux-6.12
out=$PWD/out
mkdir "$out"
cd "$src"
git apply /study/patches/ds1621.patch /study/patches/lm77.patch
sha256sum drivers/hwmon/ds1621.c drivers/hwmon/lm77.c > /out/kernel/driver-hashes.txt
build() { make -C "$src" ARCH=arm64 O="$out" "$@"; }
KCONFIG_ALLCONFIG=/study/kernel.requested build allnoconfig
build -j4 Image modules
cp "$out/arch/arm64/boot/Image" "$out/.config" /out/kernel/
build -s kernelrelease > /out/kernel/release
BUILD
cmp "$stock/kernel/.config" "$wk/kernel/.config"
cmp "$stock/kernel/release" "$wk/kernel/release"
cp "$stock/guest.cpio.gz" "$wk/"
