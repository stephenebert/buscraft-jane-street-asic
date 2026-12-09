#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
set -eu
echo 'b1a2562be56e42afb3f8489d4c2a7ac472ac23098f1ef1c1e40da601f54625eb  /archive/linux-6.12.tar.xz' | sha256sum -c -
mkdir /tmp/linux-matrix
cd /tmp/linux-matrix
tar xf /archive/linux-6.12.tar.xz
src=$PWD/linux-6.12
out=$PWD/out
mkdir "$out" /out/kernel
build() { make -C "$src" ARCH=arm64 O="$out" "$@"; }
KCONFIG_ALLCONFIG=/study/kernel.requested build allnoconfig
grep 'CONFIG_SENSORS_.*=y' "$out/.config"
build -j4 Image modules
cp "$out/arch/arm64/boot/Image" "$out/.config" /out/kernel/
build -s kernelrelease > /out/kernel/release
mkdir fixture
until [ -f /study/fixture.c ] && [ -f /study/wire.h ]; do sleep 1; done
cp /study/fixture.c /study/wire.h /study/Kbuild fixture/
build -j2 M="$PWD/fixture" modules
cp fixture/fixture.ko /out/kernel/
sha256sum /out/kernel/Image /out/kernel/.config /out/kernel/fixture.ko > /out/kernel/SHA256SUMS
