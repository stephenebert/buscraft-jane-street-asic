#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
set -eu
export KBUILD_BUILD_TIMESTAMP='2026-12-12 00:00:00 +0000' KBUILD_BUILD_HOST=arm64 KBUILD_BUILD_USER=study KBUILD_BUILD_VERSION=1
cd /tmp
echo '92e118f37ec9971bb20f91144cc5907fac4af7899f60109681ce2462e0e22eec  /archive/linux-7.3.8.tar.xz' | sha256sum -c -
tar xf /archive/linux-7.3.8.tar.xz
src=/tmp/linux-7.3.8
cd "$src"
sed -i 's@reg / 8@((int)reg - (reg \& 7)) / 8@' drivers/hwmon/lm77.c drivers/hwmon/lm92.c
echo '59084e776e823545f218cf3241f470836754fa2fc2650e9bc1ba84f8d8846861  drivers/hwmon/lm77.c' | sha256sum -c -
echo '9d1b8d111ad79c71c97d4977ca09d996ff2be68452bd9b5202051e20896bef7e  drivers/hwmon/lm92.c' | sha256sum -c -

sha256sum drivers/hwmon/lm77.c drivers/hwmon/lm92.c
obj=/tmp/obj
mkdir -p "$obj" /out/kernel
build() { make -s -C "$src" O="$obj" ARCH=arm64 "$@"; }
KCONFIG_ALLCONFIG=/study/kernel.requested build allnoconfig
cp "$obj"/.config /out/kernel/
build -j7 Image modules
mkdir -p /tmp/fixture
cp /study/fixture.c /study/wire.h /study/Kbuild /tmp/fixture/
build -j2 M=/tmp/fixture modules
cp /tmp/fixture/fixture.ko "$obj"/arch/arm64/boot/Image /out/kernel/
build kernelrelease > /out/kernel/release
cd /out/kernel
sha256sum Image .config fixture.ko > SHA256SUMS
cat SHA256SUMS
