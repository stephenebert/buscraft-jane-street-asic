# Repeat a missed input during normal bus traffic

The programmable ASIC can trigger an input event during an uninterrupted I2C
read and reproduce a historical Linux driver race. In the tested late-event
cases, the old handler loses the notification; the complete upstream repair
delivers it exactly once. **All 36 declared cases passed**, including controls.
This is a completed digital application experiment, not a physical measurement.

## What the chip does

The chip watches SDA and SCL, recognizes the MCP23017 address and interrupt-flag
register read, then raises a GPIO input after three bits of the second data byte.
It uses 57 downloaded instructions, the unchanged production RTL, and no host
commands after arming. The same program works at both tested bus cadences.

The MCP23017 is a separate behavioral peripheral in this simulation. Its GPIO
input is driven by the ASIC's actual RTL output; it derives capture, status,
data replies and IRQ from that input and the observed bus. It receives no driver
version or expected-result selector. This application uses the chip as a bus
monitor and event generator beside a peripheral. It does not implement the
MCP23017 inside the ASIC. Existing UART, SPI, I2C and breakpoint applications
remain separate capabilities of the same chip.

## Why the event gets lost

The historical driver supports a shared IRQ line. An interrupt from another
device can start its handler while this expander has no pending event. The
fixture supplies that initial service opportunity; it does not run Linux's
interrupt subsystem.

1. The handler reads the two interrupt-flag bytes. Port A has already transmitted
   zero when the ASIC raises GPA0 during the Port B byte. Port B has no enabled
   source, so the complete observed word is still zero.
2. The old handler continues reading capture and GPIO registers. Those reads
   clear the newly pending event; the handler then returns without notifying
   the application because its saved flag word was zero.
3. The repaired handler returns and unlocks immediately after that zero word.
   The event remains pending. A second service opportunity reads it and delivers
   one notification.

The late event occurs after all Port A flag bits have passed. The conclusion
therefore does not depend on an undocumented snapshot time within that byte.
Primary sources are the [race repair](https://github.com/torvalds/linux/commit/897120d41e7afd9da435cb00041a142aeeb53c07),
its necessary [mutex repair](https://github.com/torvalds/linux/commit/884af72c90016cfccd5717439c86b48702cbf184),
the [old driver](https://raw.githubusercontent.com/torvalds/linux/50bdc4d44110acb5f45670227b16b9fbbaf08527/drivers/pinctrl/pinctrl-mcp23s08.c),
and [Microchip DS20001952C](https://ww1.microchip.com/downloads/en/DeviceDoc/20001952C.pdf).
This reproduces a known defect; it does not discover a new one.

## Measured result

The matrix uses three exact source revisions, three event conditions, two bus
cadences and two phase offsets. Each table row represents four cases.

| Event placement | Old handler | Intermediate repair | Complete repair |
| --- | --- | --- | --- |
| No event | 0 notifications, unlocked | 0 notifications, mutex remains locked | 0 notifications, unlocked |
| Before the handler | 1 notification, IRQ cleared | 1 notification, IRQ cleared | 1 notification, IRQ cleared |
| During the Port B flag byte | 0 notifications, event cleared | 0 notifications, event pending and mutex locked | 1 notification after second call, IRQ cleared |

The intermediate revision retains its authentic missing-unlock defect. The
test does not silently repair it or invent a successful re-entry.

An independent auditor decodes 136 complete register reads from 13,560 recorded
public-port states and matches them to the native C results. It checks complete
I2C framing, pin ownership, fixed clock cadence, IRQ effects, handler outcomes
and source identities. Six deliberately corrupted receipts are rejected.
The ASIC's event latency after the selected falling clock edge is
200.001–225.001 ns, including the bench's 1 ps observation step. The modeled
peripheral has zero propagation delay; that is not a silicon timing result.

The 20 MHz ASIC runs with controller half-periods of 100 and 26 core clocks:
nominal 100 kHz and about 384.6 kHz within bytes. Fixed byte-boundary setup makes
some low periods longer. Before any simulation, review found that the initially
proposed 25-clock low period violated the 1.3 us Fast-mode minimum. That plan
was preserved and amended to 26 clocks. No outcome, threshold or matrix was
changed after results were observed.

## Reproduce

The [one-command reviewer package](../../demo/reviewer/README.md) now builds its
pinned runtime and executes this application first, followed by the four earlier
demonstrations. Its [fresh-checkout review](../../docs/archive/notes/reviewer-autonomous-review.md)
records a passing run. Use that route to obtain the pinned source cache
automatically during the image build. The standalone commands below remain
available when that cache and runtime are already present.

Use local Docker Desktop, Python 3 and the existing pinned Linux ARM64 reviewer
image listed in `run.py`. Supply an explicit offline source cache containing
`linux-old.c`, `linux-race-fix.c`, `linux-complete-fix.c` and `Linux-GPL-2.0.txt`.
`native.py` pins and validates each file; the two repaired source URLs use the
revisions linked above and the same driver path as the old source. The GPL text
is the pinned Linux `LICENSES/preferred/GPL-2.0` file. There is no automatic
download or remote execution.

From the repository root, choose a new output directory:

```sh
python3 experiments/mcp23017_autonomous/run.py \
  --source-cache build/application-search-20261002 \
  --output build/mcp-autonomous-reviewer-01
python3 experiments/mcp23017_autonomous/audit.py \
  build/mcp-autonomous-reviewer-01 \
  --output build/mcp-autonomous-reviewer-01/audit.json
python3 experiments/mcp23017_autonomous/viewer.py \
  --run build/mcp-autonomous-reviewer-01 \
  --output build/mcp-autonomous-reviewer-view/index.html
```

The self-contained viewer compares the actual old/fixed waveforms, provides
three zoom levels and a shared cursor, and shows all 36 outcomes. It marks the
end of each recording rather than extending a shorter trace with invented
samples. Its optional evidence links refer to the sibling run directory.

The completed run is `build/mcp-autonomous-rtl-01/`. It retains exact runtime
snapshots, full upstream source and notices, unchanged handler excerpts, the
separate transport shim, GPL licenses, native executables, simulation logs,
public traces and the audit. Keep the corresponding source and notices with
any exported executable. [The completion record](../../results/mcp23017_autonomous.json)
binds these files and the independent reviews. Existing release archives have
not been changed to include this new experiment.

## What this adds to the submission

This is a concrete regression application: replay a source-grounded input race
without pausing the transfer and check the actual notification outcome. It
offers a clearer practical demonstration than timing changes alone. That is an
application-selection judgment, not a measured ranking of competing projects.

The handler executes as an unchanged C excerpt with transport, mutex and
shared-IRQ service shims. The device starts configured, with GPIO and cached
GPIO zero and capture seeded to arbitrary 0xA5; that seed is not a reset-value
claim. Only one persistent rising Port A input and sequential two-byte reads
are modeled. Driver computation and native IPC consume no simulated time;
register reads and IRQ queries receive a declared 5 us idle interval.

The separate routed-netlist replay now passes all 36 cases. Its complete
observations are byte-identical to the RTL run: 136 decoded register reads and
13,560 public pin states. The simulator compiled the exact October routed
netlist, three pinned CMOS5L cell models and a public-port wrapper; it did not
compile the behavioral production RTL. This was functional simulation without
SDF delay annotation. Five input/provenance guards also reject invalid runs.
The final receipt is `build/mcp-autonomous-mapped-01/completion.json`; its bound
audit and pre-audit report must remain together. The post-run
`supplemental-notices/` directory retains the cell-model license and attribution.
The current launcher automatically copies those notices for future runs; that
packaging-only update was tested separately and is not labeled a new simulation.

To reproduce that separate check, retain the original RTL reference, audited
physical-flow outputs and pinned PDK at the paths recorded by `mapped.py`, or
provide its explicit `--netlist`, `--physical-reference` and `--pdk-root`
options. Then choose a fresh output:

```sh
python3 experiments/mcp23017_autonomous/mapped.py \
  --source-cache build/application-search-20261002 \
  --rtl-reference build/mcp-autonomous-rtl-01 \
  --output build/mcp-autonomous-mapped-reviewer-01
```

Physical MCP behavior, electrical timing, complete Linux scheduling and board
operation remain untested. This replay does not establish silicon behavior.
Capable FPGA, PIO and event-aware simulation tools
can implement this ordering too. This gate establishes neither exclusive
capability nor faster debugging. It supports a useful application of our
programmable chip without requiring a silicon redesign.
