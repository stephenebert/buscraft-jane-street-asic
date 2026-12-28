#!/bin/sh
set -eu
cd "$(dirname "$0")"
image=sha256:1c39bf6279c1a3286f7fa1552d69fa9c638bcf142a75f23a761fc5e750fcdb02
archive="$(cd ../protocol-emulator-submission/build/build7-private-20261207/linux && pwd -P)/linux-7.3.8.tar.xz"
case "$1" in
 build) shift; out="$1"; shift; [ "$out" = stock ] || [ "$out" = fixed ]
 exec docker run --rm --pull never --network none --cpus 7 --memory 5g --platform linux/arm64  -v "$PWD:/study:ro" -v "$PWD/$out:/out" -v "$archive:/archive/linux-7.3.8.tar.xz:ro"  -w /study "$image" sh "$@";;
 *) exit 1;;
esac
