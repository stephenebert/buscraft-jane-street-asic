#!/bin/bash
set -eu
cd "$(dirname "$0")"
export TMPDIR="$PWD" CLANG_MODULE_CACHE_PATH="$PWD/modcache" CCACHE_DISABLE=1 PYTHONDONTWRITEBYTECODE=1
repo=../../..
sim=../chip/build/models
verilator --binary --timing -j 4 -Wno-fatal -DFUNCTIONAL \
    --top-module pins_tb -I"$repo/experiments/hx711_timing" -I"$repo/src" \
    "$sim"/RM_IHPSG13_1P_core_behavioral_bm_bist.v "$sim"/RM_IHPSG13_1P_512x16_c2_bm_bist.v \
    "$repo"/src/{flex_core.v,flex_loader.v,shared_sram.v,flex_top_6.v} ../chip/bench.sv \
    -MAKEFLAGS 'CXX=clang++ LINK=clang++' -CFLAGS '-O3' -o fast_sim
