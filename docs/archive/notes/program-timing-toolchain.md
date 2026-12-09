# Program timing contracts and portable evidence

The checker accepts executable words and a declared peer contract. It reports
which timing-grid entries work for those words, exports a concrete failure for
each rejected entry, and reproduces those failures through independent RTL
pins. SPI and UART use the same input, analysis, evidence and replay workflow.

This is a bounded digital verification tool. It does not certify arbitrary
protocols, analog synchronization behavior or physical timing.

## Use the checker

Install Python dependencies from `test/requirements.txt` and Icarus Verilog.
From the repository root:

```sh
python3 tools/check_program_timing.py \
  --contract examples/timing/spi_reordered.json \
  --output-dir build/my-timing-check --replay
```

The input includes the actual integer instruction words. No generator is run
to reconstruct them. A strict JSON schema names the supported protocol,
payload set, timing grid and uncertainty model. Unknown fields or unsupported
models are errors. Current adapters are `spi_echo` and `uart_rx`.

The checker writes `report.json` and `bundle.json`. The report distinguishes
these outcomes:

| Outcome | Exit code | Meaning |
| --- | ---: | --- |
| `satisfied` | 0 | All modeled cases meet the declared contract. Requested RTL replays also match. |
| `counterexample` | 1 | At least one modeled case fails. Requested RTL replays reproduce the exported evidence. |
| `failed` | 2 | Input, analysis consistency or evidence reproduction failed. |

Without `--replay`, `satisfied` and `counterexample` are model results only.
The report explicitly records whether RTL replay ran. A successful replay of
a failure never changes its contract verdict to satisfied.

A reviewer can copy the bundle and reproduce its evidence separately:

```sh
python3 tools/check_program_timing.py \
  --replay-only build/my-timing-check/bundle.json \
  --output-dir build/fresh-replay
```

This command validates the manifest, downloads the embedded words through the
public host pins, drives the embedded waveform parameters and measures the
result. It does not execute the instruction interpreter or invoke a program
generator to obtain expected behavior. A matching replay exits 0 even when
it reproduces a contract failure. The report lists reproduced violations.

The bundle binds the contract, exact program, analysis rows and replay cases
with content hashes and consistency checks. Each failed grid row must have
its declared counterexample in the replay set. Fresh simulation outputs,
exact case identities and observed values are checked again outside cocotb.
Source hashes identify the RTL and tool implementation used for the replay.
These checks detect inconsistent evidence; they are not digital signatures
or a separate proof that every modeled passing case is true in hardware.

## Replay on a mapped netlist

Use the dedicated runner to replay all seven declared contracts on a supplied
CMOS5L gate netlist:

```sh
python3 tools/check_gate_timing.py \
  --netlist runs/wokwi/final/nl/tt_um_stephen_ebert_protocol.nl.v \
  --pdk-root "$PDK_ROOT" \
  --output results/gate_timing.json
```

It compiles explicit cell models, the supplied netlist and the public-pin
testbench in fresh directories. It checks all 438 witness observations, case
identities, XML outcomes and requirement verdicts, and hashes the inputs and
artifacts. The existing RTL runner deliberately ignores `GATES`; setting that
environment variable does not turn an RTL replay into a gate replay.

The harness settles queued external-input writes and their combinational
paths before a coincident core edge. Its simulator-time assertions require
every observation to retain the declared timestamp. This realizes the same
external-change, core-edge, observation order as the digital model. There is
no SDF annotation, analog model or physical timing certification.

The recorded 438-case mapped replay (`results/gate_timing.json`, not included) uses a
netlist byte-identical to the final netlist in the passing official physical
build at source `83f1680`. The artifact audit (`results/physical_closure_ci.json`, not included)
binds that identity to the build, all 15 official functional gate tests and
all nine unmodified official prechecks.

## Two useful decisions

The checked-in contracts define the benchmark before execution. Run all of them:

```sh
python3 tools/check_timing_toolchain.py
```

### A faster SPI program can be wrong for a different receiver

The original and reordered 22-word SPI programs are analyzed against the same
one-period setup and hold requirements at high=5, low=4 or 5 core clocks. The
reordering improves setup. Then a second peer requires five periods of hold
at high=5, low=5. The original program satisfies that requirement; the
reordered program changes a following bit too early.

The user-facing decision is concrete: which exact program can be loaded for
this peer? Returning the correct byte or measuring only maximum speed does
not answer it. The tool exports the waveform and limiting sample edge so a
reviewer can reproduce the rejection without trusting the optimizer.

### Fixing one UART failure can introduce another

Three 16-word UART receive programs use sampling periods of 32, 30 and 31 core
clocks. They face the same explicit input bit-period grid: 480 through 520
units, where one unit is 1/16 of a core period. That is 30 through 32.5 core
clocks, at 1/16-clock increments. Every byte and all common starting phases
are included.

The 32-clock program can complete without reporting a fault yet return the
wrong byte at the faster end. The 30-clock revision fixes that particular
case but fails toward the slower end. The 31-clock revision meets the whole
declared grid. These are supplied candidate programs,
not automatically synthesized or globally optimal schedules.

The tool therefore checks a revision against an operating range, rather than
only rerunning the single input that motivated a change.

## Recorded results

The September 21, 2026 [benchmark record](../../../results/timing_toolchain.json)
contains 508,416 modeled byte/phase cases and 438 independent RTL replays.
All seven expected contract verdicts and all exported observations matched.
The replays include one concrete counterexample for each of the 22 rejected
timing rows, plus passing controls. A passing benchmark means the checker and
replays agreed; it does not mean every candidate met its contract.

| Program and contract | Passing timing rows | Decision |
| --- | ---: | --- |
| Original SPI, setup/hold = 1/1 clocks | 1/2 | Reject low=4; accept low=5. |
| Reordered SPI, setup/hold = 1/1 clocks | 2/2 | Accept both declared widths. |
| Original SPI, setup/hold = 1/5 clocks | 1/1 | Accept the stricter hold requirement. |
| Reordered SPI, setup/hold = 1/5 clocks | 0/1 | Reject despite correct bytes. |
| Original UART, 32-clock sampling | 35/41 | Accept bit-period units 486 through 520. |
| Narrow UART fix, 30-clock sampling | 27/41 | Accept units 480 through 506; introduces slow-end failures. |
| Checked UART revision, 31-clock sampling | 41/41 | Accept every declared value from 480 through 520. |

The UART ranges describe tested grid points, not interpolation between them.
All SPI rows use high=5 clocks; the stricter-hold rows use low=5 clocks.
At 20 MHz, the rejected SPI witness holds a bit for 200 ns against a 250 ns
requirement while returning the correct byte. The original UART witness
receives `00` as `80` at a 30-clock bit period, completes, and reports no fault.
The narrow fix passes that case but faults at a 32.5-clock bit period. The
checked revision passes both and the intervening declared grid.

The complete local benchmark took 337.194 seconds. Its report separates
analysis time from replay time for each contract. This is a recorded runtime,
not a controlled performance comparison with another verification tool.
The model and evidence checks also pass 206 unit tests. The earlier SPI
regression still matches 1,096 RTL replays across its 82,944 modeled cases.

## Coverage and assumptions

Both adapters use a 20 MHz ideal core and the implemented two-stage digital
input synchronizer. The model includes all 16 instruction families and their
documented execution priorities. Loading is verified separately by the public
host interface during replay. Both fixtures begin their frame 32 core clocks
after the first instruction edge. Pins are settled before START.

SPI uses whole-core-cycle high and low widths and whole-cycle setup/hold
requirements. It checks phase zero separately and the open phase interval.
Output changes remain on core edges inside the open interval; setup and hold
have affine bounds. Requirements count output-enable changes as well as
voltage changes, so an undriven high is not accepted as valid driven data.

UART allows fractional-cycle bit periods in 3125 ps increments. Its partition
places a boundary wherever an event `32T + phase + jB`, for j=0..10, coincides
with a core edge. It checks every boundary and an interior representative of
every resulting interval. Within an interval, every core input sample is
identical, so machine state and the final result are identical by induction.
Phase-zero ties use the explicit ideal order: external update, core edge,
observation. This is a reviewed analytical argument, not a machine-checked
proof about physical coincident edges.

UART analysis skips clocks only while input samples and instruction behavior
cannot change. It stops before an external edge, wait completion or watchdog
expiry. Tests compare those skips with the cycle-by-cycle interpreter,
including expiry and pin-ownership cases. The full 168,448-case original UART
analysis also matched the unaccelerated interpreter exactly.

Only the explicitly listed bit-period or width values are covered. There is
no interpolation over untested baud rates. All starting phases are covered
for each listed value under the stated ideal model. Independent pin skew,
clock jitter, variable synchronization delay, metastability, pad delay and
loading remain excluded. Early CS termination and arbitrary framing are also
outside these adapters. A custom protocol needs an explicit adapter and an
independent replay fixture.

Every failed grid row supplies one replayed counterexample. Passing controls
cover selected first, middle and last passing rows with selected byte values.
The model analysis covers every declared byte/phase combination, while RTL
replay checks the exported subset. The benchmark records those counts and
analysis/replay runtime separately. It does not claim unique detection or a
speed advantage over every optimized RTL verification strategy.

## What makes this worth developing

The practical contribution is a reviewable path from an exact downloadable
program to declared operating limits and executable evidence. A user can
change the peer contract or program, see which combinations cease to work,
and independently reproduce the limiting behavior.

The [prior-work comparison](timing-toolchain-prior-art.md) identifies strong
precedents for timing analysis, driver synthesis and model-derived tests.
This workflow is an implementation contribution for our chip, not a claim of
a new timing-verification theory. UART demonstrates reuse; protocol count
alone is not the distinction. Physical-design and submission checks remain
separate requirements for a complete competition entry.

The [held-out revision comparison](../../../results/timing_comparison.json) now measures a practical
benefit: analysis plus selected replay took 3.681 seconds median versus
122.926 seconds for a direct RTL sweep, with all 5,264 observations matching
in each of three repetitions. That revision passed the entire declared grid.
The result supports verification efficiency for this workload, not unique fault
detection, equal assurance from fewer RTL cases, or a universal speed advantage.

## Candidate profile: two engines and 128 words each

The original contracts default to `legacy-v1`. To analyze and replay the
candidate, add `"hardware_profile": "flex-v2"` and `"engine": 0` (or `1`) to
the contract. These fields are part of its hash and detachable replay bundle.
Replay then compiles the candidate top and uses the selected four-pin bank.
It does not infer the hardware interface from program length.

`Assembler(profile="flex-v2")`, the protocol generators' `profile` keyword,
and `uart_program(..., profile="flex-v2")` use the 128-word ISA. JMP/LOOP
accept addresses through 127; JPIN puts target bit 6 in instruction bit 9.
Previously valid <=64-word images retain their encoding. The UART transmitter
can emit 14 bytes in all 128 words; the default legacy limit remains six.

Run the migration checks with the same Python/cocotb/Icarus dependencies:

```sh
python3 tools/check_flex_timing_migration.py \
  --output-dir build/flex-timing-migration
```

The runner checks SPI and UART timing on both engines, including programs
relocated above address 63. A separate public-port replay compares cycle-level
observations for high-address JMP, LOOP and conditional branches, word 127,
unwritten targets, fallthrough past the final word and a full 128-word UART
transmitter. A deliberately incorrect timing model that loses JPIN target
bit 6 must disagree with the unchanged RTL. The fixture imports neither the
instruction interpreter nor the production host adapter.

For a packaged OSS CAD suite, set `OSS_CAD_SUITE` to its root. An installation
with a separate Icarus runtime directory can set `ICARUS_BIN_DIR`. The retained
reviewer container uses `/opt/oss-cad-suite` and `/opt/reviewer/icarus-bin`.

These are autonomous program timing checks. They do not transfer the original
host-assisted response-time measurements to the new three-handshake transport.
The peer engine stays idle in these checks; simultaneous execution has its own
candidate architecture tests. Existing gate-timing records and the comparison
chapters above remain evidence for the original circuit and named source.

## Buscraft configurable-pin profile

The configurable-pin design keeps the same two 128-word cores and instruction
encodings. A timing contract selects it explicitly and declares its route
before analysis:

```json
{
  "hardware_profile": "flex-v3",
  "engine": 1,
  "pin_mapping": [2, 5, 0, 7],
  "writable_mask": 2
}
```

These are additional fields in the complete SPI/UART contract above.
`pin_mapping` gives the physical UIO index of logical P0, P1, P2 and P3;
`writable_mask` reserves output capability by **logical** pin number. SPI echo
needs bit 1 for MISO. UART receive can use mask 0. The descriptor is hashed
with the exact program and contract in its detachable bundle. Missing route
fields, out-of-range pins, writable aliases, and routing fields on a legacy or
fixed-bank contract are rejected before simulation.

The current timing adapters require four distinct physical wires. Input aliases
and simultaneous peer-engine programs remain outside these adapters' scope;
the routing architecture and host tests cover those separately. Masking changes
observable output drive and input feedback, while the interpreter preserves the
core's original direction register and instruction semantics. In particular,
withholding MISO permission produces a contract counterexample even when the
core completes normally.

```sh
python3 tools/check_flex_timing_migration.py --hardware-profile flex-v3 \
  --output-dir build/routing-timing-migration
```

This creates a fresh directory and exercises both engines on different
nondefault physical mappings. Each independent public-port fixture resets the
device, releases the idle peer's default output reservations, commits and reads
back the selected descriptor, then loads the exact words. Predictions are
written before their replay. SPI and UART run both their ordinary images and
images relocated above address 63. The full 128-word UART transmitter, high
JMP/LOOP/JPIN targets, unwritten target faults and word-127 boundary cases retain
the prior checks. Additional cases deliberately set all logical DIR bits under
masks 0 and 5 and compare the eight physical output and enable pins.

The known lost-JPIN-high-bit model must still disagree with RTL. A second
control swaps the actual physical routes while keeping the predicted physical
trace fixed; it must also disagree. A missing-MISO-permission contract is
rejected by analysis and its counterexample must reproduce through public pins.
The fixtures import neither the interpreter nor the production host adapter.
`--hardware-profile flex-v2` retains replay against the frozen fixed-bank RTL;
omitting the runner's profile keeps that historical default. The general
checker and program generators continue to default to `legacy-v1`.

These results cover the stated ideal digital timing model. They do not extend
historical host transport deadlines, fixed-bank gate replay receipts, physical
pad timing, or manufactured-silicon evidence to another design.
