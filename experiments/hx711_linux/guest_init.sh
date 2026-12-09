#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
export PATH=/bin
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
exec > /dev/hvc0 2>&1
echo HX711_BEGIN
uname -a
insmod /gpio_bridge.ko || { echo HX711_FIXTURE_FAILED; poweroff -f; }
dev=/sys/bus/iio/devices/iio:device0
echo "IIO_NAME=$(cat "$dev/name")"
echo "IIO_DRIVER=$(/bin/busybox readlink -f "/sys/bus/platform/devices/hx711-gpio/driver")"
# Linux's voltage scale is in mV/LSB with nine decimal places. Work in
# integer 10^-9 mV for the display, subtracting offset-binary midscale.
display_mv() {
    frac=${2#0.}
    nano_scale=$((1$frac - 1000000000))
    scaled=$((($1 - 8388608) * nano_scale))
    sign=
    if [ "$scaled" -lt 0 ]; then sign=-; scaled=$((-scaled)); fi
    printf '%s%d.%09d' "$sign" "$((scaled / 1000000000))" "$((scaled % 1000000000))"
}
cached_scale=$(cat "$dev/in_voltage_scale")
echo "HX711_SCALE_CACHE $cached_scale"
for channel in a a b b a; do
    case "$channel" in a) attr=in_voltage0_raw;; b) attr=in_voltage1_raw;; esac
    echo "$channel" > /sys/module/gpio_bridge/parameters/mark || break
    value=$(cat "$dev/$attr")
    rc=$?
    echo "HX711_READ $channel $rc $value"
    if [ "$rc" = 0 ]; then
        scale=$(cat "$dev/in_voltage_scale") || break
        echo "HX711_DISPLAY $channel $scale $(display_mv "$value" "$cached_scale") $(display_mv "$value" "$scale")"
    fi
done
echo "TRANSPORT_ERRORS=$(cat /sys/module/gpio_bridge/parameters/transport_errors)"
echo HX711_END
poweroff -f
