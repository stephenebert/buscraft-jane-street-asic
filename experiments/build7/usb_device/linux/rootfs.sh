#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
set -eu
echo "eee605c387a964e7c95109d27e9beb7db34ccbc96a60bfe3e30f28ef7bd9de58  /usbutils.deb" | sha256sum -c -
dpkg-deb -x /usbutils.deb /tmp/package
mkdir -p /tmp/guest/bin /tmp/guest/lib/aarch64-linux-gnu
cd /tmp/guest
mkdir -p proc sys dev tmp
cp -L /usr/bin/busybox bin/
for cmd in sh mount uname stty poweroff cat xxd; do
    ln -s busybox "bin/$cmd"
done
for lib in libc.so.6 libpthread.so.0 libusb-1.0.so.0 libudev.so.1; do
    cp -L /lib/aarch64-linux-gnu/"$lib" lib/aarch64-linux-gnu/
done
cp -L /lib/ld-linux-aarch64.so.1 lib/
cp /tmp/package/usr/bin/lsusb bin/
install -m755 /guest/init init
install -m755 /guest/inspect inspect
gcc -O2 -Werror -Wall -Wextra -static /guest/relay.c -o relay
sha256sum bin/busybox bin/lsusb lib/aarch64-linux-gnu/* lib/ld-linux-aarch64.so.1 init inspect relay > /out/guest.sha256
find . -exec touch -h -d @0 '{}' +
find . -mindepth 1 -printf '%P\n' | LC_ALL=C sort | cpio -o -H newc --reproducible > /tmp/initramfs.cpio
gzip -n -c /tmp/initramfs.cpio > /out/initramfs.cpio.gz
gcc --version | head -1 > /out/versions
qemu-system-aarch64 --version | head -1 >> /out/versions
dpkg-query -W libc6 busybox-static libusb-1.0-0 libudev1 >> /out/versions
dpkg-deb -f /usbutils.deb Package Version >> /out/versions
