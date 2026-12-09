#!/bin/sh
# The pinned OSS CAD Linux package needs its bundled ELF loader/libraries.
# Unlike its bin/vvp wrapper, preserve the caller's base-Python/cocotb settings.
# Upstream packaging contract: oss-cad-suite-build 1caab788c6369cf81e75fcbb44722839e94b8163,
# scripts/package-linux.sh lines 72-76 and 189. This launcher is project-authored.
set -eu
# The suite also contains cocotb shared libraries. Resolve the pinned base
# Python's cocotb libraries first, so its VPI module cannot load another GPI ABI.
exec /opt/oss-cad-suite/lib/ld-linux-aarch64.so.1 \
    --inhibit-cache --inhibit-rpath '' \
    --library-path /usr/local/lib/python3.11/site-packages/cocotb/libs:/usr/local/lib:/opt/oss-cad-suite/lib \
    /opt/oss-cad-suite/libexec/vvp "$@"
