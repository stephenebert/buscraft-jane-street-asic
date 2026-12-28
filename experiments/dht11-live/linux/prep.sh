#!/bin/sh
set -eu
export KBUILD_BUILD_TIMESTAMP='2026-12-12 00:00:00 +0000' KBUILD_BUILD_HOST=arm64 KBUILD_BUILD_USER=study KBUILD_BUILD_VERSION=1
cd /tmp
echo '92e118f37ec9971bb20f91144cc5907fac4af7899f60109681ce2462e0e22eec  /archive/linux-7.3.8.tar.xz' | sha256sum -c -
tar xf /archive/linux-7.3.8.tar.xz
cd /tmp/linux-7.3.8
echo 'a956748644901c616bae5697b118104a2f0297eaff00f1868fbc95bfff80fdae  drivers/iio/humidity/dht11.c' | sha256sum -c -
sha256sum drivers/iio/humidity/dht11.c
mkdir -p /tmp/obj
build() { make -s O=/tmp/obj ARCH=arm64 "$@"; }
KCONFIG_ALLCONFIG=/study/kernel.requested build allnoconfig
build -j7 Image modules
sha256sum /tmp/obj/.config /tmp/obj/arch/arm64/boot/Image
cp /tmp/obj/.config /tmp/obj/arch/arm64/boot/Image /out/
echo 'Base ready'
