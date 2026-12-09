#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Run inside the project Linux/EDA image, with an empty writeable /kernel-build.
set -eu
out=${1:?evidence output directory}
source=${2:?pinned Linux source directory}
mkdir -p "$out"
printf '%s  %s\n' 8fd15972462ff6104152d39f0d6b1581061e904fc3d72059f655f20ca0a083f6 "$source/drivers/iio/adc/hx711.c" | sha256sum -c -
cd /kernel-build
cat /work/experiments/linux_integration/kernel.config > "$out/requested.config"
cat >> "$out/requested.config" <<'CONFIG'
CONFIG_IIO=y
CONFIG_REGULATOR=y
CONFIG_REGULATOR_FIXED_VOLTAGE=y
CONFIG_HX711=y
CONFIG_IIO_SYSFS_TRIGGER=y
CONFIG
KCONFIG_ALLCONFIG="$out/requested.config" make -C "$source" ARCH=arm64 O=/kernel-build allnoconfig
for key in HX711 REGULATOR_FIXED_VOLTAGE VIRTIO_CONSOLE IIO_TRIGGERED_BUFFER; do
  grep -x "CONFIG_$key=y" .config
done
make -C "$source" ARCH=arm64 O=/kernel-build -j8 Image modules
cp arch/arm64/boot/Image .config "$out"
cp "$source/drivers/iio/adc/hx711.c" "$out/hx711.upstream.c"
sha256sum "$out/Image" "$out/.config" "$out/hx711.upstream.c"
