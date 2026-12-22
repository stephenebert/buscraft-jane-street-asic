#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Build in disposable, network-disabled containers. Leave the source tree untouched.
set -eu
: "${1:?pass a new output directory}" "${2:?pass a directory with linux.tar}"
case "${3-stock}" in
    stock|control) ;;
    *) echo 'Use stock or control' >&2; exit 1 ;;
esac
here=$(cd "$(dirname "$0")" && pwd -P)
base=$here/../../twelve-drivers/linux
archive=$(cd "$2" && pwd -P)/linux.tar
test -f "$archive" || { echo "Missing $archive" >&2; exit 1; }
mkdir "$1"
out=$(cd "$1" && pwd -P)
study=$out/study
mkdir "$study"
for file in Kbuild fixture.c wire.h kernel.requested guest.c guest.sh init; do
    cp "$base/$file" "$study/"
done
cp "$here/kernel.sh" "$study/"
patch -d "$study" -p0 < "$here/attributes.patch"
if [ "${3-stock}" = control ]; then
    cp "$here/../drivers/controls.patch" "$study/"
fi
image=${MATRIX_IMAGE:-sha256:1c39bf6279c1a3286f7fa1552d69fa9c638bcf142a75f23a761fc5e750fcdb02}
for step in kernel.sh guest.sh; do
    docker run --rm --pull never --network none --platform linux/arm64 --cpus 6 --memory 5g \
        -v "$study:/study:ro" -v "$out:/out" -v "$archive:/archive/linux.tar:ro" \
        -e PATH=/opt/oss-cad-suite/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
        -w /study --entrypoint sh "$image" "/study/$step"
done
