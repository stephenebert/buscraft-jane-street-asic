# Complete SPI capability experiment

September 21, 2026. Follow-up to the
[firmware-independent response investigation](firmware-capability-review.md).

## Decision

Retain the capability checker as supporting verification. **Retire this
demonstration as the submission's originality lead.** The full SPI experiment
confirms a useful distinction between a repairable firmware schedule and an
impossible response deadline, but ordinary timing analysis predicted both.
This gate does not establish the distinctive contribution the user requested.

That conclusion follows the [criteria recorded before execution](spi-capability-experiment-plan.md).
It does not say that the engineering work has no value, that no original
architecture is possible, or that the competition requires a new theory.
The [official competition brief](https://blog.janestreet.com/protocol-emulator-asic-competition/)
welcomes unique functionality and novel design/verification approaches. This
experiment supplies evidence of correctness, not evidence of either novelty
or selection odds.

## Demonstration

An actual host loads one of two 28-word programs into the unchanged core.
The target receives a complete mode-0 SPI byte, retains it for host readback,
and returns `80` for command `A5`, or `00` otherwise. All 256 commands are
exercised at four phases and two CS launch offsets for each of three response
gaps. The programs differ only in the order of three instructions:

| Schedule | Immediately after capturing the final command bit |
| --- | --- |
| Early comparison | Compare RX; conditionally set MISO; wait for SCLK low. |
| Conservative baseline | Wait for SCLK low; compare RX; conditionally set MISO. |

The peer discloses the final MOSI bit one core period before its sample edge
L and changes it again at L+2T. This avoids both an early-disclosure shortcut
and an accidentally extended input-hold interval. The eighth command pulse
is 2T high. The first response rise is L+GT; its setup/hold requirement is T/T.
The remaining response pulses have high/low intervals of 12T. Exact timings,
ownership rules and completion requirements are in the experiment plan.

This is a custom, explicit peer contract. It is separate from the older SPI
example's timing contract. SPI compatibility depends on the peers' timing
requirements: [Analog Devices AN-1248](https://www.analog.com/en/resources/app-notes/an-1248.html)
describes setup and hold relative to the sample edge, asynchronous CS, and
different data-update strategies. The chosen waveform is not a claim about
every SPI controller or commercial device.

The original full run showed exact
model/RTL agreement on 12,288 transactions, 98,304 response-bit samples and
22,624 MISO value/enable transitions. Each case resets the target and uses
58 acknowledged public host commands to load 28 words and start execution.
No host action assists a transaction. The negative cases are intentional.

| Gap from L to first reply sample | Early comparison | Conservative baseline |
| --- | --- | --- |
| 3T = 150 ns | 0 / 2,048 pass | 2,040 / 2,048 pass |
| 7T = 350 ns | 2,048 / 2,048 pass | 2,042 / 2,048 pass |
| 12T = 600 ns | 2,048 / 2,048 pass | 2,048 / 2,048 pass |

At G=7 the six failures are exactly `A5` at each nonzero phase and both CS
offsets. They return the correct byte and readback, but provide only 3.125,
25 or 46.875 ns of first-bit setup against the required 50 ns. The reordered
program provides at least 53.125 ns over the tested matrix. At the half-cycle
phase, the direct comparison is 25 ns versus 75 ns of setup. Both programs'
minimum measured response hold at G=7 is 750 ns.

G=3 illustrates why partial success is insufficient. The baseline's eight
`A5` cases return the wrong first bit; the other commands happen to require
the already-driven zero. The early program misses the short low interval and
does not complete or release in the observation window. Its reported capture
failures mean host readback is unavailable while it is still running, not that
the internally captured byte was observed to be wrong. Neither program meets
the full 256-command contract. The any-firmware argument below rules out a
third program satisfying that complete contract too.

## Why the fastest contract is impossible

`A4` and `A5` have identical histories until the last bit is revealed at L-T,
but require opposite first response bits. Choose the legal half-cycle phase:

| Event | Time relative to the last command rise L |
| --- | --- |
| Last bit disclosed | -T |
| e0: first synchronizer captures it | -0.5T |
| e1: second synchronizer updates | +0.5T |
| e2: an instruction first consumes it | +1.5T |
| G=3 response must already be stable | +2T |
| e3: earliest differing driven output | +2.5T |
| G=3 response sampling edge | +3T |

An input-consuming instruction can change RX or control flow, but cannot
make the dependent pin write on that same edge. Outputs remain constant
between core edges. At the required setup deadline, the target therefore
cannot supply both opposite answers, regardless of its firmware image.

The formal harness checks the actual core with two copies sharing arbitrary
1,024-bit instruction memory and all 147 initial state bits. SCLK and CS may
vary arbitrarily but identically in the two copies. MOSI differs; released
MISO is pulled high. The low-wins resolved-pad model matches the independent
bench; active output enable is required for a successful reply. There is no
host assistance. Impossibility through e2 and a satisfiable e3 control both
complete, with assumption-satisfiability checks enabled.

The arbitrary common state includes the state reached by the real shared
seven-bit prefix. Allowing additional unreachable states makes the negative
result stronger. The positive formal control by itself is not a reachable
SPI implementation. Holding the suffix's differing MOSI values through e2
is sufficient: the actual peer changes MOSI at L+2T, after the last core edge
before the deadline. Arbitrary common SCLK/CS covers the real suffix edges.

More generally, if disclosure is at d and the response requires setup S,
the necessary condition is `response_sample - S >= ceil_core(d) + 3T`.
This is a dependency lower bound, not a complete throughput formula.
G=4,5,6 remain unclassified; G=7 is not claimed optimal.

## What this adds, and what it does not

The practical addition is a complete, reproducible example that can answer:
“Can firmware scheduling repair this specified failure, or must the peer's
deadline or chip architecture change?” The G=7 failure is repaired without
new instructions or hardware. G=3 cannot be fixed by any immutable firmware
image under the declared core and contract.

The contribution is still an application of known reasoning. The earlier
[primary-source comparison](firmware-capability-review.md#closest-primary-sources)
identifies strong predecessors: [Denali section 6](https://rjoshi.org/bio/papers/PLDI2002.pdf)
for cycle-bounded target-program exclusion within its expression space,
[Hu et al.](https://arxiv.org/pdf/1905.05800) for finite examples with shared
program choices, and [Unrealizability Logic](https://arxiv.org/pdf/2211.07117)
for vector-state no-program proofs. A different hardware target and a larger
test matrix do not establish a new method. Here even the exact useful answer
was available from the short conventional schedule argument before execution.

Do not expand this checker to more protocols solely to strengthen the
originality pitch. Preserve it for evaluating future ideas. A further
originality investigation should start with a concrete emulation capability
that a competent programmable-I/O baseline handles poorly, identify the
precise mechanism needed, and set a rejection test before writing more RTL.

## Reproduction and limits

Run from the repository root:

```sh
.venv/bin/python experiments/spi_capability_gate.py
```

The [runner](../experiments/spi_capability_gate.py) writes the full report to
`results/spi_capability_gate.json` and puts waveforms, formal models, logs
and independent public-pin metrics under `build/spi-capability`. The
[EEPROM study](../results/eeprom_breakpoint.json) retains the hash of the
original SPI report.
The [RTL bench](../experiments/rtl/spi_capability_tb.v) does not decode firmware
or import the ISA model. It loads each image through the public interface,
independently counts all 16 SPI rises and reconstructs the command from MOSI.
It measures output value and enable changes and performs public RX readback
after the observation window. The runner compares every case, bit sample,
setup/hold interval and MISO transition with a separate instruction interpreter.
The waveform generator is shared test data, not an independently generated
contract oracle.

This is deterministic digital simulation and bounded SMT evidence. It does
not include metastability, variable synchronizer delay, pad timing or loading.
Four phase samples do not establish continuous or analog coverage. Events
preceding coincident core edges and samples following settled RTL are explicit
simulation conventions. Censored hold measurements are lower bounds through
the observation end. Solver logs are not separately checked proof certificates.
No physical hardware, production RTL or earlier result is changed.
