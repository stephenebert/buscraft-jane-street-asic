#!/bin/sh
set -eu
export KBUILD_BUILD_TIMESTAMP='2026-12-12 00:00:00 +0000' KBUILD_BUILD_HOST=arm64 KBUILD_BUILD_USER=study KBUILD_BUILD_VERSION=1
version=$1
cd /study
grep "  linux-$version.tar.xz$" archives.sha256 | sha256sum -c -
tar xf linux-"$version".tar.xz -C /tmp
cd /tmp/linux-"$version"
cp /study/w1-"$version".sha256 /out/w1-source.sha256
sha256sum -c /out/w1-source.sha256
mkdir -p /tmp/obj
build_kernel() {
  if [ "$version" = "5.6" ]; then
     make -s O=/tmp/obj ARCH=arm64 HOSTCFLAGS=-fcommon "$@"
  else
     make -s O=/tmp/obj ARCH=arm64 "$@"
  fi
}
KCONFIG_ALLCONFIG=/study/kernel.requested build_kernel allnoconfig
cp /tmp/obj/.config /out/
grep '^CONFIG_W1=y' /tmp/obj/.config
grep '^CONFIG_W1_SLAVE_THERM=y' /tmp/obj/.config
build_kernel -j6 Image modules
cp /tmp/obj/.config /tmp/obj/arch/arm64/boot/Image /out/
build_kernel kernelrelease > /out/release
sha256sum -c /out/w1-source.sha256
