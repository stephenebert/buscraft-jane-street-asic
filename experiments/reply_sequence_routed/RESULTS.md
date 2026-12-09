# Routed reply-sequence results

The October 30 run covered all 89 cases on the **6×4 routed netlist**.
The [November 24 recordings](https://github.com/stephenebert/buscraft-submission/blob/buscraft-review-8x4-2026-11-22-standard/docs/current-release.md#verify-the-november-24-protocol-and-gpio-checks)
cover the same cases on the two-engine 8×4. The [private engineering records for the 6×4](https://github.com/stephenebert/buscraft/blob/8a6515f00f9bdfcb139ec0b5814f7c718fcaa59d/experiments/reply_sequence_routed/RESULTS.md)
match the October 30 receipt.

All 84 positive and isolated-peer cases matched the saved, source-matched RTL
results. All five deliberately incorrect firmware images were rejected for the
intended reasons. The 89 primary captures and 24 additional restart captures
give 113 complete public traces that match RTL byte for byte.

This compares new gate observations with retained RTL observations. It does not
claim a fresh RTL run or timing-annotated simulation.

## What was checked

Both engines were tested at a modeled 40 MHz, with input phases of 1, 13 and
24 ns. Cases cover every abort length from 0 through 31 bits, the optional final
falling edge, 33 and 40 clocks, temporary stalls, sequence wrap, hold-last
exhaustion, arbitrary reply bytes, watchdog expiry and explicit START recovery.
The original firmware, fixture, schedules and independent observers were reused.

| Check | Result |
| --- | --- |
| Positive runs and isolated UART peers | 42 + 42 passed |
| UART output and enable comparisons | 42 matched |
| Additional public START captures | 24 matched and restarted at the first frame |
| Incorrect-firmware controls | All 5 rejected as intended |
| Primary positive transactions | 1,080 |
| Primary positive sampled bits | 27,456 |
| Decoded UART frames in each arm of the comparison | 3,228 |
| Complete public traces compared with RTL | 113 exact matches |

The longest observed deselection-to-release interval was 150 ns in this
functional model. Watchdog observations ranged from 819,287 to 819,300 ns.
These are model observations, not measured pad or propagation delays.

## One retained runtime timeout

The first invocation reached its 3,600-second command budget while the final
`advance_extra` control was still running. The other 88 cases had passed, as
had all 42 UART comparisons and 24 restart checks. The original result remains
**failed**, with its partial trace, timeout and logs preserved.

Only that unfinished control was manually replayed in a separate directory,
with the same compiled circuit, firmware, stimulus and observer. It finished in
646.19 seconds under a 1,200-second allowance. Its complete raw files and audit
match the RTL control exactly, including 129 failures each of `reply_bit`,
`sample_setup_hold` and `high_phase_stability`, as expected for the faulty image.
No functional assertion was relaxed. There were 90 simulator attempts for the
89 defined cases, including the interrupted attempt.

## Evidence and scope

[The result receipt](../../results/reply_sequence_routed_20261030.json) binds the
source, netlist, observations, independent audit and local evidence archive.
The retained execution directories are:

* `evidence/full40-final-01`: original matrix and retained timeout.
* `evidence/advance-extra-completion-01`: the one manually completed control.

The source commit is `98374409c511082a9e077c2ec8c9e54bf7eab1be`. The netlist
SHA-256 is `656710879ddec533854adedc08bdba80c3f0ff79e4cbef399f67e1408dad4de2`.
The original physical qualification and frozen engineering baseline are unchanged.

The run used existing local Icarus tools. Compilation retained 68 diagnostics
about unsupported `ifnone` timing declarations. Specify paths were disabled,
and no SDF was annotated. This verifies logic behavior within the tested matrix;
it does not add cell/interconnect delay, electrical, board, package or silicon
measurements. No new synthesis, routing or hosted build was run.

[Reproduction instructions](README.md) allow more command time for slower
machines while keeping the same functional acceptance checks.
