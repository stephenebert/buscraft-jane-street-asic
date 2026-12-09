#!/bin/sh
set -eu
cd /tmp
src=/tmp/linux-7.3.8
out=/tmp/compiled
export KBUILD_BUILD_TIMESTAMP='2026-12-06 00:00:00 +0000' KBUILD_BUILD_VERSION=1 KBUILD_BUILD_HOST=arm64 KBUILD_BUILD_USER=study
build() { make -C "$src" ARCH=arm64 O="$out" "$@"; }
if [ ! -d "$src" ]; then
    echo '92e118f37ec9971bb20f91144cc5907fac4af7899f60109681ce2462e0e22eec  /work/linux-7.3.8.tar.xz' | sha256sum -c -
    tar xf /work/linux-7.3.8.tar.xz
fi
variant=$1
case "$variant" in
  stock) KCONFIG_ALLCONFIG=/study/kernel.requested build allnoconfig ;;
  patched)
    cd "$src"
    git apply /study/patches/ds1621.patch /study/patches/lm77.patch
    cd /tmp ;;
  *) exit 2 ;;
esac
dest=/work/$variant/kernel
mkdir -p "$dest"
cp "$src"/drivers/hwmon/ds1621.c "$src"/drivers/hwmon/lm77.c "$dest/"
sha256sum "$dest"/*.c > "$dest"/driver-hashes.txt
grep -E 'CONFIG_SENSORS_(LM77|DS1621)=y' "$out"/.config
build -j4 Image modules
cp "$out/arch/arm64/boot/Image" "$out/.config" "$dest/"
build -s kernelrelease > "$dest/release"
if [ "$variant" = stock ]; then
    mkdir -p /tmp/fixture
    cp /study/fixture.c /study/wire.h /study/Kbuild /tmp/fixture/
    build -j2 M=/tmp/fixture modules
    cp /tmp/fixture/fixture.ko "$dest/"
    sed 's|/out/|/work/stock/|g' /study/guest.sh > /tmp/guest.sh
    sh /tmp/guest.sh
else
    cmp /work/stock/kernel/.config "$dest/.config"
    cmp /work/stock/kernel/release "$dest/release"
    cp /work/stock/guest.cpio.gz /work/patched/
fi
