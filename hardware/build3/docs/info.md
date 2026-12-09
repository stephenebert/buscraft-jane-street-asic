> Historical Build 3 documentation. For the four-engine, 50 MHz submission,
> see the [50 MHz hardware guide](../../../docs/current-hardware.md).

## How it works

**Buscraft** has two independent programmable
I/O engines. Each has 128 writable 16-bit instruction words, four configurable
logical protocol pins, separate transmit and receive bytes, an eight-bit
accumulator, loop and wait counters, input synchronization and a watchdog.
Build 3 targets 40 MHz in
6×4 CMOS5L tiles. UART, SPI and I2C framing comes from loaded instructions.

The board controller retains its 20 MHz default; 40 MHz requires explicit
selection. The [clock profiles](../../../docs/clock-profile-40mhz-adoption.md)
distinguish the 40 MHz controller settings from the 20 MHz baseline.

Each engine can run, wait, pause, stop or fault without stopping its peer. A
PAUSE holds the programmed pin values and output enables while the host reads
a received byte or prepares a preloaded helper. An armed watchdog continues
through pauses and input waits while the clock runs; expiration releases that
engine's pin drive and reports a fault. Each logical pin can sample any UIO pin. Writable route descriptors reserve
exclusive physical output ownership. There is no FIFO, DMA or direct
inter-engine event channel.

The [Build 3 ISA](../../../docs/archive/notes/flex-v3-capabilities.md#instruction-set) documents the
instruction meanings, including the explicit `byte-ops-v1` accumulator
operations. The [original ISA](../../../docs/archive/notes/programmable-io.md) is a historical reference.
The [routing interface guide](../../../docs/pin-routing-migration.md) describes the changes:
JMP and LOOP have seven-bit targets; JPIN uses instruction bit 9 for target
bit 6. Previously valid legacy instruction words retain their meanings.
Unwritten instructions and fetch beyond word 127 fault. Reset invalidates both
programs. The old document's 64-word limit and physical loader map are historical;
the following pin and transport assignments apply to Buscraft.

### Pin assignment

| Signal | Assignment |
| --- | --- |
| Global request toggle | UI 0 |
| Transport command | UI 1–2 |
| Engine selection | UI 3: 0 or 1 |
| Host data nibble | UI 4–7 |
| Global acknowledgment | UO 0 |
| Selected engine readback | UO 1–4 |
| Selected engine running | UO 5 |
| Selected engine done or paused | UO 6 |
| Selected engine loader error or execution fault | UO 7 |
| Engine 0 P0–P3, reset default | UIO 0–3; configurable to UIO 0–7 |
| Engine 1 P0–P3, reset default | UIO 4–7; configurable to UIO 0–7 |

Readback and status follow UI 3, so read them before changing the selected
engine. The acknowledgment is shared. Use one transport object and serialize
complete operations across its two engine handles. This serialization applies
to host commands; both engines can execute concurrently.

**All UIO pins are protocol pins.** The board controller's UIO output-enable
mask must be `0x00`. The historical `legacy-v1` mask `0x07` and its loader wiring
are incompatible with this design. Require both `hardware_profile="flex-v3"`
and `design_profile="flex-v3"` in the board adapters. These are operator
assertions, not automatic chip detection.

## How to test

### Controlled startup

Use the [startup helper](../../../demo/asic-startup/README.md) with the explicit
`flex-v3` profile. With attached equipment isolated and exclusive ownership of
clock, reset, selection and loader inputs:

1. Assert reset and actively park the project clock LOW. Select and enable the
   project; restore loader directions and zero UI after selection. Release all
   eight UIO pins from the board controller.
2. Supply ten reset-low clock cycles, park the clock LOW, release reset and
   allow settling. Keep UI, including REQ, zero.
3. Supply three idle cycles and check zero status and ACK before any request.
   Start the continuous project clock, then explicitly CLEAR, load and START
   each required engine.

The helper uses 1 ms waits as controller scheduling choices, not measured pad
delay limits. The top captures reset assertion even while the clock is stopped.
It initializes both engines and loaders on the first two rising edges after
release, masking all protocol outputs until the second edge. The helper's
third idle edge supplies an additional idle cycle. Keep REQ=0 until startup
completes. Selection alone is insufficient; the reviewed SDK need not repeat a
reset pulse on later selections.

After any reset, deselection or power loss, discard the old transport object,
repeat startup and reload the desired images. A one-bit ACK cannot reliably
detect an intervening reset. The [reset guide](../../../docs/archive/notes/asic-reset-interface.md)
records that physical deselection removes power and loses state. Do not infer physical
retention from the powered RTL's behavior when `ena=0`.

### Loading and execution

Keep the core clock running during handshakes, execution and armed watchdog
waits. For each transport exchange, hold engine selection, command and nibble
stable for at least one core-clock period before toggling REQ, and until ACK
matches REQ. Do not issue another request before acknowledgment.

A loader byte takes three exchanges:

| Transport command | Nibble | Meaning |
| --- | --- | --- |
| 0 | Byte bits 3–0 | Begin a byte |
| 1 | Byte bits 7–4 | Complete the byte |
| 2 | Loader operation 0–3 | Consume the byte once and perform that operation |
| 3 | 0, 1 or 2–5 | Select RX snapshot, detailed status or active route P0–P3; no byte is required |
| 3 | 6–9 or 10 | Read diagnostic data nibbles or snapshot/word-valid flags |

Loader operation 0 sets the instruction address, 1 stages an instruction's low
byte, 2 commits its high byte and advances the address, and 3 issues a control.
Control byte 0 stops, 1 starts at address zero, and 2 clears program validity
while stopped. CLEAR before replacing an image so that words from a larger old
program cannot remain valid. Instruction memory cannot be changed while that
engine is running or paused; its stopped peer can be reprogrammed separately.

On the clock edge that processes reset, CLEAR or START, the affected core sets
its P3–P0 output latch to `0001` and DIR to `0000`. The stored one does not drive
P0 until firmware enables it through a writable route. Open-drain programs must
set the latch low before enabling drive. STOP, HALT and faults release enables
while retaining the current latch. Separately, the top masks all UIO output
values and enables while reset is unqualified or `ena` is low, including reset
assertion with the clock stopped. See the [core](../src/flex_core.v) and
[output masking](../src/flex_top.v).

Controls 3 and 4 read low and high nibbles of a stable RX snapshot; control 5
resumes a paused engine. Controls 6, 7 and 8 load TX, PC and loop count from a
staged byte while paused. The current Python host API supports snapshots only
during a healthy pause and rejects post-fault snapshots. STOP clears execution
state; do not use it to preserve fault-time RX data.

### Hardware identity and stored-program verification

Complete control bytes `0x20` through `0x25` capture the magic `0xBCF1`, ABI
`0x0100`, ISA `0x0002`, features `0x001F`, depth `0x0080` and build profile
`0x0003`. Selectors 6 through 9 read successive low-to-high data nibbles.
Selector 10 reports snapshot-present in bit 1 and word-valid in bit 0.
Constants have flags 3. An invalid instruction slot has data zero and flags 2;
an absent snapshot has flags zero. Selectors 11 through 15 reject.

While stopped, set an address with loader operation 0 and issue control `0x26`
to capture that slot's instruction and validity without advancing the address.
PAUSE is running and rejects instruction reads. Identity constants can be read
while running, but a state transition can invalidate the snapshot. New byte
framing, non-diagnostic execution, malformed commands, reset and disable also
invalidate it. The [complete protocol](../../../experiments/identity_readback/PROTOCOL.md)
specifies the snapshot lifetime and error behavior.

The adapter's explicit `identity-readback-v1` mode identifies the circuit before
program writes and checks all 128 slots, including the invalid tail, before
START or ARM. It does not measure clock frequency or electrical compatibility.
Older circuits require declared `ack-only` compatibility mode; there is no
automatic fallback after a mismatch.

### Route configuration

Declare four physical indices `pin_mapping=(...)` and a four-bit logical
`writable_mask` before board I/O. Configure only a healthy stopped engine;
PAUSE remains running. In the host API, `configure_pins()` stages four
nibbles and commits them atomically, then reads every active descriptor back.
Each nibble is `{writable, physical_pin[2:0]}`. Input-only aliases are legal;
writable aliases or another engine's reservation are rejected. Reservations
apply even when their owner is idle. Firmware DIR cannot enable an output that
its descriptor does not permit.

At the wire level, loader operation 1 stages the descriptor byte. Control
bytes `0x10`–`0x13` copy its low nibble into shadow routes P0–P3; control `0x14`
commits all four after conflict checks. Transport command 3 selectors 2–5 read
the active nibbles. Invalid requests leave active routes unchanged. Explicit
STOP clears selected-engine errors and resets the route shadow to the active
route. STOP and CLEAR preserve active routing. **STOP retains the loader
address and staged low byte.** A later program high byte or route command can
consume that byte. CLEAR (while stopped) invalidates it and resets the loader
address; setting a program address also invalidates it. Use STOP, CLEAR, then
an explicit address before replacing a program, and stage a fresh argument
immediately before each route or paused-state write. The
[staging regression](../../../experiments/loader_contract/README.md) checks this
distinction on both engines. Reset or disable restores default maps and full
permissions. Reselection after physical power loss requires complete startup.
Allow at least two clock edges for newly routed inputs to synchronize.

Transport command 3 with nibble 1 selects detailed readback bits
`{loader_error, fault, paused, done}`; nibble 0 restores snapshot readback.
Malformed transport frames acknowledge and report an error on the selected
engine without committing a memory word. Check both loader and execution status
before accepting a result. A transport failure invalidates the host link; it
does not silently reset the other engine. An explicit `close()` shuts down both.

### Programs and digital checks

Generate programs with the explicit `flex-v3` routing profile, and select
`byte-ops-v1` separately when using the accumulator. Each engine maps its
local P0–P3 through its declared `pin_mapping`; the table shows reset defaults. UART uses P0; I2C uses SDA=P0 and SCL=P1; mode-0 SPI
uses MOSI=P0, MISO=P1, SCLK=P2 and CS=P3. Use appropriate external pull-ups and
respect each generator's supported transaction shapes and timing limits.
A 174-clock UART bit at the default 20 MHz is approximately 114,943 baud;
the same word counts at 40 MHz would double that rate.

The [computed SPI/recovery example](../../../docs/archive/notes/checksum-routed-replay.md) runs at
40 MHz with a 156,250-baud peer and compares fresh RTL with the qualified
routed netlist. The [40 MHz controller and Linux results](../../../docs/clock-profile-40mhz-results.md)
document the external timing used in each migration.

The [frozen reviewer instructions](../../../demo/submission/ROUTING-README.md)
reproduce the earlier 20 MHz release from a separate full-history checkout
of `39baefd6d366a2acd9d109141b951e8599530738`:

```sh
./demo/submission/routing.sh --fresh-runtime \
  --output build/routing-reviewer-local
```

The eight chapters include nondefault routes, host and ISA compatibility,
SPI/UART timing and 1,920 recipe executions across the two engines. Deliberate
wrong-pin, permission and ownership failures remain in the result. The
[migration guide](../../../docs/pin-routing-migration.md) records its separate board, Linux,
race-window and OCaml evidence. The [physical qualification](../../../docs/archive/reviews/pin-routing-physical-review.md)
records that baseline's extracted static timing, final DRC/LVS and official
precheck. Build 3 has a separate
[40 MHz physical qualification](../../../docs/hardware-margin-40mhz.md). Routed
functional replay has no SDF annotation; static timing is a separate check.

## External hardware

A host supplies UI and reads UO; a clock source supplies `clk`. Both engines
share that clock and global reset. Use one host owner for selection, clock,
reset and loader signals. A manual stepping mode is useful for an isolated
smoke test; it cannot preserve a peer's real-time waveform. Keep the clock
running for continuous loading, arming, operation and watchdog expiry.

The organizers identify the ETR demo-board family and 3.3 V board I/O. Confirm
the delivered carrier, breakout, project number, SDK and CMOS5L pad limits before
connecting equipment. Appropriate pull-ups, shared ground and voltage-compatible
peers are required. RS-232 needs an external level converter. A target that
holds SCL requires a controller that supports clock stretching.

The [interface guide](../../../docs/pin-routing-migration.md) and
[continuous-clock adapter](../../../demo/asic-bringup/CONTINUOUS.md) describe Build 3
wiring and ownership. Earlier EEPROM and I2C/SWD assembly examples retain their
own legacy pin maps; translate through the explicit hardware profile rather
than wiring this chip from an old figure.

Passing simulation, layout checks and static timing does not establish package
or board timing, analog behavior, power integrity or manufactured operation.
Those remain first-silicon qualification work.
