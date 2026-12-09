#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Run in an arm64 Linux build container, with the Linux source archive read-only.
set -eu
export ARCH=arm64 KBUILD_BUILD_USER=buscraft KBUILD_BUILD_HOST=guest
export KBUILD_BUILD_TIMESTAMP='2026-01-01 00:00:00 UTC'
echo "ed4d93d76fcab65e489069efb987bd0dc375d8a6b6a721a9d4c7e8039389c52c  /source.tar.gz" | sha256sum -c -
mkdir /linux
tar -xzf /source.tar.gz --strip-components=1 -C /linux
cd /linux
cat /base.config > /out/requested.config
cat >> /out/requested.config <<'CONF'

CONFIG_NETDEVICES=y
CONFIG_CAN=y
CONFIG_CAN_RAW=y
CONFIG_CAN_DEV=y
CONFIG_CAN_SLCAN=y
CONFIG_PACKET=y
CONFIG_SYSVIPC=y
CONF
export KCONFIG_ALLCONFIG=/out/requested.config
make allnoconfig
for option in NETDEVICES CAN CAN_RAW CAN_SLCAN UNIX98_PTYS SERIAL_AMBA_PL011_CONSOLE; do
    grep -x "CONFIG_${option}=y" .config
done
cp .config /out/config
sha256sum drivers/net/can/slcan.c net/can/*.c > /out/sources.sha256
make -j6 Image
cp arch/arm64/boot/Image /out/
make -s kernelrelease > /out/release
