# Automatic regressions from supplied peripheral models

September 20, 2026.

One ordinary breadth-first search generates short witnesses for two published
Linux driver bugs. Both use authentic, isolated C decisions from the original
and fixed revisions. The device semantics and surrounding host behavior are
hand-written models.

The functional experiment succeeds. The proposed originality claim does not:
distinguishing-sequence generation is established, and simple random testing
also finds these two failures quickly once the models are supplied. Retain the
regressions as verification infrastructure; do not select this search method
as the central ASIC contribution.

## Reproduce

From the repository root:

```sh
python3 experiments/generated_driver_regressions.py
```

The script requires Python 3.9 or later, a C compiler, and network access on
the first run. It verifies SHA-256 hashes of pinned Linux source files before
extracting and compiling the relevant code. Downloads, generated GPL-2.0 C,
and libraries remain in ignored build storage. Subsequent runs use verified
cached source files.

- [Common search and two models](../../../experiments/generated_driver_regressions.py)
- [MCP23x17 source adapter](../../../experiments/mcp23x17_source.py)
- [Existing ADC source adapter](../../../experiments/shared_pin_irq.py)
- [Results, controls and replay traces](../../../results/generated_driver_regressions.json)

## What is automatic

The common search starts from the two versions' initial states, chooses only
actions legal in both, and explores their paired state graph. The target is
a violation in the original version and successful event delivery without a
violation in the fixed version. Exact duplicate states are merged, retaining
one shortest history.

The search contains no device names, bug-specific sequence, preferred payload,
or preferred register. Models provide legal actions, transitions and verdicts.
The driver version changes which compiled C decision function or source table
is used. The device semantics do not change between the original and fixed
driver runs.

An engineer still supplies the initial configuration, device semantics, C
adapters, host scheduling abstraction, and success/failure conditions. This is
not automatic extraction from a datasheet, complete driver, or captured trace.
It generates joint host/peripheral scenarios, not physical emulator firmware.

## Generated results

| Case | Automatically selected witness | Actions | Product states visited | Transitions evaluated |
| --- | --- | ---: | ---: | ---: |
| AD7124 shared MISO/RDY | Supply `000002`; finish read; enable IRQ; complete next conversion | 27 | 101 | 191 |
| MCP23x17 read-clear register | Input event; debugfs dump; normal IRQ service opportunity | 3 | 6 | 7 |

Actions have unit cost. Each ADC payload bit is one action; the GPIO expander's
entire debug dump is one action. The lengths are therefore not comparable
physical execution times. They are shortest paths to the stated joint goal
within these finite models, not globally smallest Linux or wire-level tests.
The failure itself appears one action earlier in each witness; the final
action confirms the fixed model can still deliver the legitimate event.

### AD7124

The search chooses all 24 response bits instead of receiving the prior
hand-picked `00a500` example. Starting from a handled ready-low condition,
`000002` supplies a rising data edge followed by a falling edge. The latter
becomes pending while interrupts are masked. The completed read returns the
line high. On unmask, the original handler accepts prematurely; the fixed
handler rejects and later accepts the real conversion-ready event.

This reuses the exact source pair and physical preconditions documented in the
[earlier experiment](shared-pin-irq-experiment.md), including active CS and
`CS_EN=0`. The fix is
[`a87ef09b1fdf75fdc2d6b386ff23a35589173055`](https://github.com/torvalds/linux/commit/a87ef09b1fdf75fdc2d6b386ff23a35589173055).

### MCP23x17

The changed source is the register range excluded from debugfs inspection.
The [Linux fix](https://github.com/torvalds/linux/commit/b9b7fb29433b906635231d0a111224efa009198c)
includes the interrupt-capture register because reading it clears a pending
interrupt. The adapter compiles the authentic original/fixed declarations and
six unchanged regmap filtering functions. It does not rewrite the access
decision as an equivalent Python conditional.

The model selects an enabled GPIO input, interrupt-on-pin-change mode
(`INTCON=0`) and `BANK=0`.
The driver reads 16-bit values at stride-two addresses. Its read at `0x10`
covers INTCAPA/B; odd-address predicate controls are not separate bus reads.
The modeled completed read clears the pending flag, consistent with the
[datasheet's interrupt behavior, sections 3.5.9 and 3.6.4-3.6.5](https://ww1.microchip.com/downloads/en/DeviceDoc/20001952C.pdf).

The generated sequence changes an enabled input, requests a debugfs dump
before normal interrupt service, and then allows service. The original access
table lets the dump consume the event. The fixed table preserves it. Normal
service is a supplied abstraction that consumes an event if still pending;
the full MCP interrupt handler and Linux scheduler are not executed.

## Controls and baseline

The seven negative searches exhaust their finite state graphs without finding
a witness: original versus itself and fixed versus itself for both cases;
ADC with a separate ready pin; ADC with discarded masked edges; and MCP with
read-clear semantics omitted. The last three demonstrate why those inaccurate
model simplifications hide the respective bugs.
The same-version controls check search consistency, not general driver
correctness. Discarding masked edges can lose genuine notifications in both
versions even though it removes this differential witness.

For synthetic reduced payload widths one through eight, 1,020 independently enumerated bit-string
and event-order cases agree with the closed-form falling-edge condition. The
search finds no one-bit witness and finds shortest length `width + 3` for
widths two through eight. The MCP source adapter checks both access decisions
at all 22 addresses from `0x00` through `0x15`.

As an ordinary baseline, randomly choose among the same legal actions, with
no bug-specific guidance. Across seeds 0 through 99, with at most 100 attempts
and 40 actions per attempt:

| Case | Seeds finding a witness | Median attempts | Maximum attempts |
| --- | ---: | ---: | ---: |
| AD7124 | 100/100 | 1 | 8 |
| MCP23x17 | 100/100 | 3 | 17 |

This is a comparison of concrete scenario search on identical supplied models,
not a coverage benchmark for unseen devices. BFS provides shortest paths in
its declared metric. These easy examples do not show a practical advantage
that requires a sophisticated generator or dedicated hardware.

## Physical controllability remains a separate requirement

| Action | Who controls or observes it? |
| --- | --- |
| ADC payload | Peripheral supplies bits when the host clocks its read. |
| ADC read completion | The model assumes the command, all clocks and pin turnaround completed correctly. |
| Host IRQ enable | Internal host action; an external peripheral cannot directly command or observe it. |
| ADC conversion completion | Peripheral-controlled, but the generated ordering assumes a relation to host IRQ enable. |
| Expander input event | Can be driven by a test fixture. |
| Debugfs dump | Must be requested by a host-side harness. |
| Normal IRQ service | Depends on the host scheduler and surrounding driver code. |

A concrete physical test would need valid timing bounds or instrumentation for
these assumptions. Merely writing the witness into a pin program would not
establish that the host executes its part in the required order. No physical
replay, full Linux execution, protocol waveform, FPGA/PIO implementation, or
ASIC measurement is claimed. Failure flags concern the bounded local model,
not permanent data loss in an actual running system.

## Closest prior art and decision

- [MoMuT](https://momut.org/technology/) directly searches original and mutated
  models for discriminating controllable inputs and observable outputs, and
  generates reproducing tests. That is a close precedent for the main idea.
- [Shadow](https://srg.doc.ic.ac.uk/projects/shadow/) executes original and new
  software versions together to generate inputs exposing changed behavior.
- [SymDrive](https://www.usenix.org/conference/osdi12/technical-sessions/presentation/renzelmann)
  tests actual drivers with symbolic hardware inputs and compares patch I/O.
- [ACTG](https://web.cecs.pdx.edu/~congkai/papers/actg.pdf) generates device tests
  from virtual models and applies requests to virtual and silicon devices.
  Its target direction differs from replacing a peripheral to test a host.
- [ARTEST](https://chinagator.github.io/papers/J8.pdf) refines transaction-level
  generated tests into RTL stimuli. [Portable Stimulus](https://www.accellera.org/downloads/standards/portable-stimulus)
  explicitly addresses scenarios reused across simulation, emulation, FPGA and
  silicon.

No one source above is claimed to implement this exact two-bug artifact. The
underlying search, differential testing and refinement concepts are already
established. Our specific source adapters and reproducible examples are useful
engineering, but they do not establish a new general verification method.

The important remaining work would be preserving causal behavior under actual
physical execution while stating controllability and observation limits. That
is a requirement, not a newly established invention. This experiment gives no
reason to add custom ASIC features or expand this candidate into a compiler.
