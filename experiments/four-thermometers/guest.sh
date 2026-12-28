#!/bin/sh
set -eu
gcc -std=c17 -O2 -Wall -Wextra -Werror -static /study/guest.c -o /out/guest.aarch64
root=/tmp/matrix-initramfs
mkdir -p "$root/bin" "$root/dev" "$root/proc" "$root/sys"
cp /bin/busybox "$root/bin/busybox"
cp /out/guest.aarch64 "$root/guest"
cp /out/kernel/fixture.ko "$root/fixture.ko"
cp /study/init "$root/init"
chmod +x "$root/init"
cd "$root"
find . -print | LC_ALL=C sort | cpio -o -H newc --owner 0:0 | gzip -n > /out/guest.cpio.gz
sha256sum /out/guest.aarch64 /out/guest.cpio.gz
