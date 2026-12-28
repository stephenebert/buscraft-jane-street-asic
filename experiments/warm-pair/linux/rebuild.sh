#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")"
case "${1:-}" in
  old) version=5.6 ;;
  new) version=7.3.8 ;;
  *) echo 'Use sh rebuild.sh old or sh rebuild.sh new' >&2; exit 2 ;;
esac
image=${WARM_IMAGE:-protocol-linux-integration:20261004}
test -f "linux-$version.tar.xz"
mkdir -p "boot/$1"
exec docker run --rm --pull never --network none --cpus 6 --memory 3100m --platform linux/arm64 \
   -v "$PWD:/study:ro" -v "$PWD/boot/$1:/out" -w /study "$image" sh -c 'sh kernel.sh "$1" && sh guest.sh "$1"' sh "$version"
