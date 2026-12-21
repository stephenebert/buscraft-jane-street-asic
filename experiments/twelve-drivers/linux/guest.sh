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
# Fix archive timestamps and inode numbering for repeated offline builds.
find . -exec touch -h -d '@1797033600' {} +
find . -print | LC_ALL=C sort | cpio -o -H newc --reproducible --owner 0:0 > /tmp/guest.cpio
gzip -n -c /tmp/guest.cpio > /out/guest.cpio.gz
sha256sum /out/guest.aarch64 /out/guest.cpio.gz
