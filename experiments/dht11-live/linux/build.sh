#!/bin/sh
set -eu
source=/tmp/linux-7.3.8
for mode in stock comparison; do
    board=/tmp/board-$mode
    guest=/tmp/guest-$mode
    mkdir -p "$board" "$guest"/bin "$guest"/dev "$guest"/proc "$guest"/sys
    cp /study/link.h /study/link_gpio.c /study/Kbuild "$board/"
    cp "$source/drivers/iio/humidity/dht11.c" "$board/"
    if [ "$mode" = comparison ]; then
        # The original diff names the second copy compare.c. Both modules
        # must compile as dht11.c in their separate container build trees.
        cd "$board"
        sed '2s|linux/compare.c|linux/dht11.c|' /study/comparison.diff | git apply -p1 -
        echo "11a01bcb94a6e642bea7b18203d96668df2bcfebf25a2e5bc6325fe682a3c2b7  $board/dht11.c" | sha256sum -c -
    fi
    cd "$source"
    make -s O=/tmp/obj ARCH=arm64 M="$board" -j2 modules
    cd "$guest"
    cp /bin/busybox bin/
    cp "$board"/*.ko .
    cp /study/init .
    chmod +x init
    gcc -Wall -O2 -static -s /study/guest.c -o guest
    find . -exec touch -d @1700000000 {} +
    find . -print | LC_ALL=C sort | cpio -o -H newc --owner 0:0 | gzip -n > "/out/$mode.gz"
    sha256sum "$board/dht11.c" *.ko init guest /out/Image "/out/$mode.gz" > "/out/$mode.sha256"
done
cmp /tmp/guest-stock/link_gpio.ko /tmp/guest-comparison/link_gpio.ko
cmp /tmp/guest-stock/guest /tmp/guest-comparison/guest
qemu-system-aarch64 --version | head -1
