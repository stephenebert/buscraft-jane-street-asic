# Complete reply-sequence test on the routed netlist

This experiment replayed the saved 40 MHz autonomous-reply matrix on the
October 30 **6×4 routed netlist**. For the same 89 cases on the two-engine
8×4, use the [November 24 recordings](https://github.com/stephenebert/buscraft-submission/blob/buscraft-review-8x4-2026-11-22-standard/docs/current-release.md#verify-the-november-24-protocol-and-gpio-checks).

The 6×4 replay used the original RTL, fixtures, firmware, observers and
reference evidence. The fixed inventory is 42 positive runs, 42 isolated peer
UART runs, five deliberately incorrect firmware controls, and 24 public START
restart observations. Both engines run with stimulus phases of 1, 13 and 24 ns.

## Prerequisites and reproduction

For this 6×4 reproduction, use the [private engineering checkout from October 30](https://github.com/stephenebert/buscraft/tree/8a6515f00f9bdfcb139ec0b5814f7c718fcaa59d/experiments/reply_sequence_routed)
and run from the repository root. The retained reference
`experiments/reply_sequence/evidence/main40-full-01` must be present and match its
bound report and source hashes. The three RTL files at that revision must match the
qualified physical inputs. The build binding, physical qualification receipt,
prior gate receipt, physical preparation/completion records, final exported
netlist and functional cell models must all satisfy the runner's hash checks.

Set the three paths below to the retained physical run, PDK and Icarus tools.
Keep the netlist beneath its corresponding physical run. Choose a new output directory
for every invocation: existing outputs and already-started snapshots are
rejected.

```sh
BUSCRAFT_PHYSICAL=/path/to/bringup-candidate-20261030-01/physical-full-01
BUSCRAFT_PDK=/path/to/pdk
BUSCRAFT_TOOLS=/path/to/oss-cad-suite/bin
python3 -B experiments/reply_sequence_routed/run.py \
  --output experiments/reply_sequence_routed/evidence/reproduction-01 \
  --reference experiments/reply_sequence/evidence/main40-full-01 \
  --netlist "$BUSCRAFT_PHYSICAL/runs/candidate/final/nl/tt_um_stephen_ebert_flex.nl.v" \
  --physical "$BUSCRAFT_PHYSICAL" \
  --pdk "$BUSCRAFT_PDK" \
  --iverilog "$BUSCRAFT_TOOLS/iverilog" \
  --vvp "$BUSCRAFT_TOOLS/vvp" \
  --build-binding results/buscraft_identity_build_binding.json \
  --jobs 4 --timeout-seconds 1800 --budget-seconds 7200
```

Add `--prepare-only` to validate and snapshot inputs without compiling or
simulating. Its output supplies the command to execute that snapshot once.
The example allows 1800 seconds per compiler/simulator command and a 7200-second
budget for their launches and waits. Preparation and Python auditing are
outside that command budget. There is no automatic retry.

The initial measured run used the shorter defaults of 900 and 3600 seconds.
Its global budget interrupted the last incorrect-firmware control after the
other 88 cases had passed. That failed run is preserved. `finish_control.py`
supports a separate, manually launched completion of only that exact timeout;
it refuses functional mismatches or a different failed-case inventory and keeps
the same circuit, inputs and acceptance checks. See `RESULTS.md` for the recorded
outcome. The larger reproduction budget above gives slower machines more time;
it does not change any functional assertion.

## Acceptance and retained evidence

A pass requires all 89 simulations, all 24 restart captures and all 42 UART
comparisons. Every primary and restart public trace and clock trace must match
the retained RTL capture byte for byte; observed metadata must also match.
The captured independent observer must reproduce every recorded audit, including
all five incorrect-firmware rejection reasons and counts. Restart observations
must begin with the expected first reply. UART decoding and comparison must
match the retained results. Missing cases, mismatches, command failures, timeouts
or changed captured inputs fail the run.

Inspect the output's `result.json`, `declaration.json`, `inventory.json` and
`input-manifest.json`, together with per-case raw traces, audits, comparisons,
command records and logs. Failures remain in place. The measured execution and
its retained timeout are described in [RESULTS.md](RESULTS.md).

## Limits

The netlist is fixed to SHA-256
`656710879ddec533854adedc08bdba80c3f0ff79e4cbef399f67e1408dad4de2`.
Simulation uses functional cell models without SDF. It compares new gate
observations against retained, source-matched RTL observations; it does not
rerun the RTL matrix. Tools are existing local cached tools whose hashes are
recorded, with no downloads, hosted jobs or network operations. This experiment
does not establish new routed timing, board, package or silicon measurements.
