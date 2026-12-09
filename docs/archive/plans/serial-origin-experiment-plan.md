# Serial acquisition origins: small diagnostic comparison

September 23, 2026. Recorded before executing this gate. The user has asked us
to own the engineering investigation rather than depend on an outside reviewer.
The receiver-population direction remains archived. Three fresh proposals are
being challenged; this is the sole proposal selected for an executable test.

## Precise hypothesis

Give each acquired bit its input pin, synchronized frame ordinal and most
recent synchronized rising-clock ordinal. Keep that label through the current
core's shift, copy, reverse and inverted-output operations. A paused diagnostic
can then identify where a live bit came from even if an erroneous program
returns the expected numeric byte. Counting IN instructions instead of clock
edges would conceal duplicated acquisition and is not an acceptable substitute.

This is a possible serial-debugging specialization of established data-flow
tracking. Neither tags, shadow registers, provenance nor applying information
flow tracking to SPI is claimed as new. The unproved residual is a practical
acquisition-identity interface aligned with the downloaded serial program.
Labels describe direct data lineage, not branch/control dependence or analog
sampling correctness.

## Fixed experiment

Run actual executable words through the existing ProgramMachine semantics and
two-stage input synchronizer. Keep the main RTL, compiler and prior models
unchanged. Use mode-0-like digital input phases of 12 core clocks, a settled
initial CS-high/clock-low condition and explicit transaction boundaries.

Test three deliberately faulty programs and corrected controls:

1. Eight receive slots with equal-cycle padding: duplicate the third acquisition
   in a padding slot and replace the fourth acquisition with padding. Use zero
   data so ordinary returned-byte checks can pass.
2. Capture and retain frame one's byte in TX; capture a second identical byte,
   but replace the second RX-to-TX copy with equal-cycle padding. Reply to the
   second frame. Use zero data so stale and current values match.
3. Replace reverse-copy with ordinary copy while receiving palindrome A5.
   The returned byte is unchanged although the source-bit order reverses.

Check the full byte and externally sampled output enables. Inspect the output
origin at each response sampling edge, and capture RX/TX/output-latch/OE
origins at the first response sample. Declare the expected source mapping
explicitly. Also accept each alternate mapping as an intentional behavior
control: a diagnostic must not treat repeated origins or previous-frame replies
as intrinsically erroneous without a contract.

Check same-cycle frame/clock handling, constants, inversion, output-enable
lineage, session reset and 8-bit frame/edge counter exhaustion. Counter exhaustion
must invalidate the diagnostic rather than alias earlier origins. Host register
writes are outside this first gate and must not silently appear as tracked data.

## Competent comparators and stopping rule

The main comparator logs only provenance-relevant semantic events: IN with its
frame/edge/pin identity, copy/reverse, shift, immediate loads, output/direction
updates and release. An independent off-chip interpreter reconstructs exactly
the same live-bit-origin query. WAIT cycles, branches and unchanged pins need
not be logged for this restricted data-only query. Use a lean typed encoding,
not a padded full-cycle or full-register trace.

Three simpler monitors are also relevant: an expected-edge counter catches the
duplicate/omitted sample, a TX-generation check catches stale reuse, and a
declared-copy-order check catches missing reversal. They answer narrower known
questions and must not be presented as incapable merely because they omit an
arbitrary origin map.

Count the trace payload at the identical first-response query and at completion.
For comparison, 24 live labels cover eight RX bits, eight TX bits, four output
latches and four enables. Each candidate label reserves 21 bits: two source-kind
bits, eight frame bits, eight edge bits, two pin bits and one polarity bit.
The 504 label bits exclude common detector counters, capture validity, readout
and control logic; expose these exclusions. No mapped-area claim may follow
from payload counts. Trace bit packing also has implementation cost.

Require value-equal faulty/control results, correct differing origins, and exact
agreement with the independent event reconstruction. If a claimed silent bug
is already an ordinary visible value/enable error, it does not establish the
diagnostic example. Any origin mismatch or false acceptance after overflow
rejects the prototype until explained.

Do not select a hardware originality claim merely because the diagnostics work.
If the compact event trace answers the same questions within the candidate's
label payload budget on these demonstrations, the proposed examples have not
established a storage-driven reason for adding the tag hardware. Retain only
the useful checker and evidence; no RTL integration follows from that outcome.
Long-run live-state storage may still be a separate hypothesis, but this gate
does not manufacture an unbounded trace workload to guarantee a saving.

Artifacts: `experiments/serial_origin_model.py`,
`experiments/serial_origin_gate.py`, `results/serial_origin_gate.json`, and
`docs/engineering-direction-review.md`. A small follow-up check may validate a
counterexample with an asymmetric payload; it must be labeled a control, not
an expansion of the fixed diagnostic claim.
