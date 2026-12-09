# Architecture search

September 19, 2026. These are rejected or unproven candidates, not implemented
chip features. The purpose of this record is to preserve the strongest
counterarguments and avoid proposing the same mechanisms again under new names.

## Prepared responses and conditional waveform playback

Preparing multiple possible replies and selecting one from a late input is
established. [Atmel US7769909B2](https://patents.google.com/patent/US7769909B2/en)
addresses early SPI response preparation. [NI US20030105609A1,
paragraphs 0100-0109](https://patents.google.com/patent/US20030105609A1/en)
describes preparing future branches in separate queues, choosing on a trigger,
and discarding the unused alternatives.

[RISC-Q section V-B](https://arxiv.org/html/2505.14902v1#S5.SS2) preloads both
candidate actions into timed FIFOs and selects a path using feedback. This is
particularly close to a proposed pair of prepared protocol responses.

**Decision:** neither late selection nor branch preparation is our invention.
A protocol-specific instance would need a separate measured contribution.

## Pooled event records with dependencies

The proposed distinction was dynamic allocation of event slots across ports,
with dependencies on individual pending actions instead of independent program
counters. One port could progress while another waited for an input.

Independent progress already appears in [FlexPRET](https://www2.eecs.berkeley.edu/Pubs/TechRpts/2015/EECS-2015-181.pdf),
[XMOS](https://www.xmos.com/file/the-xmos-xs3-architecture?version=latest), and
[QUA's per-element timing](https://docs.quantum-machines.co/1.2.3/docs/Guides/timing_in_qua/).
Dynamic event storage is a resource-allocation difference, not a new execution
model by itself.

An illustrative 16-entry buffer with 120-bit records needs 1,920 storage bits,
before readiness checks, selection, routing, and producer state. Four stripped
sequencer contexts at approximately 160 bits each need roughly 640 bits and can
share program memory. These are design estimates, not synthesis measurements.
Changing the encoding changes the comparison.

One issue slot also serializes simultaneous ready actions. Supporting parallel
issue adds circuitry that separate sequencers already provide. Serial protocols
favor short loops around a timer and shifter; expanding their edges into event
records increases storage and refill traffic.

**Decision:** reject this form. No workload has yet demonstrated savings that
pay for its dependency machinery against compact sequencers or a barrel engine.

## Many virtual I2C controllers using one phase timer

The candidate represented participant state in bitplanes and used masked
reductions to obtain the longest low period and shortest high period. It kept
separate transmitting and clocking masks, since an arbitration loser can
continue clocking until the end of the byte. Those clock rules come from
[NXP UM10204 sections 3.1.7-3.1.8](https://www.nxp.com/docs/en/user-guide/UM10204.pdf).

A stronger baseline undermines the proposed advantage. Let A be the virtual
transmitters still competing, d_i their next intended bits, and e the combined
external bit. The virtual contribution is x = AND(d_i for i in A), and the
resolved bus bit is b = x AND e.

- If x is zero, the bus is zero regardless of e. The internal loser set is
  already determined by the virtual messages.
- If x is one, every remaining virtual transmitter intends one. An external
  zero eliminates all of them; an external one preserves all of them.

For fixed messages, the external controller therefore cannot choose a different
winner within the virtual cohort. It can terminate the cohort's predetermined
arbitration path early. Fixed internal losing positions and clock reductions
can be precomputed. Live execution needs an aggregate controller, actual SCL
feedback, a shared timer, and the early-loss branch.

External clock stretching does not defeat this baseline: begin the high timer
when observed SCL rises. An earlier external falling edge begins the next low
phase. With a fixed byte-boundary withdrawal policy, the corresponding clock
membership changes can also be prepared.

This argument covers synchronized, well-formed, bitwise arbitration with fixed
queued messages and timing policies. It does not cover arbitrary independent
input delays, dynamic participant changes, or unsupported mixtures of STOP,
repeated START, and data. Those cases would require a broader model.

**Decision:** reject the masked-extrema engine as the central contribution.
Comparing it only with N replicated full controllers would miss the stronger
aggregate alternative. An online SIMD participant model would be a different
proposal and remains unsubstantiated.

## Causal frontier for active peripheral populations

The exact [frontier algorithm](causal-frontier.md) groups receiver thresholds
and shares their future transitions, including cancellation and output feedback.
Its compact four-state RTL kernel passes independent checks, but at N=64 is
only 2.78% smaller in mapped area than indexed, with a four-region capacity
restriction. At N=8 it is 85.1% larger. See the
[hardware comparison](frontier-hardware.md).

A [two-entry indexed transition cache](transition-cache-comparison.md) matches
or beats its callback count in all 18 measured fixtures. Context interning also
challenges an apparent advantage from wider protocol registers. The remaining
hypothesis concerns fewer per-receiver state-ID writes, not exclusive sharing
of computation. No measured timing, energy or storage advantage establishes it.

**Decision:** set aside the frontier as the main submission contribution. Keep
the algorithm, tests and interacting-peripheral witnesses. The simpler indexed
engine may be useful, but is not automatically novel because it beats this
candidate.

## Programmable frame abort

The candidate would react to CS deassertion even during a blocked WAIT: release
MISO, discard the partial byte and pending reply, and restart the parser while
preserving completed device-state updates. Abort would take priority over a
coincident output instruction.

This is useful SPI behavior, but its basis is established.
[Microchip's SPI slave documentation](https://onlinedocs.microchip.com/oxy/GUID-0EC909F9-8FB7-46B2-BF4B-05290662B5C3-en-US-12.1.1/GUID-DFF94A1C-DE62-4068-B4BA-272C29636501.html)
describes deselection resetting send/receive logic and discarding partial data.
[NXP AN13358, sections 3.2-3.3](https://www.nxp.com/docs/en/application-note/AN13358.pdf)
uses CS to enable/disable FlexIO serial timing and describes variable-frame
detection and shifter cleanup. That example still needs software cleanup.

The strong baseline is a CS monitor, priority context restart, and output-enable
qualification by frame validity and selection, with ordinary receive/reply
firmware. This could use a second monitoring context. Input synchronization,
simultaneous-event priority and output-enable release timing must match between
implementations. Direct combinational gating from raw CS is not assumed safe
for every physical interface.

The smallest proposed falsifier aborts after each command/reply bit with SCLK
high, low or stalled, across eight phases. Reselect after declared four- and
eight-core-period gaps and send a command requiring the opposite reply. Check
output release, discarded partial data, preserved completed writes and correct
restart. This experiment has not been run.

**Decision:** reject the broad operation as a contribution. If the simple
baseline passes, retain abort/reselect and output-enable handling as ordinary
infrastructure; a named instruction alone supplies no architectural distinction.

## Instruction-pair compression

A proposed 17-bit record contains a normal 16-bit instruction and a pair flag.
For the paired case, a phase bit emits the original instruction followed by
that instruction XOR `0x3000`, holding the program address between them. This
folds the two instructions in the official
[PIO SPI mode-0 loop](https://github.com/raspberrypi/pico-examples/blob/master/pio/spi/spi.pio):
`OUT pins, 1 side 0 [1]` and `IN pins, 1 side 1 [1]`.

The baseline already has a two-word wrapped loop, shifters, side-set and shared
program memory. It does not store a separate instruction pair per transmitted
bit. With one valid bit per slot, 64 normal slots use `64 * 17 = 1088` storage
bits; 64 pair-capable slots use `64 * 18 = 1152`, before phase/control logic.
Reducing the latter to 32 slots changes its arbitrary-program capacity.
For N original instructions containing P disjoint eligible pairs, the stored
program alone saves `17N - 18(N-P) = 18P-N` bits, before control costs. Execution
still takes four core cycles per SPI bit for this loop.

Static instruction-sequence compression has direct precedents, including
[Lefurgy et al., MICRO 1997](https://tnm.engin.umich.edu/wp-content/uploads/sites/353/2017/12/1997.12.Improving-Code-Density-Using-Compression-Techniques_29th-Ann_IEEEACM-Symo_Microarchitecture.pdf)
and [Araujo et al., MICRO 1998](https://lsc2.ic.unicamp.br/wp-content/uploads/2015/02/araujo1998micro.pdf).
This paper calculation supplies neither a new compression mechanism nor an
advantage at matched writable capacity. **Decision:** reject this candidate;
no RTL was written for it.

## Source-clocked capture, lookup and launch

The proposed machine captures an input bit on one external clock edge, indexes
a writable 32-by-6 table with that bit and four state bits, then registers the
next state, output and output enable on the opposite edge. It needs 192 table
bits and seven live bits before programming, reset, clock routing and clock
domain crossing support. Programming would be frozen while armed.

This maps directly to a source-clocked Mealy state machine with the same table
and registers. Removing core synchronizer latency is useful, but not a new
architectural mechanism. The
[PSoC 4100/4200 architecture manual, section 16.2.4.1](https://www.infineon.com/assets/row/public/documents/cross-divisions/57/infineon-psoc-4100-4200-family-psoc-4-architecture-trm-additionaltechnicalinformation-en.pdf?fileId=8ac78c8c7d0d8da4017d0f909c7c7d7d)
describes directly clocking programmable blocks from external signals and using
inverted clocks. [FlexIO AN14470](https://www.nxp.com/docs/en/application-note/AN14470.pdf)
describes programmable state/output tables. The Intersil serial-interface
precedent above is also close.

For a high phase H and low phase L, the proposed implementation still requires
approximately:

```text
H >= capture_clock_to_Q + table_delay + launch_setup + clock_skew
L >= launch_clock_to_Q + output_path + board_delay + receiver_setup + uncertainty
```

Input setup/hold, minimum pulse widths and clock-domain transfers remain real
constraints. **Decision:** reject this form before RTL because the strongest
ordinary counterpart is the same circuit.

An additional direct ISA precedent is the
[ADI TMC8100 datasheet, pages 89-96](https://www.analog.com/media/en/technical-documentation/data-sheets/tmc8100-ds.pdf).
Its shift-in/out instructions wait on selected external-input or timer flags,
and work with hardware repetition. Combining a wait and shift is therefore not
an unexplored serial-processor operation.

## Shared values for concurrent serial readers

The proposal preserves an old register value only while a reader still needs
it, sharing versions between readers and reclaiming them as reads complete.
An ordinary transmit shifter already preserves a single serial word. Longer
concurrent snapshots lead to copy-on-write, version lookup, reference tracking
and reclamation; independent readers and writes can require one version per
reader plus the current value.

Device precedents include coherent burst reads through shadow registers in
the [Bosch BMP581 datasheet, section 4.5.1](https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bmp581-ds004.pdf)
and multibyte update locking in the
[ST LSM303DLM datasheet, section 9.1.4](https://www.st.com/resource/en/datasheet/lsm303dlm.pdf).
[EP3274896A1](https://patents.google.com/patent/EP3274896A1/en)
describes hardware support for concurrent copy-on-write snapshots. None of
these alone rules out every serial-specific optimization, but the present
proposal names no residual operation or advantage beyond those mechanisms.
**Decision:** reject this broad candidate before implementation.

## A comparator that converges to the candidate

A proposed way to eliminate eager indexed state-ID writes is to store a range,
an edge anchor and contexts A/B, then choose B when a receiver's threshold has
crossed the moving maturity boundary. This is essentially the frontier's
one-wire, one-region representation. Adding the second wire, cancellation and
rebuilding imports much of the same mechanism.

This independently derived comparator is not a published predecessor. It
shows that per-receiver writes are avoidable by changing representation; it
does not refute the originality of that representation. Nor does comparing
eager ID writes with region visits establish total energy savings. The
[state-write hypothesis](frontier-stronger-baseline.md) remains unresolved.
The measured area and callback-cache negatives still stand. No new hardware
or energy experiment was run in this architecture-only review.

## Consultation: a programmable operation on each wire bit

An independent consultation proposed a one-bit ALU, shift registers and a
programmable bundle executed on each selected serial clock event. Suggested
operations included comparison, parity, CRC stepping, stuffing and line coding.
The proposed distinction was programming the bit function itself, rather than
selecting from a fixed set of helpers.

The broad capability has a close predecessor in
[EP0475631B1](https://patents.google.com/patent/EP0475631B1/en): programmable
serial bit processors with clock/enable interfaces, downloaded logic, stuffing,
framing and cyclic-redundancy processing. Its implementation uses programmable
gate arrays, not the proposed one-bit instruction architecture. This comparison
therefore narrows the claim; it does not rule out every compact instruction
encoding or implementation improvement.

No exact bundle encoding, routing network, operand widths or timing schedule
was supplied. A one-bit ALU alone does not imply that an arbitrary multi-tap
CRC update fits in one incoming-bit interval. A fair estimate must include the
required parallel operations or their microcycles, instruction storage,
selection logic, complete operands and clock crossings. The consultation's
cell counts and speed targets were estimates, not synthesis results.

Covering today's named protocols with fixed helpers also would not prove that
post-fabrication bit-function programmability has no value. Future protocols
are part of the competition's purpose. The actual missing evidence is a
specific programmable operation or representation with a useful measured
advantage over the corresponding configurable datapath. **Decision:** no
better-supported replacement emerged from this suggestion.

## What may qualify next

A useful architecture need not have no predecessors. A defensible contribution
needs an exact residual mechanism or result, an appropriate comparison, and
reproducible evidence of its advantage. A new name, a broad feature combination,
or a comparison only against a deliberately weak baseline is insufficient.

The next candidates must state their rejection criteria before substantial
implementation. A methodology contribution is also eligible, but merely using
formal verification or a solver is not itself a new result.
