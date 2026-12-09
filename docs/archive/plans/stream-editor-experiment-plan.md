# Sparse stream editor: small rejection experiment

September 21, 2026. Written before implementation or execution. This follows
the user's request to continue looking for originality. There is no selected
physical target, so the experiment uses a declared synthetic serial frame.
It does not change the chip, implement a new protocol, or claim hardware timing.

## Candidate and source challenge

One of three new candidates was a four-signal inline serial editor: shared
clock/frame-select, input data and output data. Downloaded edit records select
individual bits to pass, invert or replace; a CRC correction preserves the
unmodified remainder of the frame without buffering it. The proposed state
advantage was processing only `input XOR output` rather than maintaining both
messages or recomputing both CRCs.

[Braun and Waldvogel, 2001, section 5](https://netfuture.ch/wp-content/uploads/2001/braun01fast-techreport.pdf)
already derive this incremental correction, including cancellation of an
initial CRC value and preserving errors in the original frame. Therefore the
strong comparator is an ordinary configurable CRC register fed the difference
between incoming and emitted bits. It has the same polynomial configuration,
position counter and edit records. Comparing only with whole-frame buffering,
two independent CRC engines, or a single blocked PIO machine would be weak.

## Fixed contract and implementation boundary

- Equal-length substitutions only. Payloads have 1, 8 or 64 bytes, MSB first,
  followed by an 8- or 16-bit CRC. Frame length is supplied before starting.
- Four downloaded sparse edit records request replace-zero, replace-one,
  invert and pass at positions 0, N/3, N/2 and N-1 (integer division).
- Polynomials: width 8 with low coefficients 0x07 or 0x1D; width 16 with
  0x1021 or 0x8005. These settings do not imply every convention of a named
  CRC standard; this contract has no bit reflection.
- The producer uses two hidden seeds (zero and a deterministic nonzero value)
  and final XOR zero or all ones. Neither editor receives either value.
- Use all-zero, alternating and deterministic pseudorandom payloads.
  Exercise clean frames, an error in the received payload after checksum
  generation, and an error in the received checksum.
- Three accepted-bit schedules: uniform gaps, alternating gaps and gaps
  including long stalls. Both designs update only on accepted bits.
  This is event-domain semantics, not a pad-level or bandwidth demonstration.

There are 1,296 complete frame cases. Candidate update uses the compact
shift/XOR recurrence; the conventional comparator evaluates the corresponding
individual taps. A separately implemented polynomial-long-division oracle
knows the hidden producer parameters and checks full-message CRC relationships.
It is not a third proposed hardware architecture.

Also exhaust every possible delta state and both incoming/outgoing bit values
for the four selected polynomial configurations: 526,336 one-step comparisons.
Together with identical zero initialization, this tests the state-transition
identity for those configurations. It does not cover every possible polynomial
or an analog implementation.

## Decision before measurement

Correctness requires identical emitted bits and delta state on every accepted
event, unchanged state during stalls, all requested edits, and identical
incoming/outgoing CRC error syndromes. The last requirement prevents a tester
from accidentally concealing an already corrupt frame by generating a fresh,
valid checksum for its modified contents.

Reject the claimed state/representation advantage if the conventional design
requires exactly the candidate's CRC-width register, bit counter and writable
configuration, with identical transitions. Do not manufacture a win by adding
an unnecessary second CRC register or payload buffer to the comparator.
No area or speed advantage can be concluded without matched hardware mappings.
If this rejection occurs, keep the experiment as a source-backed counterexample
and do not implement the editor as the submission's originality lead.
