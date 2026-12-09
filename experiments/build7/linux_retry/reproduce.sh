#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Run all 48 guest boots in a new output directory, away from the checkout.
set -eu
if [ "$#" -ne 3 ]; then
    echo "usage: sh $0 linux-7.3.8.tar.xz Buscraft-physical.zip new-directory" >&2
    exit 2
fi
src=$(cd "$(dirname "$0")" && pwd -P)
PYTHONPATH=$(cd "$src/../../.." && pwd -P)
study=$PYTHONPATH/experiments/build7/driver_matrix
export PYTHONPATH
for tool in python3 docker iverilog vvp git tar; do command -v "$tool" >/dev/null; done
python3 -B -c 'import sys; assert sys.version_info >= (3,11) and __debug__'
default=$(python3 -B -c 'from experiments.build7.driver_matrix.guest import IMAGE; print(IMAGE)')
MATRIX_IMAGE=$(docker image inspect --format '{{.Id}}' "${MATRIX_IMAGE:-$default}")
B7_PHYSICAL=$(python3 -B -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve(strict=True))' "$2")
export MATRIX_IMAGE B7_PHYSICAL
mkdir "$3"
cp "$1" "$3/linux-7.3.8.tar.xz"
cd "$3"
dest=$(pwd -P)
python3 -B "$src/prepare.py"
docker run --rm --network none --platform linux/arm64 --pull never --cpus 4 --memory 5g \
       -v "$study:/study:ro" -v "$dest:/work" --entrypoint sh "$MATRIX_IMAGE" -eu -c '
    sh /work/build.sh stock > /work/stock.log 2>&1
    sh /work/build.sh patched > /work/patched.log 2>&1
    sh /work/retry-guest.sh
'
python3 -B -m controls.standalone --run stock patched standalone
python3 -B retry.py --run
for variant in stock patched; do
    python3 -B "$study/run.py" "$variant" evidence --jobs 2 --drivers ds1621 lm77
done
python3 -B check.py
python3 -B retry.py
cd pin-retry
sh prepare.sh
python3 -B run.py
python3 -B verify.py
python3 -B negative.py
