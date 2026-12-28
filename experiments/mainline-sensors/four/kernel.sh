#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Runs exclusively inside the disposable build container.
set -eu
export KBUILD_BUILD_TIMESTAMP='2026-12-24 17:07:45 +0000' KBUILD_BUILD_HOST=arm64 KBUILD_BUILD_USER=study KBUILD_BUILD_VERSION=1
cd /archive
sha256sum -c /study/tar.sha
src=/tmp/linux
obj=/tmp/obj
mkdir -p "$obj" "$src" /tmp/fixture /out/kernel /fixed/kernel
tar xf /archive/linux.tar -C "$src"
cd "$src"
cmp drivers/hwmon/lm77.c /study/source/stock/drivers/hwmon/lm77.c
cmp drivers/hwmon/lm92.c /study/source/stock/drivers/hwmon/lm92.c
build() { make -s -C "$src" O="$obj" ARCH=arm64 "$@"; }
KCONFIG_ALLCONFIG=/study/kernel.requested build allnoconfig
grep '^CONFIG_SENSORS_LM77=y$' "$obj"/.config
grep '^CONFIG_SENSORS_LM92=y$' "$obj"/.config
date -u
gcc --version | head -1
qemu-system-aarch64 --version | head -1
echo 'Building stock'
sha256sum drivers/hwmon/lm77.c drivers/hwmon/lm92.c
build -j8 Image modules
cp /study/fixture.c /study/wire.h /study/Kbuild /tmp/fixture/
build -j2 M=/tmp/fixture modules
cp /tmp/fixture/fixture.ko "$obj"/arch/arm64/boot/Image "$obj"/.config /out/kernel/
build kernelrelease > /out/kernel/release
sh /study/guest.sh
date -u
echo 'Building fixed'
sed -i 's@(reg / 8)@(reg >> 3)@' drivers/hwmon/lm77.c
sed -i 's@reg / 8@(reg >> 3)@' drivers/hwmon/lm92.c
cmp drivers/hwmon/lm77.c /study/source/fixed/drivers/hwmon/lm77.c
cmp drivers/hwmon/lm92.c /study/source/fixed/drivers/hwmon/lm92.c
sha256sum drivers/hwmon/lm77.c drivers/hwmon/lm92.c
build -j8 Image modules
build -j2 M=/tmp/fixture modules
cp /tmp/fixture/fixture.ko "$obj"/arch/arm64/boot/Image "$obj"/.config /fixed/kernel/
build kernelrelease > /fixed/kernel/release
cp /out/guest.aarch64 /out/guest.cpio.gz /fixed/
for file in kernel/fixture.ko kernel/.config kernel/release; do cmp "/out/$file" "/fixed/$file"; done
for save in /out /fixed; do
    cd "$save"
    cat kernel/release
    sha256sum kernel/Image kernel/.config kernel/fixture.ko kernel/release guest.cpio.gz guest.aarch64 > SHA256SUMS
    cat SHA256SUMS
done
date -u
