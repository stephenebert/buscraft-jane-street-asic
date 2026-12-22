#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
set -eu
export KBUILD_BUILD_TIMESTAMP='2026-12-22 01:16:03 +0000' KBUILD_BUILD_HOST=arm64 KBUILD_BUILD_USER=study KBUILD_BUILD_VERSION=1
cd /tmp
echo '2dd1202289845680a03fed641f803581315b13ac5777ffdc3490566cea662b27  /archive/linux.tar' | sha256sum -c -
src=/tmp/mainline
mkdir "$src"
tar xf /archive/linux.tar -C "$src"
cd "$src"
obj=/tmp/obj
mkdir -p "$obj" /out/kernel
build() { make -s -C "$src" O="$obj" ARCH=arm64 "$@"; }
# Request every direct I2C hwmon driver and let Kconfig check ARM64 dependencies.
export LC_ALL=C
awk '/^config / {symbol=$2} /depends on .*I2C/ {print "CONFIG_" symbol "=y"}' drivers/hwmon/Kconfig | sort -u > /out/kernel/hwmon.requested
cat /study/kernel.requested /out/kernel/hwmon.requested > /out/kernel/kernel.requested
KCONFIG_ALLCONFIG=/out/kernel/kernel.requested build allnoconfig
grep -Fx -f /out/kernel/hwmon.requested "$obj"/.config | sort > /out/kernel/hwmon.enabled
comm -23 /out/kernel/hwmon.requested /out/kernel/hwmon.enabled > /out/kernel/hwmon.excluded
wc -l /out/kernel/hwmon.*
cat /out/kernel/hwmon.excluded
for symbol in DS1621 LM77 LM63 ADM1025 LM95241 AD7414 ADM1029 EMC2103 LTC2991; do
    grep -Fx "CONFIG_SENSORS_${symbol}=y" "$obj/.config"
done
sha256sum drivers/hwmon/*.c > /out/kernel/stock-source.sha256
echo '39c0195d081d35107b4c1d035a98a99cc8f7e95bfc47ffd346dfb8b300954714  /out/kernel/stock-source.sha256' | sha256sum -c -
if [ -f /study/controls.patch ]; then
    git apply /study/controls.patch
    sha256sum drivers/hwmon/*.c > /out/kernel/control-source.sha256
    echo '3a1dfd50367114d91eaed1b8929a1cc48c83eee59435e213056ca3d9fe8131f5  /out/kernel/control-source.sha256' | sha256sum -c -
fi
cp "$obj"/.config /out/kernel/
echo 'd0cd5b08884657abb7a83e843a22a24f974af09bdac9a7c817ad1c72073c1361  /out/kernel/.config' | sha256sum -c -
build -j6 Image modules
mkdir -p /tmp/fixture
cp /study/fixture.c /study/wire.h /study/Kbuild /tmp/fixture/
build -j2 M=/tmp/fixture modules
cp /tmp/fixture/fixture.ko "$obj"/arch/arm64/boot/Image /out/kernel/
build kernelrelease > /out/kernel/release
cd /out/kernel
sha256sum Image .config fixture.ko > SHA256SUMS
cat SHA256SUMS
