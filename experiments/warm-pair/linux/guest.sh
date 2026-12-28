#!/bin/sh
set -eu
export KBUILD_BUILD_TIMESTAMP='2026-12-12 00:00:00 +0000' KBUILD_BUILD_HOST=arm64 KBUILD_BUILD_USER=study KBUILD_BUILD_VERSION=1
cd /tmp/linux-"$1"
sha256sum -c /out/w1-source.sha256
mkdir -p /tmp/link
cp /study/slot_master.c /study/Kbuild /tmp/link/
make -s O=/tmp/obj ARCH=arm64 M=/tmp/link -j2 modules
root=/tmp/initramfs
mkdir -p "$root/bin" "$root/dev" "$root/sys"
cd "$root"
cp /bin/busybox bin/
cp /tmp/link/slot_master.ko /study/init .
chmod +x init
gcc -Wall -Wextra -Werror -std=c17 -O2 -static -s /study/guest.c -o guest
find . -exec touch -d @1700000000 {} +
find . -print | LC_ALL=C sort | cpio -o -H newc --reproducible --owner 0:0 | gzip -n > /out/guest.cpio.gz
sha256sum slot_master.ko guest init bin/busybox > /out/initramfs.sha256
cd /study
sha256sum Kbuild slot_master.c guest.c init guest.sh kernel.requested kernel.sh rebuild.sh archives.sha256 w1-5.6.sha256 w1-7.3.8.sha256 > /out/build-source.sha256
cd /out
sha256sum Image .config guest.cpio.gz release w1-source.sha256 initramfs.sha256 build-source.sha256 > SHA256SUMS
cat SHA256SUMS
qemu-system-aarch64 --version | head -1
