#!/bin/sh
set -eu
export KBUILD_BUILD_TIMESTAMP='2026-12-12 00:00:00 +0000' KBUILD_BUILD_HOST=arm64 KBUILD_BUILD_USER=study KBUILD_BUILD_VERSION=1
cd /tmp
echo '92e118f37ec9971bb20f91144cc5907fac4af7899f60109681ce2462e0e22eec  /archive/linux-7.3.8.tar.xz' | sha256sum -c -
tar xf /archive/linux-7.3.8.tar.xz
cd /tmp/linux-7.3.8
sha256sum drivers/w1/w1.c drivers/w1/w1_io.c drivers/w1/w1_int.c include/linux/w1.h > /out/w1-source.sha256
cat /out/w1-source.sha256
mkdir -p /tmp/obj
build_kernel() { make -s O=/tmp/obj ARCH=arm64 "$@"; }
KCONFIG_ALLCONFIG=/study/kernel.requested build_kernel allnoconfig
grep '^CONFIG_W1=y' /tmp/obj/.config
build_kernel -j7 Image modules
cp /tmp/obj/.config /tmp/obj/arch/arm64/boot/Image /out/
build_kernel kernelrelease > /out/release
sha256sum -c /out/w1-source.sha256
