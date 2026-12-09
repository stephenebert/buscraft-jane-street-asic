# Bounded full89 final-netlist reply replay

Replay the exact saved firmware, UART image, stimuli, fixture and observers from
`experiments/reply_sequence/evidence/main40-full-01`. Bind its source-matched
current RTL result to the qualified final netlist
`656710879ddec533854adedc08bdba80c3f0ff79e4cbef399f67e1408dad4de2`, the build
reference and physical qualification/preparation/completion receipts, and the
previously qualified functional standard-cell model hashes.

Predeclare 42 positive runs, their 42 isolated UART peers, five wrong-firmware
controls, and 24 public START restart captures. Both engines use phases 1, 13,
and 24 ns at 40 MHz. Positive runs cover cycle transport, hold-last exhaustion,
arbitrary frames, and watchdog boundaries 0/8/31/32. Controls must retain the
recorded rejection reasons and counts.

Every primary and restart capture must byte-match the saved full public trace
and clock trace, match observed metadata, and pass the captured independent
observer with the expected outcome. All 42 UART pairs must pass the captured
decoder and match its reference result. There is no trace masking or permitted
raw difference. Missing or unexpected cases fail preparation or completion.

The runner rejects an existing output, snapshots inputs before execution, runs
the captured Python source with isolated imports, retains command logs, hashes,
raw observations and failures, and performs no retry. Defaults are four local
simulators, 900 seconds per command, and a 3600-second overall execution budget;
all are explicit in the declaration. `--prepare-only` validates and captures
inputs without starting compilation or simulation; its printed command can
execute that snapshot once. A started snapshot cannot be resumed or retried.

This is functional final-netlist simulation without SDF, compared against saved
RTL evidence. It does not rerun synthesis, routing, timing, hosted jobs, board
tests or silicon measurements. Production RTL, frozen baseline, existing
fixtures/runners and original evidence remain untouched.
