# Focused search after setting aside the receiver frontier

September 20, 2026.

## Decision

Keep the work focused on a distinctive contribution. The receiver frontier is
set aside as the central submission concept. Routine protocol implementation is
not the next research task.

The strongest candidate from this search was a programmable transaction
breakpoint: hold an I2C transfer at a selected wire boundary, inspect its
controller through SWD, then release the bus. The completed
[follow-up experiment](transaction-breakpoint-experiment.md) implements its
controlled behavior in digital models using ordinary PIO and debugger operations.
It establishes no architectural or practical advantage. Retain it as an optional
feature; it is no longer the active central-contribution candidate.

Two architectural and methodology leads weakened during detailed review.
Encoded payload/checksum storage loses its apparent state advantage against
direct parity computation. The proposed timing-observation reduction becomes
ordinary symbolic state projection when made precise. Retain their useful
lessons, but do not make either the submission's claimed invention.

The [competition brief](https://blog.janestreet.com/protocol-emulator-asic-competition/)
welcomes distinctive functionality and design or verification methods. A useful
specialization can qualify without inventing its underlying mathematics. Neither
a previously reported field bug nor an operation impossible on an FPGA is a
competition requirement. Conversely, an attractive demonstration alone does not
establish that our method contributes something new. No winning probability is
supported by this search.

## Evaluated function: hold a transaction, then inspect its controller

The proposed demonstration uses a real controller issuing I2C transactions
through its autonomous peripheral, preferably with DMA:

1. Recognize a programmed address and byte position.
2. At the selected SCL falling edge, keep SCL low before the controller can
   generate the next rising edge.
3. Use SWD to request CPU halt, confirm it, and read selected RAM or core
   registers. Record the halt-confirmation time separately from the bus trigger.
4. Resume the CPU and release SCL under a bounded completion or failure policy.

The purpose is to preserve the selected bus position during a slower debug
exchange. CPU halt alone need not stop an autonomous peripheral. Even where it
does, the bus can advance during the time needed to request that halt.
The confirmation bounds when the CPU stopped; it does not timestamp that
instant. Register and RAM readout occurs later, and multiword memory reads are
not atomic if other agents can modify memory. Timers, other DMA activity and
target-device state are not all frozen.

SDA, SCL, SWDIO and SWCLK require four target-facing signals. Both recognition
and debug exchange should remain programmable after fabrication. Holding one
output while executing instructions on other pins may need no special circuit.
That is acceptable for a functionality-led entry, but gives no basis to claim
a new processor architecture.

### Closest comparisons

- [NXP UM10204](https://www.nxp.com/docs/en/user-guide/UM10204.pdf) establishes
  clock stretching. Select a supported I2C mode and devices that tolerate the
  chosen hold duration. Do not create a new falling edge by asserting the hold
  while SCL is high.
- [Corelis CAS-1000-I2C/E](https://www.corelis.com/cas-1000-i2c-e-bus-analyzer/)
  already provides clock-stretch injection, protocol triggers and a JTAG port.
  Its published description says JTAG mode is mutually exclusive with I2C
  functionality. Its [advanced-trigger tutorial](https://www.corelis.com/education/tutorials/i2c-tutorial/)
  describes host-dependent trigger latency, typically 1.6 ms and ranging from
  1.5 to 150 ms. These limits describe that documented trigger path, not every
  operation of the product.
- [TRACE32](https://support.lauterbach.com/kb/articles/how-can-i-do-protocol-analysis-with-the-trace32-logic-analyzers)
  supports logic-analyzer decoding of serial and debug protocols. Its debug
  integration must be compared rather than claiming that combining an analyzer
  and debugger is new.
- [TI's KeyStone I2C guide](https://www.ti.com/lit/ug/sprugv3/sprugv3.pdf)
  describes an emulation mode that stops controller operation with SCL low
  upon a debug breakpoint. A comparison must enable an appropriate native
  freeze feature when available. Do not claim all controllers continue running
  after CPU halt.

The proposed distinction is a local, programmable sequence that holds a
specific transaction boundary before completing the debug exchange. This
bounded search did not establish that the exact combination is absent from
other tools. A conventional PIO implementation is an essential comparator;
its ability to implement the function would not itself disqualify a competition
entry, but equal cost and behavior would defeat a new-architecture claim.

### Original experiment gate

Choose one documented controller and write the complete I2C-hold and SWD-halt
sequence, including input synchronization, instruction timing, SWD WAIT/FAULT
handling and timeout release. Compare it with native debug freeze and an
ordinary programmable-I/O implementation. Count every instruction and shared
state bit. Establish whether the selected boundary can actually be held before
another rising edge, and whether the inspection fits within the allowed hold.
Also establish that the chosen CPU can acknowledge debug halt while I2C is
held. A blocked peripheral access can defer precise halt, creating a deadlock
between bus hold and halt confirmation. The bounded release path must work in
that case; silently switching to an imprecise halt is not an equivalent result.

The decisive demonstration would show bus position at trigger, at confirmed
CPU halt, and at resumption. It must reveal useful diagnostic information and
preserve the intended transaction after release. If ordinary existing tools
already provide that complete operation conveniently, narrow or retire the
claim. Do not expand the chip merely to make the feature appear architectural.

The follow-up selected an STM32F103C8-compatible debug-register model and
completed the ordinary-PIO comparison. It did not execute MCU firmware or run
a physical demonstration. See the [result and decision](transaction-breakpoint-experiment.md).

## Timing witnesses: useful application, rejected reduction claim

A failing formal execution may select hidden synchronizer outcomes that an
external tester cannot control. It may also come from an overly permissive
model that independently delays each input transition without respecting their
shared sampling clock. These are different problems.

The prospective tool would consume a concrete instruction binary, a bounded
protocol model and a declared input-sampling model. Its output must distinguish:

1. An abstract failure with no matching external waveform in that model.
2. A feasible waveform that fails for some allowed internal sampling outcomes.
3. A pin program that fails for every allowed outcome in the declared range.

The third result is substantially harder than the second. An adaptive tester
may branch on visible pins, but must never use a hidden target state to choose
its next action. A feasible waveform is not a guarantee of repeatable failure.
All guarantees are relative to the explicit digital and timing assumptions;
bounded synchronizer models do not prove analog metastability always resolves
within that bound.

There is substantial primary prior work:

| Source | What is already established | Question left for us |
| --- | --- | --- |
| [Schmaltz, FMCAD 2007](https://www.cs.utexas.edu/~hunt/FMCAD/2007/presentations/fmcad07-julien.pdf) | Formal clock-domain models relate sampling, metastability and clock timing to hardware verification. | Is there a useful specialization to the observations made by a small serial binary? |
| [Tarawneh, Mokhov and Yakovlev, DATE 2016](https://past.date-conference.com/proceedings-archive/2016/pdf/0405.pdf) | Formal metastable-flop models reduce false positives and generate waveforms explaining failures. | Does our proposed representation improve on an accurate model with the same assumptions? |
| [Bertrand et al., 2012](https://lmcs.episciences.org/1037) | Test generation for nondeterministic timed input/output automata, including abstraction and verdict guarantees. | Can compilation to actual pin instructions preserve the required timing and observations economically? |
| [Henry, Jeron and Markey, 2022](https://discovery.ucl.ac.uk/id/eprint/10163615/) | Timed test strategies explicitly address partial control and cooperation from the tested system. | Is there anything beyond applying this established framework to serial testing? |
| [Vidi, ASPLOS 2023](https://homes.cs.washington.edu/~baris/public/vidi.pdf) | Transaction-aware hardware record/replay, ordering preservation and divergence detection. | Does a serial-edge timing certificate solve a distinct problem with demonstrated value? |

These sources rule out claiming that formal CDC testing, controllability-aware
test generation, or verified replay is itself our invention. They do not prove
that every possible serial specialization has already been published.

The candidate's unresolved technical part is a compact representation at the
program's input observations. Discarding history is sound only if the retained
state includes everything relevant to future behavior: synchronizer state, raw
pin levels, protocol state and surviving timing constraints. Identical observed
bits alone do not justify merging histories. Short pulses can disappear, and
one shared clock phase can correlate later observations on different wires.
Ordinary symbolic execution with timed zones is a strong baseline, not just a
cycle-by-cycle enumerator with arbitrary independent delays.

The exact safe rule replaces an unobserved block with its boundary-state
relation and existentially eliminates intermediate variables. For difference
constraints, closure before elimination preserves induced constraints between
surviving variables. Equal discrete states can retain a union of feasible
timing zones; replacing that union with a convex hull can add impossible
behavior. A polling WAIT, edge detector or asynchronous abort monitor is an
observation, so it prevents blindly skipping the corresponding interval.

This is conventional symbolic projection and timed-zone handling. No distinct
reduction algorithm emerged. Fewer failures than an inaccurate delay injector
would demonstrate improved modeling, not an advantage over an equally accurate
verifier. Keep feasible versus universally reproducible counterexamples as a
useful verification distinction, not an invention claim.

Any emitted pin test must account for the tester's clock grid, instruction
latency, input sampling and output latency. A test outside those limits must be
rejected. Ordinary deterministic instructions may suffice; no new ASIC block
is justified yet.

## Encoded payload storage: stop before RTL

A second candidate retains a short payload in a changing invertible binary
encoding. For suitable CRC-8 polynomials, the first byte together with the CRC
of both bytes identifies a 16-bit payload. That permits checksum comparison
while preserving enough information to recover the data, without necessarily
keeping an additional eight-bit checksum register.

The possible specialization is a compact writable schedule of in-place XOR and
rotation operations that meets every wire deadline. In-place binary linear
transforms already have established synthesis methods:
[Patel, Markov and Hayes](https://arxiv.org/abs/quant-ph/0302002).
Programmable serial processing with CRC and framing also predates this proposal:
[EP0475631B1](https://patents.google.com/patent/EP0475631B1/en).

The serious comparator retains the raw payload and computes checksum parities
from it. That can also use only 16 payload bits, with extra logic or computation
time. A 24-bit payload-plus-CRC implementation is therefore insufficient as the
sole baseline. Eight saved flip-flops can easily be outweighed by selectors,
instruction storage or execution cycles. The analytical schedule examined here
also needs to undo the CRC encoding before raw payload reuse. Direct parity
checking avoids that restoration; an extra one-bit accumulator can move parity
work before the next sample. No state, schedule or program-capacity advantage
was established. Do not implement this candidate in RTL on the present evidence.

## Other branches screened

Serial mutation followed by a verified return to ordinary replay could be a
useful function. A paired codec state and bounded buffer can determine when the
modified stream rejoins the original stream. However,
[shield synthesis](https://arxiv.org/abs/1501.02573) already establishes minimally
disruptive correction, and an ordinary decoder, mutator, encoder and FIFO may
provide the proposed circuit. No compact residual mechanism was identified.

Replacing dropped trace intervals with composed monitor transitions is also
insufficient as a central claim. For a known actual entry state, a monitor
checkpoint and sticky first-error record preserve the verdict more simply.

## Next research gate

The transaction-breakpoint gate is complete at the model level and the candidate
is set aside as the main contribution. Find a new operation with a specific
benefit that survives comparison against ordinary implementation. State the
closest predecessor and cheapest rejection experiment before expanding the
chip. None of the leads in this search has established the central originality
claim; the later breakpoint models do not change that conclusion.
