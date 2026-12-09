#!/bin/sh
set -eu
: "${PYTHONPATH:?set PYTHONPATH to the frozen review checkout}"
base=$(cd .. && pwd -P)
study=$PYTHONPATH/experiments/build7/driver_matrix
docker run --rm --network none --platform linux/arm64 --pull never --cpus 1 --memory 512m \
       -v "$study:/study:ro" -v "$base/stock/kernel:/kernel:ro" -v "$PWD:/work" \
       --entrypoint sh "${MATRIX_IMAGE:?run the main reproduction script first}" -eu -c '
    sed -e "s|/study/guest.c|/work/guest.c|" \
        -e "s|/out/kernel/fixture.ko|/kernel/fixture.ko|" \
        -e "s|/out/|/work/|g" /study/guest.sh > /tmp/guest.sh
    sh /tmp/guest.sh
'
for kernel in stock patched; do
    mkdir -p "$kernel/kernel"
    cp "$base/$kernel/kernel/Image" "$kernel/kernel/"
    cp guest.cpio.gz "$kernel/"
done
