#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
set -eu
echo "f54269ea69e70dfecaf7f32fcaff375c2ce44918b7eb6f3ce37f05ef725525f8  /can-utils.deb" | sha256sum -c -
dpkg-deb -x /can-utils.deb /tmp/package
mkdir -p /tmp/guest/bin /tmp/guest/lib/aarch64-linux-gnu
cd /tmp/guest
mkdir -p proc sys dev tmp
cp -L /usr/bin/busybox bin/
for cmd in sh mount mkdir uname stty ip poweroff; do
    ln -s busybox "bin/$cmd"
done
cp -L /lib/aarch64-linux-gnu/libc.so.6 lib/aarch64-linux-gnu/
cp -L /lib/ld-linux-aarch64.so.1 lib/
cp /tmp/package/usr/bin/cansend /tmp/package/usr/bin/candump bin/
install -m755 /guest/init init
gcc -O2 -Werror -Wall -Wextra -static /guest/relay.c -lutil -o relay
sha256sum bin/busybox bin/cansend bin/candump lib/aarch64-linux-gnu/libc.so.6 lib/ld-linux-aarch64.so.1 init relay > /out/guest.sha256
find . -exec touch -h -d @0 '{}' +
find . -mindepth 1 -printf '%P\n' | LC_ALL=C sort | cpio -o -H newc --reproducible > /tmp/initramfs.cpio
gzip -n -c /tmp/initramfs.cpio > /out/initramfs.cpio.gz
gcc --version | head -1 > /out/versions
qemu-system-aarch64 --version | head -1 >> /out/versions
dpkg-query -W libc6 busybox-static >> /out/versions
dpkg-deb -f /can-utils.deb Package Version >> /out/versions
