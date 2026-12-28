#!/bin/sh
set -eu
gcc -Wall -Wextra -Werror -std=c17 -O2 -static -s /study/guest.c -o /tmp/guest
for v in old new
do
    (cd "/original/$v" && sha256sum -c SHA256SUMS)
    root="/tmp/$v"
    out="/out/$v"
    mkdir -p "$root" "$out"
    cd "$root"
    gzip -dc "/original/$v/guest.cpio.gz" | cpio -id
    sha256sum -c "/original/$v/initramfs.sha256"
    cp /tmp/guest .
    find . -exec touch -d @1700000000 {} +
    find . -print | LC_ALL=C sort | cpio -o -H newc --reproducible --owner 0:0 | gzip -n > "$out/guest.cpio.gz"
    sha256sum slot_master.ko guest init bin/busybox > "$out/initramfs.sha256"
    cp "/original/$v/Image" "/original/$v/release" "$out/"
    cd "$out"
    sha256sum Image guest.cpio.gz release initramfs.sha256 > SHA256SUMS
    cat SHA256SUMS
done
