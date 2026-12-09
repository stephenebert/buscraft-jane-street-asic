#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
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
CONFIG_INET=y
CONFIG_PACKET=y
CONFIG_SYSVIPC=y
CONFIG_USB_SUPPORT=y
CONFIG_USB=y
CONFIG_USBIP_CORE=y
CONFIG_USBIP_VHCI_HCD=y
CONFIG_USBIP_VHCI_HC_PORTS=2
CONFIG_USBIP_VHCI_NR_HCS=1
CONFIG_USB_ANNOUNCE_NEW_DEVICES=y
CONFIG_USB_MON=y
CONF
export KCONFIG_ALLCONFIG=/out/requested.config
make allnoconfig
cp .config /out/config
for option in INET USB USB_MON USBIP_CORE USBIP_VHCI_HCD SERIAL_AMBA_PL011_CONSOLE; do
    grep -x "CONFIG_${option}=y" .config
done
sha256sum drivers/usb/usbip/*.c drivers/usb/core/hub.c drivers/usb/core/message.c drivers/usb/core/config.c > /out/sources.sha256
make -j8 Image
cp arch/arm64/boot/Image /out/
make -s kernelrelease > /out/release
