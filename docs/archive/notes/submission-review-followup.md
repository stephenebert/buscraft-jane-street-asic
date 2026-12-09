# Review follow-up: more firmware, tighter checks

Reviewed 2026-10-11. The engineering baseline remains
`39baefd6d366a2acd9d109141b951e8599530738`, at **20 MHz**. These supplements
add firmware, verification and a board-API correction; they do not change the
production RTL or replace the frozen physical qualification.

| Question | Recorded result | Boundary |
| --- | --- | --- |
| Can the existing engine handle another protocol? | A 34-word JTAG controller passes six cases across both engines, with four complete concurrent UART frames inside each session. Three incorrect controls are detected. | Synthetic single-device TAP; RTL only. |
| Do the original ownership assertions detect broken RTL? | Both copied ownership defects produce reset-reachable base-case counterexamples through the original unconstrained induction checker. | Sampled top/loader model with arbitrary core outputs. |
| Can stale commands restart a stopped core? | Loader gating and core closure proofs pass; three additional defects are detected. | Compositional argument, not a complete-system temporal proof. |
| Could a caller silently select old board wiring? | Startup and loader APIs now require explicit matching profiles before I/O. Sixteen refusal cases and five RTL board-adapter cases pass. | SDK-shaped transport; no physical controller or board execution. |
| Is there static timing headroom? | The 50 ns control reproduces; 30/25 ns pass all three corners, with minimum setup +1.681610 ns at 25 ns. The 20 ns failure is retained. | Same layout and 10 ns external budgets; firmware and board qualification stay at 20 MHz. |

## JTAG uses the existing loader and instructions

The [JTAG firmware](../../../experiments/jtag_flex/README.md) clocks host-supplied
navigation and data chunks, then pauses with TCK low. The test reads a 32-bit
IDCODE, selects a four-bit BYPASS instruction and checks a 16-bit transfer
through its one-bit register. Public pin traces and loader readback agree.
The program leaves **94 of 128 words free**; peer UART occupies 20 words.

The measured data-chunk period is 700 ns at the modeled 20 MHz core clock.
Host pauses lower whole-session throughput. The fixture uses synthetic IDs
and starts in Test-Logic-Reset. It does not demonstrate arbitrary chains,
SVF, flash programming or a processor debugger, and has no target delay or
electrical model. [Results](../../../results/jtag_flex.json),
archive (`results/jtag_flex_evidence.tar.gz`, not included) and
[restoration receipt](../../../results/jtag_flex_verification.json) retain both
matching source-snapshot executions and all three negative controls.

## Formal controls and continued release

The [formal follow-up](../../../experiments/formal_followup/README.md) keeps the
earlier [formal supplement](formal-safety-review.md) intact. The ownership
mutants now face the original induction invocation and assertion set, with
arbitrary host traffic. A timeout or failed induction step alone does not
qualify as detecting a defect: each control retains a failing base-case
trace from reset.

Additional assertions require PAUSE and the appropriate staged argument for
loader writes. A separate core proof establishes that a released, stopped
state stays released and stopped without START, despite stale RESUME or
write inputs. The earlier STOP/expiry proofs establish entry into that state.
A newly started session is intentionally allowed, and an obsolete command
arriving during a later PAUSE is outside this guarantee.

The three baseline proofs and five mechanism-checked controls repeat from
saved sources. [Results](../../../results/formal_followup.json),
archive (`results/formal_followup_evidence.tar.gz`, not included) and
[restoration receipt](../../../results/formal_followup_verification.json) preserve
the proofs, counterexamples and earlier harness corrections.

## Board profiles and clock limits

Callers must specify matching `hardware_profile` and `design_profile` values;
neither API silently defaults to `legacy-v1`. For Buscraft, the board controller
drives no UIO pins: its drive mask is `0x00`. Historical callers now declare
their profile explicitly. [Board-profile results](../../../results/board_profile_selection.json),
archive (`results/board_profile_selection_evidence.tar.gz`, not included) and
[restoration receipt](../../../results/board_profile_selection_verification.json)
bind the correction, pre-I/O refusals and five RTL cases. Follow the
[startup guide](../../../demo/asic-startup/README.md) for the actual call sequence.

The [clock review](clock-envelope-review.md) retains the failed 20 ns candidate
and adds six passing jobs at 30 ns and 25 ns. Only the effective clock period
changes; absolute external timing budgets and coverage stay fixed. The new
results match the predictions frozen before execution. The review also
corrects an overly optimistic reading of the old register-only summary.
There is no new clock rating, placement/routing run, SDF simulation or silicon
measurement.

## Source identity and reproduction

These reviewer additions were prepared from a working tree based on `03f5ce1`;
that commit alone does not identify the experiment inputs. The linked records bind the executed
snapshots: JTAG source-manifest SHA-256 starts `91d9e0b6ac61`, and formal
follow-up starts `e53139b036f7`. Board and clock records retain their own input
inventories. Full hashes and tool identities remain in those records.

The [review index](../../submission-index.md) gives one restoration command for
each packet and links fresh-execution instructions. Restoration checks saved
evidence; it does not rerun RTL or a solver. Saved-source JTAG and formal
replays used already installed tools, while board and clock tests reused
cached dependencies. None is a fresh dependency installation or a physical
board result.
