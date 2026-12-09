# A real driver bug hidden by an inaccurate peripheral model

September 19, 2026.

The experiment reproduces the decision that caused a published Linux ADC bug,
using the actual interrupt handlers immediately before and after its fix. A
model that separates the ADC's shared data/interrupt pin hides the failure.
This is a useful regression benchmark. It does not establish a novel ASIC
architecture or a new verification method.

## Published failure

The AD7124 shares its SPI MISO output with its active-low data-ready signal.
Some interrupt controllers remember falling edges during a masked interval.
Consequently, SPI data can leave an interrupt pending; enabling interrupts
then invokes the handler before a new conversion is ready. The Linux fix
checks the current GPIO level before reporting completion. Its fallback when
no GPIO is configured retains the original behavior.

Sources: [original failure report](https://lists.openwall.net/linux-kernel/2024/11/11/698)
and [merged Linux fix](https://github.com/torvalds/linux/commit/a87ef09b1fdf75fdc2d6b386ff23a35589173055).

The selected physical configuration holds CS low with `CS_EN=0`. A completed
data-register read returns DOUT/RDY high, and a later conversion brings it low.
The transition back from data to ready must settle before the GPIO check.
This is an actively driven output, not an open-drain bus. These conditions
come from the [AD7124-4 datasheet, digital-interface section](https://www.analog.com/media/en/technical-documentation/data-sheets/AD7124-4.pdf).

## What actually ran

Run from the repository root:

```sh
python3 experiments/shared_pin_irq.py
```

The [script](../../../experiments/shared_pin_irq.py) downloads two pinned Linux
source files into ignored build storage, verifies their SHA-256 hashes,
extracts `ad_sd_data_rdy_trig_poll`, and compiles the functions with small C
API stubs. Only the function names change. A C compiler and network access
for the initial source fetch are required; subsequent runs use verified
cached sources.

The before revision is `fa6068fb7828b5778cf7d5905c4d8c05e6f231ac`; the after
revision is `a87ef09b1fdf75fdc2d6b386ff23a35589173055`. Results record source
URLs, hashes, Python/compiler versions, group counts, and four event traces.
The generated C retains the kernel's GPL-2.0 licensing; it is not committed.

The harness models one completed 24-bit data read followed by an interrupt
enable and optional next conversion. The previous data-ready interrupt has
already been handled, its pending bit cleared, and the interrupt masked.
The shared pin starts low. Output data comes from an ordinary MSB-first
serializer. Interrupt pending state is derived from its actual falling edges.
It is not manually injected to force the desired outcome.

The bounded sweep contains **9,324 cases**:

- 259 words: all 256 values of `0x00xx00`, plus `0xffffff`, `0xaaaaaa`, and
  `0x555555`.
- Two wirings: the actual shared net and a deliberately inaccurate separate
  ready signal.
- Two idealized interrupt policies: retain masked edges or discard them.
- Three handler configurations: original, fixed with GPIO, fixed without GPIO.
- Three next-conversion conditions: absent, before interrupt enable, or after.

Every result agrees with an independently expressed closed-form edge and
handler predicate. This covers the stated finite matrix, not all possible
24-bit values or all driver interleavings.

## Result

For payload `00 a5 00`, with masked edges retained and the next conversion
occurring after interrupt enable:

| Peripheral model | Original handler | Fixed handler with GPIO |
| --- | --- | --- |
| Shared MISO/RDY | Reports completion before the conversion exists | Rejects the false interrupt, then accepts the real one |
| Separate ready signal | Appears correct | Appears correct |

The SPI payload is identical through the first divergent driver decision.
This is an equal supplied payload, not a separate SPI decoder check. The
inaccurate model removes the pin edges that expose the old handler.

Across the 259 words in that timing/controller configuration, the original
handler produces **257 premature completions** with the shared pin. The
GPIO-checked handler produces **zero**, accepting all 259 genuine completions.
The separate-ready model produces zero premature completions even with the
original handler. The two shared-pin exceptions contain no falling data edge
from the chosen initial low level: `000000` and `ffffff`.

Controls also establish that the GPIO fix without a configured GPIO behaves
like the old handler. Discarding all masked edges removes the false interrupt,
but also loses a genuine ready edge that arrives while masked. Checking GPIO
does not repair that missing notification. If a real conversion is already
ready when a retained interrupt is handled, both versions accept it.

Full results: [shared_pin_irq.json](../../../results/shared_pin_irq.json).

## Limits

This executes isolated kernel functions against a behavioral environment. It
does not boot Linux, execute the whole driver, model a complete AD7124, or run
on an FPGA, PIO, ASIC, or physical board. Time slots express event ordering;
they are not measured nanoseconds or instruction cycles. The GPIO is sampled
with zero modeled handler latency, without concurrent execution.

The test stops at the completion decision. It does not perform the extra SPI
reads a full driver might issue afterward, so it does not claim that complete
downstream transaction traces remain equal. `no_valid_completion_in_trace`
does not establish permanent sample loss in Linux. The preceding read command
is assumed; SCLK, MOSI, and CS waveforms are not executed. It does not test analog conversion
accuracy, CS deselection, framing diagnostics, stale aborted conversions, or
all interrupt-controller behaviors. Later Linux fixes for concurrency and old
conversions are separate from the source pair used here.

## Architecture decision

The operation required is ordinary: shift data on one output, return that same
output to its ready level, and drive it low when a conversion event occurs.
Connect that single physical net to both host inputs. A conventional FPGA
serializer plus timer is a strong baseline; PIO is also credible subject to
timing limits. Neither has been implemented or measured in this experiment.

Existing [Wokwi SPI](https://docs.wokwi.com/chips-api/spi) and
[GPIO APIs](https://docs.wokwi.com/chips-api/gpio) already expose the underlying
pin and edge primitives. [ARTEST](https://chinagator.github.io/papers/J8.pdf)
already studies test refinement across transaction and RTL abstractions.
These precedents prevent a broad originality claim for pin-aware models or
cross-abstraction testing.

Retain this as a real-bug benchmark for any future emulator. Do not add a
special shared-pin opcode or circuit on its evidence. A possible remaining
software question is whether explicit pin-sharing declarations can generate
small tests that expose false confidence in existing device models. That
automation is not built here, and its originality and practical advantage
remain unestablished.
