#!/bin/sh
# Usage: sh replay.sh /absolute/path/to/a/new/work-directory
set -eu
cd "$(dirname "$0")"
: "${1:?Provide an absolute path to a new directory}"
: "${LINUX_TAR:?Absolute path to the Linux git archive}"
: "${B7_PHYSICAL:?Absolute path to Buscraft-physical.zip}"
export BUSCRAFT_REPO="${BUSCRAFT_REPO:-$(cd ../../.. && pwd)}"
test "$(git get-tar-commit-id < "$LINUX_TAR")" = "$(cat COMMIT)"
python3 -B prepare.py "$1"
cd "$1"
tar -xOf "$LINUX_TAR" drivers/iio/humidity/dht11.c > linux/dht11.c
sh launch.sh > build.log 2>&1 || { cat build.log; exit 1; }
python3 -B compile.py > compile.log
for model in verilator rtl
do
    for case_name in primary comparison valid checksum other expiry primed cached17 cached31
    do
        python3 -B run.py "$case_name" "$model"
    done
done
python3 -B run.py primary gates
python3 -B verify.py boot/*/
cd control
ln -s ../out out
ln -s ../../chip/build chip/build
ln -s ../../fast/obj_dir fast/obj_dir
for case_name in stock17 comparison17 stock31 comparison31
do
    python3 -B run.py "$case_name" verilator
done
python3 -B verify.py boot/*/
