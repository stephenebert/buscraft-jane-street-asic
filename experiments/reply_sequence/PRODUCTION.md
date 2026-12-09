# Generate and use an autonomous reply image

`tools/reply_sequence.py` exposes the qualified firmware through a reusable
Python API and an offline CLI. The default is the 84-word healthy → open-circuit
fault → recovered −10.25°C image at 40 MHz with hold-last exhaustion. Cyclic wrap
uses 86 words. This is firmware for the existing `flex-v3`, `byte-ops-v1` engine;
there is no hardware queue or new hardware profile.

Run from the repository root with Python 3:

```sh
mkdir -p build/reply-sequence-images
python3 -B tools/reply_sequence.py --format json --output build/reply-sequence-images/sequence.json
python3 -B tools/reply_sequence.py --policy cycle --output build/reply-sequence-images/sequence.hex
python3 -B tools/reply_sequence.py --clock-mhz 40 --policy hold_last \
  01941400 01951401 ff5c1400
```

Hex output contains one unsigned 16-bit instruction per line. JSON contains the
same `words`, image SHA256 (unsigned 16-bit little-endian encoding), explicit
clock contract, logical pin roles, writable mask, input frames and exhaustion
policy. The CLI refuses existing output files and rejects invalid or more than
three input frames before creating an output. On a rerun choose a new output
name or omit `--output` to print to stdout. Three is the supported host API
bound, not a measured hardware capacity or a queue-overflow condition.

For a typed Python assembler image, use the production API:

```python
from tools.reply_sequence import reply_sequence_program, timing_contract
from tools.diagnostic_upload import upload_verified_program

program = reply_sequence_program(
    [0x01941400, 0x01951401, 0xff5c1400],
    policy="hold_last", clock_mhz=40,
)
contract = timing_contract(40)
# engine is a diagnostic_host.Link engine view using the caller's shared
# transport and explicitly owned running clock. Configure intended physical
# routes while stopped: logical SO=0, SCLK=1, CS=2; writable_mask=1.
receipt = upload_verified_program(
    engine, program, hardware_profile="flex-v3",
    hardware_instruction_set="byte-ops-v1",
)
# Successful upload leaves execution stopped. After checking routes and clock:
engine.start()
```

The caller supplies the diagnostic transport and physical routing. For example,
`engine.configure_pins([5, 0, 2, 7], 1)` maps SO/SCLK/CS to physical pins 5/0/2,
as used in the Linux replay; pin 7 is the unused fourth logical input. Choose the
mapping for the actual wiring and configure it before START. Do not create a
second independent Link on an already active transport. The verified helper
checks hardware identity and all 128 instruction slots, including the invalid
tail; it never starts the image automatically. See the
[diagnostic host interface](../identity_host/README.md) for callbacks and failure
handling. The board Loader can consume `program.words` with explicit
`program_verification="identity-readback-v1"`. Generate the words on the host;
this Python generator is not a MicroPython module.

`ContinuousLoader` remains the bounded MCP trigger-trial facade. Its `arm()`
and `start()` monitor an output event on logical P2, whereas this sensor image
uses P2 as a CS input. For continuous sensor service use the
[board sensor service](../../demo/asic-bringup/SENSOR-SERVICE.md), which owns a
continuous clock and mandatory identity/readback verification, or the generic
diagnostic Link/Engine with an explicitly owned continuous clock. This generator does not
change the existing board clock-profile default, configure a board clock, or
establish electrical timing.

## Timing and recovery

The new API/CLI defaults to 40 MHz. `--clock-mhz 20` selects the historical
20 MHz profile. At 40 MHz, SCLK low/high, initial CS setup, final rising-edge-to-CS
hold and CS-high gap each require at least 128 core clocks (3.2 µs); at 20 MHz
they require 64. Both profiles use an 819.2 µs selected watchdog and a 6.4 µs
peer UART bit period in the replay. SO must release within 16 core clocks
(400 ns at 40 MHz; 800 ns at 20 MHz). Ordinary abort recovery needs at least
16 watchdog clocks remaining. Use mode 0: SCLK must be low before CS falls;
idle-high selection is outside this contract and can return a wrong word without
advancing the sequence. SCLK high/low phases, CS setup, and final-rise-to-CS hold
must each be at most 12 µs. The total CS-low interval, including any stalls, must
be at most 800 µs, leaving 19.2 µs before the nominal watchdog budget. A uniform
clock meeting those phase bounds is at least 41.67 kHz; frequency alone does not
bound a stalled frame. CS may remain high indefinitely because LIMIT is disarmed
between frames. An actual 40 MHz clock must accompany a generated
40 MHz image; the metadata does not measure or select that clock.

Exactly 32 rising SCLK edges followed by CS deselection commit one sequence
step. The final falling edge is optional. Fewer or more than 32 rising edges
retry the current frame. `hold_last` repeats the final frame; `cycle` wraps to
the first. Startup with CS low waits for deselection. A watchdog fault releases
SO and requires public host START, which resets the sequence to frame zero;
it does not recover merely because CS rises. See the
[experiment contract](README.md) for scope and independent pin checks.

SO requires a pull-up for the specified undriven-high behavior; the simulation
models that bias as an ideal logic one. Without it, a fully released read can be
`00000000`, a plausible fault-clear 0°C. A timeout before the tenth sampled bit
of `01951401` produces `01800000` (fault-clear 24°C) with low bias and `01ffffff`
(fault set) with high bias. A pull-up does **not** detect every arbitrary release:
after the fault bit D16 has already been sent as zero, releasing SO only changes
the remaining suffix. The current-RTL test releases after 20 healthy-frame bits
and observes `01941fff`, still D16=0 and 25.25°C, for timeout, STOP, and STOP/START.
Reserved-bit validation could reject that particular word, but the usual D16
fault check cannot. No resistor is claimed to make arbitrary interruptions safe.
Do not issue host STOP/START during selection; discard any interrupted or overdue
read and check engine status before accepting it. Choose resistor and loading
from actual board electrical requirements; this check establishes neither value
nor rise time and is not physical qualification.

The software controller generators in `tools/protocol_program.py` separately
reject watchdog budgets too short for a no-stall transfer plus 256 host-readback
clocks. SPI needs more than `17*half_period+4+256` clocks; I2C conservatively
needs more than `40*half_period+160+256`. Thus default 256-unit budgets accept
SPI half-periods through 3839 clocks and I2C through 1627. Larger explicit budgets
permit the existing maximum timing arguments. I2C idle waits, clock stretching,
and host delays consume the same budget and require additional allowance.
Accepted timing does not guarantee completion under arbitrary external stalls.
Normal images, including all six qualified reply-sequence image hashes, are
unchanged.

Run the new current-core review regressions and nine paired defect controls with
an existing cocotb environment and Icarus (no hardware or CAD):

```sh
python -B tools/check_current_core_mutations.py \
  --iverilog /path/to/iverilog \
  --output build/current-core-review-01
```

The runner copies current RTL into a new output directory, runs 13 baseline cases
(nine core boundaries and four firmware cases), then requires each of nine
mutations in `test/current_core_mutations.json` to fail its named paired test.
Logs, XML and source hashes are retained there; compile/import errors and skipped
or incomplete tests do not count as killed mutants. This finite catalog adds
coverage for the review's nine survivors; it is not exhaustive verification or
a replacement for the existing 12-case submission suite. The firmware cases
check the accepted slow generator endpoints, both 20/40 MHz maximum phase
profiles, timeout recovery, and early/late SO release with both ideal biases.

`experiments.reply_sequence.program.assembled_program` remains a compatibility
import with its historical `watchdog=64` default. New callers should use
`reply_sequence_program(..., clock_mhz=40)` to bind firmware and clock explicitly.

## Main integration evidence

The [integration summary](../../docs/archive/notes/identity-integration-results.md)
reports the fresh main replay. The detailed commands remain in the engineering
workspace’s `integration_receipt.json`. The production API is checked
against six previously qualified image hashes: 20/40 MHz, hold-last, cycle, and
an arbitrary-byte cyclic sequence. The source snapshot includes the production
generator, so both the RTL matrix and the real Linux autonomous case consume the
same implementation. The Linux comparator retains its existing constant-frame
reload generator; the no-advance control changes one instruction in the
production image. Historical qualification receipts and snapshots remain intact.

The Linux runner accepts an explicit cached dependency directory; it checks the
same kernel/module/application source hashes and firmware hash after relocation.
See [Linux reproduction](linux/README.md) for the dependency layout and limits.
Fresh guest/application compilation, RTL compilation, QEMU boots and captured
transactions are distinct from reused kernel/module bytes and the cached local
runtime. No physical board or new routed-netlist timing result is claimed here.
