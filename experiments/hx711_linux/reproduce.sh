#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Run with the local arm64 Linux/EDA image and the pinned Linux source archive.
set -eu
if [ "$#" -ne 3 ] && [ "$#" -ne 5 ] && [ "$#" -ne 6 ]; then
    echo "usage: sh reproduce.sh LINUX_SOURCE_TAR_GZ LOCAL_IMAGE NEW_OUTPUT_DIRECTORY [QUALIFIED_LAYOUT MODEL_DIR [nominal-only]]" >&2
    exit 2
fi
if [ ! -f "$1" ] || [ ! -r "$1" ]; then
    echo "Cannot read Linux source archive: $1" >&2
    exit 2
fi
root=$(cd "$(dirname "$0")/../.." && pwd)
archive=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
layout=
if [ "$#" -ge 5 ]; then
    layout=$(cd "$4" && pwd)
    models=$(cd "$5" && pwd)
    if [ "$#" -eq 6 ] && [ "$6" != nominal-only ]; then
        echo "Expected nominal-only as the last argument" >&2
        exit 2
    fi
fi
runtime=$(docker image inspect --format '{{.Id}}' "$2")
mkdir "$3"
out=$(cd "$3" && pwd)
remove_volumes() {
    run_status=$?
    cleanup_status=0
    docker volume rm "$@" >/dev/null || cleanup_status=$?
    if [ "$run_status" -ne 0 ]; then exit "$run_status"; fi
    exit "$cleanup_status"
}
buildvol=$(docker volume create)
trap 'remove_volumes "$buildvol"' EXIT
sourcevol=$(docker volume create)
trap 'remove_volumes "$buildvol" "$sourcevol"' EXIT
docker image inspect "$runtime" --format '{{.Id}} {{.Architecture}} {{.Os}}' > "$out/runtime.txt"
docker run --rm --pull never --network none -v "$archive":/src.tgz:ro -v "$sourcevol":/src "$runtime" \
    sh -ec 'echo "ed4d93d76fcab65e489069efb987bd0dc375d8a6b6a721a9d4c7e8039389c52c  /src.tgz" | sha256sum -c -; tar -xzf /src.tgz --strip-components=1 -C /src' > "$out/source.log"
run() {
    if [ -n "${layout:-}" ]; then
        set -- --mount "type=bind,source=$layout,target=/layout,readonly" \
            --mount "type=bind,source=$models,target=/models,readonly" "$runtime" "$@"
    else
        set -- "$runtime" "$@"
    fi
    docker run --rm --pull never --network none --cpus 6 --memory 6g \
        -e KBUILD_BUILD_TIMESTAMP=2026-11-20T00:00:00Z -e KBUILD_BUILD_USER=buscraft -e KBUILD_BUILD_HOST=qemu \
        -v "$sourcevol":/upstream:ro -v "$buildvol":/kernel-build \
        -v "$root":/work:ro -v "$out":/out "$@"
}
run sh /work/experiments/hx711_linux/build_kernel.sh /out /upstream > "$out/kernel-build.log" 2>&1
if [ -n "${layout:-}" ]; then
    profiles="nominal swapped stale"
    if [ "$#" -eq 6 ]; then profiles=nominal; fi
    pids=""
    for profile in $profiles; do
        run python3 -B /work/experiments/hx711_linux/run.py --kernel /out --output "/out/$profile" \
            --prepared --layout /layout --models /models --profile "$profile" > "$out/$profile.log" 2>&1 &
        pids="$pids $!"
    done
    status=0
    for pid in $pids; do wait "$pid" || status=$?; done
    [ "$status" -eq 0 ] || exit "$status"
    if [ "$profiles" = nominal ]; then set -- --nominal-only; else set --; fi
    run python3 -B /work/experiments/hx711_linux/verify_routed.py /out --output /out/routed-check.json "$@"
    exit 0
fi
for profile in nominal swapped stale; do
    run python3 -B /work/experiments/hx711_linux/run.py --kernel /out --output "/out/$profile" --profile "$profile" > "$out/$profile.log" 2>&1
done
run python3 -B /work/experiments/hx711_linux/run.py --kernel /out --output /out/prepared --prepared > "$out/prepared.log" 2>&1
echo "Four completed cases under $out"
