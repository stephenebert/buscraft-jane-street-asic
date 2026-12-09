#!/bin/sh
set -eu
cd /work
sed -e 's|/study/guest.c|/work/retry/guest.c|' \
    -e 's|/out/kernel/fixture.ko|/work/stock/kernel/fixture.ko|' \
    -e 's|/out/|/work/retry/|g' \
    -e 's|/tmp/matrix-initramfs|/tmp/retry-initramfs|' /study/guest.sh > /tmp/retry-guest.sh
sh /tmp/retry-guest.sh
for variant in stock patched; do
    mkdir -p retry/"$variant"/kernel
    cp "$variant/kernel/Image" retry/"$variant"/kernel/
    cp retry/guest.cpio.gz retry/"$variant"/
done
