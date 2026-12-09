#!/usr/bin/env bash
set -euo pipefail
# The gate-cut-only repair is known incomplete in deep mode. Keep it available
# as a failing diagnostic; acceptance uses the complete candidate and flat
# geometry reference. No assertion is changed to make the partial repair pass.
include_partial=false
if [ "${1:-}" = --include-partial-repair ]; then
  include_partial=true
elif [ "$#" -ne 0 ]; then
  echo "Usage: $0 [--include-partial-repair]" >&2
  exit 2
fi
klayout -v
fixture_dir="$(pwd)/build/ihp-well-spacing"
failed=0
for variant in separate joined; do
  for mode in uncut gatecut; do
    for control in deep flat deep_netlist_flat flat_netlist_flat; do
      if [ "$mode" = gatecut ] && [ "$control" = deep ] && [ "$include_partial" = false ]; then
        continue
      fi
      run_mode="$control"
      net_flatten=false
      if [[ "$control" = *_netlist_flat ]]; then
        run_mode="${control%_netlist_flat}"
        net_flatten=true
      fi
      stem="${variant}_${mode}_${control}"
      if timeout --kill-after=10s 60s klayout -b \
        -r experiments/ihp_well_spacing_check.drc \
        -rd "input=${fixture_dir}/${variant}.gds" \
        -rd "variant=${variant}" -rd "mode=${mode}" \
        -rd "run_mode=${run_mode}" \
        -rd "net_flatten=${net_flatten}" \
        -rd "report=${fixture_dir}/${stem}.lyrdb" \
        2>&1 | tee "${fixture_dir}/${stem}.log"; then
        if [ ! -s "${fixture_dir}/${stem}.lyrdb" ]; then
          echo "Missing report for ${stem}" >&2
          failed=1
        fi
      else
        failed=1
      fi
    done
  done
done
exit "$failed"
