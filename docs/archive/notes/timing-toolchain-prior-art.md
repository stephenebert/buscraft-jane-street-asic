# Prior work for the program timing toolchain

September 21, 2026. This is a bounded comparison of primary sources, not an
exhaustive novelty search. Repository references are pinned to the inspected
revisions. The SPI peer-change and UART revision benchmarks below are now
implemented. A separate [UART comparison](../../../results/timing_comparison.json) measures
performance against a direct RTL baseline on one predeclared held-out revision.

## Judgment

Timing contracts, instruction timing models, timing envelopes, counterexamples,
and executable tests derived from models all have substantial precedent. Our
credible contribution is a small, usable implementation that connects
these techniques to the exact downloadable words of a reprogrammable protocol
ASIC. The path is:

```text
exact program words + explicit peer contract + bounded environment
  -> operating envelope and limiting timing event
  -> self-contained input waveform and program replay
  -> independent measurements at the actual RTL pins
```

That integration can be valuable without constituting a new verification
theory. Its value needs a measured engineering task, not only more protocol
tests. The existing [SPI experiment](spi-timing-contract.md) establishes one
end-to-end example. The [reusable toolchain](program-timing-toolchain.md)
now demonstrates the workflow on SPI and UART. This establishes reuse, but
does not establish support for arbitrary protocols or winning prospects.

## Closest relevant work

### Efeu, EuroSys 2025

Schwyn, Liu and Roscoe generate verified I2C driver stacks in software, FPGA
logic, or combinations of the two. Their workflow produces Promela for model
checking and generates C and Verilog implementations. Crucially, section 2.3
explicitly leaves precise bus timing outside its model: a handwritten adapter
turns discrete operations into bus half cycles. Section 6.1 identifies Chinook
as a possible way to synthesize that adapter. [Author paper, sections 2.3, 3
and 6.1](https://danielschwyn.ch/assets/publications/efeu_eurosys_2025.pdf).

Our proposed word-level setup/hold analysis concerns that lower timing layer.
This is a useful scope distinction. It does not make verified protocol
implementations or generated verification flows new, and it does not diminish
Efeu's broader interoperability guarantees.

### Walkup and Borriello, 1994; Chinook, 1995

The 1994 report starts from device timing and state diagrams, represents
minimum and maximum event separations, and schedules software operations on a
processor timing quantum while deciding which events need hardware. It proposes
an approach to combined scheduling and partitioning; its conclusion describes
future integration into Chinook. [Automatic Synthesis of Device Drivers for
Hardware/Software Co-design, especially sections 3 and 6](https://dada.cs.washington.edu/research/tr/1994/06/UW-CSE-94-06-04.pdf).

The 1995 Chinook report describes a system combining explicit timing constraints,
processor timing information, scheduling, interface synthesis and implementation
simulation. Its low-level interface synthesis uses device timing diagrams to
choose controller event schedules and interface logic. [The Chinook
Hardware/Software Co-Synthesis System, sections 3, 5 and 6.1](https://dada.cs.washington.edu/research/tr/1995/03/UW-CSE-95-03-04.pdf).

Therefore, translating peripheral timing requirements into timed software or
hardware is established work. Our narrower opportunity is checking already
assembled programs for a fixed chip and packaging directly replayable evidence
with their declared operating limits. We are not claiming to solve Chinook's
more general synthesis problem.

### RP2040 pioemu

The project explicitly supports PIO program unit testing, clock-cycle counting
and GPIO-output visualization. Its instruction emulator exposes successive
machine states. These are direct precedents for our executable ISA model and
cycle-level firmware tests. [pioemu README, revision
abd90e0](https://github.com/NathanY3G/rp2040-pio-emulator/blob/abd90e0bf91ff09b3824fd13e8715ff886fda19d/README.md),
[Tour of pioemu at the same revision](https://github.com/NathanY3G/rp2040-pio-emulator/blob/abd90e0bf91ff09b3824fd13e8715ff886fda19d/docs/Tour%20of%20pioemu.md).

The inspected documentation does not describe our complete contract-to-envelope
and independent RTL replay workflow. That is a documentation observation, not
proof that the project cannot support one. Emulation, counting cycles and
drawing waveforms cannot be our novelty claims.

### BitLoom, a directly relevant competition project

BitLoom provides programmable protocol firmware, deadline-based scheduling,
edge timestamps and on-chip debugging. Its documented tests use independent
Python protocol peers through the real host interface, constrained random
traffic, and negative cases. It also includes bounded formal checks of FIFO
invariants. [BitLoom README, revision
30389e5](https://github.com/sheehanmunim/bitloom/blob/30389e529ee6177781e8bd4e583f9d15afb962ac/README.md).

Consequently, independent pin tests, multiple downloaded protocols, deterministic
timing and a formal-check directory are already present in a nearby project.
The inspected README does not document exact-program timing envelopes with
portable counterexamples. Our proposed distinction is that delivered workflow,
not a claim that BitLoom lacks rigorous verification. This comparison does not
establish a performance or area advantage over its different architecture.

### UPPAAL and Yggdrasil

UPPAAL supports symbolic reachability and safety queries, clock bounds and
diagnostic traces. [Symbolic query syntax](https://docs.uppaal.org/language-reference/query-syntax/symbolic_queries/),
[symbolic query semantics](https://docs.uppaal.org/language-reference/query-semantics/symb_queries/).

Yggdrasil goes further: it translates model traces into executable tests using
user-provided code attached to model locations and edges. Its output is
independent of a specific test engine, and reachability queries can select test
purposes. Its documentation explicitly discusses assumptions needed to make
traces executable against an implementation. [Official Yggdrasil
documentation](https://docs.uppaal.org/gui-reference/yggdrasil/).

Thus even the combination of timing analysis, witnesses and generated executable
tests has strong precedent. Our contribution would be an implementation for this
small instruction set and chip, with independently observed pin evidence and
explicitly limited assumptions. Our current event-order argument is not a new
timed-automata algorithm or a replacement for general model checking.

## A decisive practical benchmark

The implemented benchmark demonstrates **reviewing a firmware revision against
a changed peer contract**. Its [recorded results](../../../results/timing_toolchain.json)
cover 508,416 modeled cases and 438 independent RTL replays. The original SPI
program meets the stricter hold requirement and the reordered version fails
it, despite correct bytes. UART adds a revision that fixes one failure but
introduces others, followed by a supplied candidate meeting the declared grid.

The practical question is whether a program can be downloaded safely for the
requested peer and operating range, even when nominal bytes still look right.
Use the existing SPI baseline and reordered reply as the first concrete case:

1. Keep the existing peer requiring one core period of setup and hold. Determine
   the acceptable clock high/low pairs for each exact program.
2. Change only the declared peer hold requirement to five core periods. Recheck
   both programs. The faster reply schedule trades hold for setup, so this must
   be allowed to reject the otherwise useful correction. Confirm the result
   independently rather than assuming a universal improvement.
3. Give a reviewer one failing program, its contract, and an exported waveform.
   Replay them in a fresh RTL run without importing the analyzer or invoking
   the original program generator. Report the violating edge and measured margin.
4. Include a held-out, manually supplied firmware revision and known passing
   controls. Treat deliberately introduced faults as seeded faults. Make no
   automatic repair claim.

A further performance comparison should evaluate three workflows on the same
programs, contracts and bounded inputs:

| Workflow | Purpose |
| --- | --- |
| Nominal byte-only RTL test | Show why correct bytes do not settle the timing question. |
| Independent RTL timing assertions over a declared parameter and phase grid | Provide a competent baseline that can catch timing failures. |
| Program analysis followed by selected independent RTL replays | Measure whether the new workflow makes operating limits and failures cheaper to establish and easier to reproduce. |

The [recorded held-out comparison](../../../results/timing_comparison.json) implements the last two
workflows for UART. It measures a 33.392 ratio between direct RTL and toolchain
median runtime, with exact agreement across 5,264 cases in each of three runs.
The held-out revision passes every declared row, so this establishes performance
on a passing revision and does not discover a new fault. Runtime for the first
workflow in the table has not been measured, nor has developer effort.

Record agreement with independent RTL, the number of full RTL transactions,
analysis and replay time separately, and whether a fresh replay reproduces the
reported event. Report protocol-specific adapter code and configuration needed
for both SPI and UART. Do not infer developer-time savings without measuring
them, or call a grid exhaustive over a continuous phase space.

Declare the programs, input families, timing assumptions and grid before running
the benchmark. A strong RTL baseline may catch every seeded fault too. In that
case the contribution is automation, bounded coverage and portable evidence,
not unique detection capability. Adding UART is useful when it shows that this
same workflow survives a different timing relationship, rather than merely
increasing the test count.

## Claim boundary

A defensible pitch for the demonstrated workflow is:
**downloadable protocol programs come with declared operating limits and
executable evidence of timing failures**.

Those limits must name the supported instruction subset, environment family,
synchronizer model, event-order convention and physical effects excluded.
Unsupported cases must fail closed. Ideal digital timing checks do not certify
metastability, pad delay, loading, mapped timing or silicon behavior. A
self-contained replay still depends on the stated simulator and RTL revision.

This review found several close predecessors and a plausible useful integration.
It does not establish first invention, an absence of other similar tools, or
selection odds for the competition.
