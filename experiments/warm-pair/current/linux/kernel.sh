#!/bin/sh
set -eu
export KBUILD_BUILD_TIMESTAMP='2026-12-24 17:07:45 +0000' KBUILD_BUILD_HOST=arm64 KBUILD_BUILD_USER=study KBUILD_BUILD_VERSION=1
revision=$1
cd /study
sha256sum -c archive.sha256
archive="linux-$revision.tar.gz"
gzip -dc "$archive" | head -c 1024 | grep -aFq "comment=$revision"
tar xf "$archive" -C /tmp
cd "/tmp/linux-$revision"
cp /study/w1-source.sha256 /out/w1-source.sha256
sha256sum -c /out/w1-source.sha256
mkdir -p /tmp/obj
build_kernel() {
  make -s O=/tmp/obj ARCH=arm64 "$@"
}
KCONFIG_ALLCONFIG=/study/kernel.requested build_kernel allnoconfig
cp /tmp/obj/.config /out/
grep '^CONFIG_W1=y' /tmp/obj/.config
grep '^CONFIG_W1_SLAVE_DS2438=y' /tmp/obj/.config
build_kernel -j2 Image modules
cp /tmp/obj/.config /tmp/obj/arch/arm64/boot/Image /out/
build_kernel kernelrelease > /out/release
cat /out/release
sha256sum -c /out/w1-source.sha256
