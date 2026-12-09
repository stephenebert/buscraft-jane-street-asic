# SPI response instruction experiment

September 19, 2026. This is an executable specification experiment, not RTL,
measured hardware or an originality claim. It checks whether a small extension
of the [output baseline](uart-baseline.md) can receive a command and produce
the first dependent reply bit without an extra SPI clock gap.

Run the deterministic study from the repository root:

```sh
python3 experiments/spi_response_baseline.py
```

The script prints JSON containing the complete sweep results, two reproducible
failure cases, their input/sample timelines and model diagnostics. It uses only
the Python standard library. The loader and physical pads are outside this model.

## Proposed instruction and sampling contract

The model implements the eight existing output instructions and adds three
ordinary instructions. These encodings are proposals; the current RTL still
rejects these opcodes.

| Opcode | Instruction | Operand and behavior |
| --- | --- | --- |
| `8` | WAITPIN | Pin in bits 2:0, required level in bit 3. While the synchronized input differs, retain PC and working state. When equal, advance PC; the following instruction executes on the next core edge. |
| `9` | INBIT | Pin in bits 2:0. Set the eight-bit shift register to `{old[6:0], synchronized_input}` in one clock. |
| `A` | JBIT | Shift-register bit index in bits 8:6, target address in bits 5:0. Branch when that bit is one; otherwise advance. Both cases take one clock and preserve the register. |

Other operand bits must be zero. WAITPIN tests a level, not a queued edge.
Firmware explicitly waits for low then high to recognize each clock rise.

Each input has two synchronizer stages. On core edge n, the instruction consumes
the old second stage, then stage 2 receives old stage 1 and stage 1 captures raw
pins. Thus execution sees the input sampled at edge n-2. Time is represented in
sixteenths of a core period. External changes precede coincident core edges, and
SPI observations follow core execution. This explicit digital tie convention
does not model metastability or establish behavior at physical setup/hold limits.
Initially SCLK/MOSI are low and CS, including its synchronized value, is high.

## Transaction and program

SPI mode 0, MSB first: clocks 1 through 8 carry a command; clocks 9 through 16
sample `FF` for an odd command and `00` for an even command. CS remains low for
all 16 clocks. MOSI changes on falling edges, including a change opposite the
command's last bit during the response, so delayed sampling can be detected.
MISO during the command is ignored. The first response must have been stable
for at least one complete core period before rising edge 9.
Separately, the shared checker applies a chosen response window: the response
instruction must execute no earlier than the raw falling edge after command
bit 8. This is an additional contract, not implied by the response-value and
setup checks or established here as a universal SPI requirement. The first four
programs retain WAITPIN SCLK, 0 before committing; an 11-word control below
removes it and reports each failure category separately. Neither contract
requires an output transition exactly on a falling edge or establishes physical
SPI output-delay limits.

The original branch-based program occupies 16 of 64 words:

```text
 0  WAITPIN CS, 1
 1  WAITPIN CS, 0
 2  LOAD 0
 3  COUNT 8
 4  WAITPIN SCLK, 0
 5  WAITPIN SCLK, 1
 6  INBIT MOSI
 7  LOOP 4
 8  JBIT 0, 12
 9  WAITPIN SCLK, 0
10  OUT 1                  # MISO low; output bit 0 stays high
11  JMP 14
12  WAITPIN SCLK, 0
13  OUT 3                  # MISO high; output bit 0 stays high
14  WAITPIN CS, 1
15  JMP 0
```

MISO is output bit 1. SPI inputs reuse `ui[0:2]` for SCLK, MOSI and CS after
loading. One physical controller must own these shared loader/input wires;
independent drivers cannot both remain connected and enabled. Keep START data
stable through acknowledgement, then hold loader request unchanged during SPI.
There are no spare `uio` inputs in the current status-output allocation. A
dedicated push-pull output supports this single-target experiment; shared-bus
tri-state MISO is not implemented.

The waveform provides eight core periods between CS assertion and the first
clock rise, then sixteen core periods of deselection between transactions.
Mid-command CS abort, variable-length frames, streaming multiple commands under
one CS, indefinite-clock timeouts and output-enable control are not tested.

Full command reception is checked against the independently specified command
bits using **model-exposed INBIT samples and the register observed at JBIT or
immediately before the reply SHIFT**.
These are diagnostic software observations, not proposed hardware trace state
or an externally observable verification interface. All 16 MISO samples are
recorded; only response samples 9 through 16 have specified values.

## Recorded results

The core period is 50 ns. For each command and phase, the study sends
`command XOR 1` followed by `command`. Their opposite final bits force opposite
replies, exposing late output transitions that an unchanged default zero could
otherwise conceal. The eight phases are 0, 1/8, ..., 7/8 of a core period.

| Symmetric SPI rate | Transaction pairs | Failed pairs | Worst edge-8 to OUT execution | Minimum first-response setup |
| --- | ---: | ---: | ---: | ---: |
| 1 MHz, high/low each 10 core periods | 2,048 | 0 | 13.875 periods, 693.75 ns | 6.125 periods, 306.25 ns |
| 2 MHz, high/low each 5 core periods | 2,048 | 0 | 8.875 periods, 443.75 ns | 1.125 periods, 56.25 ns |

OUT execution time is recorded even when its value already matches the pin.
This separates the response decision/commit from an absent electrical edge.
These are maxima over the sampled phase grid, not a proof over continuous phase.

### Continuous phase under the ideal model

A separate analytical argument covers continuous phase for these integer-width
waveforms. Every external transition occurs at `k*T + phi`, with integer `k`
and one common phase `phi`. For `0 < phi < T`, every transition falls between
the same pair of core edges. Raw values at each core edge are identical across
that interval. By induction, synchronizer values, executed instructions, output
values and output-change times are identical too.

An external observation sees the same output throughout this phase interval.
Its setup time is `k*T + phi`, while response commit latency is `j*T - phi`,
for fixed integers `k` and `j`. With a required setup of exactly `T`, pass/fail
cannot change inside the interval. Checking one interior phase therefore covers
it; phase zero is checked separately using the model's explicit tie convention.
The script checks all 256 command pairs in these two classes and reports:

| SPI rate | Latency supremum | Setup infimum | Failed representative pairs |
| --- | ---: | ---: | ---: |
| 1 MHz | 14 periods, 700 ns | 6 periods, 300 ns | 0 of 512 |
| 2 MHz | 9 periods, 450 ns | 1 period, 50 ns | 0 of 512 |

These extrema include open-interval limits; they need not be attained by any
phase. This is a reviewed analytical argument, not a machine-checked proof.
It requires fixed external scheduling, integer-cycle widths/gaps/stalls, one
common phase, identical initial state and core-edge-only output changes. Jitter,
independent pin skew, fractional widths or physical sampling uncertainty need
additional analysis. A noninteger setup threshold requires checking the affine
bounds instead of relying on one representative's pass/fail result. This
standard event-order argument is not an originality claim.

### Width and stall sweeps

The boundary sweep independently varies high and low widths from 2 through 8
core periods. It tests commands `00`, `55`, `AA`, `FE`, each with its opposite-bit
predecessor and all eight phases. Of 1,568 pairs, 740 fail. The smallest tested
low width with zero failures at each high width is:

| High width | 2 | 3 | 4 | 5 | 6 | 7 | 8 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Minimum passing low width | 7 | 6 | 5 | 5 | 5 | 5 | 5 |

This is the observed boundary for four command patterns and integer widths, not
a general operating guarantee. Failures include wrong response bits and correct
bits with insufficient setup.

In 80 additional pairs, a single high or low phase at bit indices 0, 3, 7, 8 or
15 is extended by 37 core periods. All pass. The largest edge-8 to OUT latency is
45.875 periods when the final command high phase is extended. The deadline also
moves with the stalled external clock; this is not an intrinsic fixed latency.
The main matrices, boundary sweep and stall tests total 5,744 pairs, excluding
the small initial branch sanity check and traced reruns.

## Firmware comparison

Run the comparison with the same Core, waveform generator and pin checker:

```sh
python3 experiments/spi_firmware_comparison.py
```

The default output is `build/spi-firmware-comparison.json`; `--output` selects
another path. The report includes program words, source hashes, sweep counts
and failure timelines. The comparison imports the shared implementation directly.
It neither rewrites the model nor changes instruction or synchronizer semantics.

This particular reply needs no JBIT. All eight response bits equal the captured
command's least significant bit, so an existing SHIFT to MISO followed by holding
that output produces the whole reply. The resulting 12-word program is:

```text
 0  WAITPIN CS, 1
 1  WAITPIN CS, 0
 2  LOAD 0
 3  COUNT 8
 4  WAITPIN SCLK, 0
 5  WAITPIN SCLK, 1
 6  INBIT MOSI
 7  LOOP 4
 8  WAITPIN SCLK, 0
 9  SHIFT MISO             # Write captured bit 0, then hold it for the reply
10  WAITPIN CS, 1
11  JMP 0
```

The other optimization loops over seven received bits, then handles the final
bit explicitly, removing its trailing LOOP. Combining these alternatives gives:

| Program | Words | Boundary pairs failing | Minimum passing low width at high widths 2 / 3 / 5 |
| --- | ---: | ---: | --- |
| Original branch | 16 | 740 | 7 / 6 / 5 |
| Final receive iteration outside loop, then branch | 19 | 676 | 6 / 5 / 5 |
| Eight-bit loop, then SHIFT | 12 | 676 | 6 / 5 / 5 |
| Final receive iteration outside loop, then SHIFT | 15 | 644 | 5 / 5 / 5 |

Each of these four programs runs 7,792 transaction pairs: all 256 commands at eight phases for
high/low widths 10/10, 5/5 and 5/4, plus the same 1,568-pair boundary and 80-pair
stall sweeps. This excludes one traced rerun per program. All four pass every
10/10, 5/5 and stall pair. Their sampled worst commit latencies remain 13.875
and 8.875 core periods at 10/10 and 5/5, respectively. Minimum first-response
setup remains 6.125 and 1.125 periods.

At high=5, low=4, all four fail 1,792 of 2,048 pairs. These failures concern
first-response setup only; command capture and response values are correct.
For these four programs, the failure persists because each observes the synchronized final
fall at the same core edge, then executes its output instruction one edge
later. Removing LOOP or JBIT can reduce overhead when the high phase is shorter,
as the boundary results show, but cannot advance that synchronized observation.
For the phase=1/8 example below, each commits at 112, only 0.125 periods before
the first response sample. This result is specific to their explicit wait for
the falling edge, as the next control demonstrates.

The full original study was rerun after adding the program parameter, SHIFT
diagnostics and before-falling-edge check. Its JSON results, including failure
timelines and continuous-phase bounds, were unchanged. The tracked comparison
also reproduced all four programs' prior scratch results exactly.

### Scope control: omit the final falling-edge wait

The comparison additionally runs an 11-word program with the same first eight
instructions as the original receive loop, followed by:

```text
 8  SHIFT MISO
 9  WAITPIN CS, 1
10  JMP 0
```

It prepares the reply as soon as the receive loop finishes. The shared checker
is unchanged, including the additional response-window check. The JSON reports
failed pairs separately for response values, first-response setup, command
capture, response commit and the chosen after-fall window. Each row tests all
256 command pairs at all eight phases, for 6,144 pairs in total:

| High / low widths | Wrong response pairs | Setup failure pairs | Before-fall failure pairs | Minimum first-response setup |
| --- | ---: | ---: | ---: | ---: |
| 10 / 10 | 0 | 0 | 2,048 | 14.125 periods |
| 5 / 5 | 0 | 0 | 0 | 4.125 periods |
| 5 / 4 | 0 | 0 | 0 | 3.125 periods |

Full command capture and exactly one response commit also pass throughout.
The sampled worst commit latency is 5.875 periods in all three rows.

At high=5, low=4, phase=1/8, SHIFT executes at 109, after the raw fall at
108.125 and before the first response sample at 112.125. It passes even the
additional window check without explicitly waiting for that fall. At high=10,
the same instruction delay prepares data before the later fall, failing only
the chosen window. Extending the final command high phase by 37 periods also
produces only window failures in the additional traced pair; response values,
setup and full-byte capture remain correct.

The previous high=5, low=4 miss therefore measures the explicit WAITPIN-low
path. It is not an unavoidable SPI deadline or evidence that new hardware is
needed. The 11-word program meets the tested value/setup contract at all three
widths. Retaining an after-fall commit requirement across variable or stalled
high phases is a separate design choice that requires suitable firmware.

## Concrete failures

The first boundary failure in loop order has high=2, low=2, phase=0 and command
pair `01,00`. In its first transaction, edge 8 occurs at core time 68. The last
bit is captured at 71, LOOP executes at 72, and JBIT at 73. Edge 9 at time 72
already samples the old zero instead of one. Edge 10 at 76 is also wrong; OUT
finally executes at 77. Full command decoding is correct, but the response is
late. The JSON includes the actual nearby raw and synchronized states.

A closer boundary case has high=5, low=4 and phase=1/8, again using `01,00`:

| Core time | Event |
| ---: | --- |
| 103.125 | Command edge 8 presents final bit one. |
| 106 | WAITPIN observes synchronized SCLK high. |
| 107 | INBIT captures the final bit. |
| 108 | LOOP finishes; raw SCLK falls at 108.125. |
| 109 | JBIT selects the one response. |
| 111 | WAITPIN observes synchronized SCLK low. |
| 112 | OUT raises MISO. |
| 112.125 | Response edge 9 samples the correct one. |

Only 0.125 core periods, 6.25 ns, separate the output change and sampling.
That fails the declared 50 ns setup requirement despite the byte value being
correct. Both transactions fail this margin check. Increasing the low phase
to five periods makes the sampled 2 MHz matrix pass.

For this restricted workload, WAITPIN and INBIT are sufficient additions to the
existing output ISA. The experiment does not establish a need for JBIT, although
the original branch program still exercises its proposed semantics. It does not
validate RTL, mapped timing, silicon,
metastability behavior, pad delay or competitive advantage over existing PIO.
