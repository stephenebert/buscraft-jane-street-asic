# Tiny Tapeout manual-clock bring-up loader

## Start with the 50 MHz submission

For new firmware, select `flex-quad-wide-v1` and the `word16-v1` instruction set. The chip has four engines with 512 program words each. The [instruction reference](../../docs/isa.md) shows how to assemble a first program. The [Modbus example](../../examples/build7/README.md) shows how to load and run one at 50 MHz.

The board-service model uses `hardware_profile="flex-quad-wide-v1"`, `design_profile="flex-quad-wide-v1"` and `clock_profile="simulated-50mhz-v1"`. To try the [loader and board service](../../test/test_quad_firmware.py), run this from the repository root with Python 3.11 or later and Icarus Verilog installed.

~~~sh
python3 -B -m unittest discover -s test -p test_quad_firmware.py -v
~~~

The test identifies all four engines over the simulated pins, reads back 512 instruction slots and passes a word between engines in different banks. It also exercises the board service against the RTL. The 50 MHz result is a simulation.

## Earlier manual-clock hardware

The rest of this walkthrough covers the 64-word and 128-word hardware, including the configurable `flex-v3` design. See the [routing migration guide](../../docs/pin-routing-migration.md) for those revisions.

This adds the missing program-loading controller to the existing explicit
[startup helper](../asic-startup/README.md). It is ordinary MicroPython-compatible
Python, tested under CPython against the supported hardware profiles. The
[MicroPython runtime check](../../docs/micropython-controller-check.md) also
passes 13 Buscraft scenarios at both 128 KiB and 256 KiB heaps against an
RTL-backed board facade. An oversized-image allocation failure was repaired;
the earlier failed runs are retained. It has not run on an
RP2040 or RP2350, a real SDK installation or manufactured silicon.

The smoke test confirms the public loader path: explicitly prepare the selected
project, STOP, CLEAR, set address zero, load each low/high byte with a toggled
REQ/ACK handshake, START, observe a program, STOP and replace it. An image must
contain 1–64 unsigned 16-bit words for `legacy-v1`, or 1–128 for each
`flex-v2` / `flex-v3` engine. Short images invalidate previous trailing
instructions. The diagnostic revision of `flex-v3` supports full instruction readback.
`flex-v3` defaults to `program_verification="identity-readback-v1"` to identify the circuit before
program writes and verify all 128 data/validity slots after every replacement.
Earlier hardware remains supported by explicit `program_verification="ack-only"`
(still the default for `legacy-v1` and `flex-v2`); ACK alone cannot rule out a corrupted valid
instruction. There is no automatic fallback from failed diagnostic verification.

## Select the hardware profile before wiring

The pin interfaces are incompatible. There is no default hardware profile.
For the 128-word configurable design, declare both `hardware_profile="flex-v3"` and
`design_profile="flex-v3"`, plus its pin mapping and writable mask. Historical
callers must likewise name both matching profiles. Missing, unknown or mismatched
profiles and invalid engine indices are rejected before pin I/O. These are
operator declarations. Diagnostic mode checks the circuit's magic, loader ABI,
ISA, features, depth and symbolic build profile after startup. It does not detect
board identity, voltage, physical wiring or actual clock frequency. Check the
shuttle's project list and electrical contract first.

| Profile | Program memory | Loader pins | Protocol pins |
| --- | --- | --- | --- |
| `legacy-v1` | 64 words | UI byte; UIO0–2 REQ/CMD, UIO3 ACK | UIO4–7 |
| `flex-v2` | 128 words per engine | UI0 REQ, UI2:1 framing, UI3 engine, UI7:4 nibble; UO0 ACK | Engine 0 UIO0–3; engine 1 UIO4–7 |
| `flex-v3` | 128 words per engine | Same shared UI/UO loader as flex-v2 | Four logical pins per engine mapped to any of eight UIO pins; exclusive output reservations |

For `flex-v2` and `flex-v3`, **Pico UIO enables are zero throughout** and every
UIO pull is removed. The three-frame transport lives on UI; status is selected
by engine. Use one Loader instance to operate both engines. A Buscraft
`select_engine()` call also needs the peer's explicit map and permissions; see
[the routing API](#configurable-routing-buscraft). Complete calls must be
serialized. No controller thread may create a second
request-toggle owner. The source check requires the board and host transport
syntax to match; the board has separately pinned bounded image validation.
ACK is observed first, then response data is sampled again.

A candidate transport failure invalidates the shared Link, attempts to release
all Pico UIO drivers, and raises an error without resetting either engine or
changing the clock policy. Release failures are included in the error. `control.close()`
is the explicit **global** shutdown and resets both engines. Constructing a new
Loader also performs a global startup. After any external reset, deselection or
power loss, discard the old Loader and reload both desired images. The one-bit
ACK cannot reliably detect every external reset. Manual stepping advances both
engines, and parking this clock parks both watchdogs. Use the
[continuous sensor service](SENSOR-SERVICE.md) for the MAX31855 sequence and a
live peer, or `ContinuousLoader` for the bounded MCP/P2 event trial.

## Required physical information

Check the carrier and breakout revisions, shuttle mapping, I/O voltage and
characterized CMOS5L pad limits for the board in use. The board voltage alone does not qualify the attached circuit's
drive current, thresholds or timing.

Supply a real, already-created `DemoBoard` in `ASIC_RP_CONTROL` mode and the
SDK `Design` object from the shuttle's project list for that board. No project
address or fabricated-board identifier is hardcoded here. Obtain those from the
competition shuttle when available. Check board revision, correct voltage,
selected project, and exclusive ownership of reset, clock, loader and selection.
Disable conflicting DIP switches and external clock/reset sources. Use an
isolated smoke-test hookup before attaching a live peripheral or Linux host.

The pinned SDK is `d485c7a9986336024e35d790568fca33be1c5665`; source contracts
and hashes are in [the existing source record](../asic-startup/sources.json).
This is a reviewed API revision, not automatic recognition of the installed
SDK. `compatible_board=True`, `exclusive_controls=True` and `board_identity`
are explicit operator declarations. They do not detect wiring or voltage.

<a id="first-isolated-smoke-test-buscraft"></a>

## First isolated smoke test for the 128-word design

Copy these six files together onto the board's MicroPython import path:

- `../asic-startup/startup.py`
- `loader.py`
- `flex_host.py`
- `routing_host.py`
- `hardware_identity.py`
- `diagnostic_host.py`

Imports perform no hardware I/O. The constructor below does perform startup;
first establish the actual board and shuttle identity as described above.
Keep the external application disconnected. This identity map puts engine 0's
logical P2 on **UIO2**; attach only a compatible high-impedance measurement
input and common ground there. All eight Pico UIO outputs stay disabled.

Startup establishes REQ=0, supplies ten reset-low clock cycles, releases reset
with the clock low, supplies three idle cycles, and checks ACK/status. It
leaves both engines stopped. Configure and read back the routes before loading.

```python
from time import sleep_ms
from loader import Loader, SDK_REVISION

# tt: real existing DemoBoard. Obtain this name from its actual shuttle manifest.
design = tt.shuttle.get(actual_project_name)
if design is None:
    raise RuntimeError("project is absent from this shuttle manifest")
# Write the observed board/shuttle identity; do not reuse the simulated label.
control = Loader(tt, design, sleep_ms,
    board_identity=observed_board_and_shuttle_identity,
    sdk_revision=SDK_REVISION,
    exclusive_controls=True, compatible_board=True,
    hardware_profile="flex-v3", design_profile="flex-v3", engine=0,
    pin_mapping=(0, 1, 2, 3), writable_mask=4,
    program_verification="identity-readback-v1")
control.configure_pins()
routes = control.read_routes()
assert routes["mapping"] == (0, 1, 2, 3)
assert routes["writable_mask"] == 4

# Engine 0 P2 (UIO2) is the only protocol output. Attach only a suitable high-impedance
# measurement input for this isolated smoke test, with a common ground.
control.replace([0xB004, 0x1004, 0x3002])  # DIR P2; OUT high; JMP itself
control.start()
control.step(8)
# Observe UIO2 HIGH with a logic analyzer or meter.
control.replace([0xB004, 0x1000, 0x3002])
control.start()
control.step(8)
# Observe UIO2 LOW.
control.stop()  # Output enable is released; verify with an appropriate bias.
```

These words are `direction(4)`, `out(4)` or `out(0)`, and `jump(2)`
from `tools/protocol_program.py`; the jump at address 2 keeps the output steady.
In the selected diagnostic mode, `replace()` identifies before STOP/CLEAR/write,
then reads back every slot, including the invalid tail. It leaves the engine
stopped. `start()` refuses an image without successful verification; selection,
CLEAR, program writes, link renewal and failure invalidate that authorization.
See the [adapter API and evidence](ADAPTER-MIGRATION.md) for direct readback,
verified typed uploads and compatibility selection. HIGH, LOW and release are expected physical observations, not measured
results from a manufactured board.

For a custom loader, STOP alone does not discard a staged low byte. CLEAR or
address selection invalidates it. Keep the STOP/CLEAR/address sequence used
by `replace()`, and stage fresh arguments before route or paused-state writes.
The [loader contract test](../../experiments/loader_contract/README.md) checks
this behavior on both engines through the public pins.

### Historical profiles

For the frozen configurable-pin `flex-v3` revision without diagnostic commands,
keep the same routing declarations and select `program_verification="ack-only"`.
This mode also supports the prior byte-operation revision. It uses the declared
hardware/ISA contract and ACK/behavior checks. Diagnostic mode on either older
revision refuses the identity command before STOP/CLEAR/program writes, never
silently retries unverified, and leaves START unauthorized. `legacy-v1` and
`flex-v2` require `ack-only`; their constructors reject diagnostic mode before I/O.

For an actual **flex-v2** chip only, the same output test uses matching
`hardware_profile="flex-v2", design_profile="flex-v2"`, omits the routing
arguments and skips `configure_pins()` / `read_routes()`. Its fixed engine-0 P2
is also UIO2. This is a compatibility recipe, not the selected submission.

For the preserved `legacy-v1` profile only, the Pico drives UIO0–2 (`uio_oe_pico = 0x07`) for REQ and CMD. UIO3 ACK
and UIO4–7 protocol pins remain inputs at the Pico. After startup, this loader
explicitly removes their internal pull resistors, which the pinned SDK may
otherwise preserve. External I²C SDA/SCL pull-ups must be supplied by the
verified board circuit; this helper does not configure or validate them.
Startup now removes the pulls when establishing the selected profile. Neither the Pico's API
readback nor this simulator can prove that no other physical driver is present.

Every manual half-cycle is at least 1 ms plus API overhead. This is deliberately
slow and leaves the clock LOW between operations. It is **not** the 20 MHz
application clock and cannot run an ordinary live 100 kHz I²C application.
The watchdog counts chip clock edges: parking the clock also parks the
watchdog and may retain a driven output indefinitely. Use `stop()` or assert
reset to release protocol pins; don't treat a paused clock as electrical release.
A later real application must separately validate its free-running clock and
host timing. This loader does not implement that handover.

On the legacy profile, timeout, changed ownership or a fault makes the helper attempt to assert reset, park the clock LOW and release Pico bidirectional
outputs. Failures include cleanup exceptions; recovery requires a new `Loader`
and controlled startup. This is best-effort software cleanup, not a safety
interlock or a guarantee against a disconnected controller.

## After deselection or power loss

The organizers specify that a deselected design is powered down. Treat its
program and all other on-chip state as lost. Do not reuse `control` after a
selection change or a power interruption, even if the same design is selected
again: create a new `Loader` to run controlled startup, call `replace(words)`
with the complete intended image, and then call `start()`. Mere reselection
does not guarantee a fresh SDK reset pulse.

The helper checks the currently selected design, but cannot detect an entire
deselect/reselect cycle that happens between checks. Exclusive control of
selection and explicit recovery are required. The RTL's program-retention
test for a powered `ena=0` interval does not establish retention after power
loss. For a continuous-clock Linux attempt, also discard the old ARM receipt
and host generation token and create a new controller before rearming.

## Executed evidence

The [RTL bridge experiment](../../experiments/asic_board_loader/README.md)
records the earlier helper and the startup sequence for compatibility profiles. It replaces only
physical SDK I/O with a transport whose reads come from real public RTL pins.
The result establishes a working digital controller sequence under stated
SDK API and physical-ownership assumptions. It does not certify assembly,
analog behavior, future shuttle mapping or physical propagation timing.

SDK source details that affected this implementation: the actual per-pin names
are `tt.pins.uio3` through `uio7` (some SDK docstrings show stale `uio_inN` names).
The SDK byte ports return microcotb `LogicArray`, so loader samples explicitly
convert to `int`. The selected project is checked through `tt.shuttle.enabled`;
this detects supported SDK selection changes but cannot detect arbitrary
external manipulation of the multiplexer. New source identities are recorded
in `sdk-additional-sources.json` and `microcotb-source.json`; the latter is the
exact SDK submodule revision, used under its LGPL-2.1 license in the simulator
(with individual BSD-3-Clause notices on cocotb-derived files retained).

## Configurable routing (Buscraft)

The 128-word routed design requires an explicit physical declaration before any
board I/O. Copy `routing_host.py`, `hardware_identity.py` and `diagnostic_host.py` as well as
`flex_host.py`, `loader.py` and `startup.py`. Their routing implementation is checked against the preserved
qualified experiment; only its portable import and module description differ.

The [first smoke test](#first-isolated-smoke-test-buscraft) uses the identity map.
For an optional remapping check on the same stopped controller, first move the
measurement input from UIO2 to UIO1 while no output is driven, then:

```python
control.stop()
control.configure_pins((2, 0, 1, 3), writable_mask=4)
assert control.read_routes()["mapping"] == (2, 0, 1, 3)
control.replace([0xB004, 0x1004, 0x3002])
control.start()
control.step(8)  # Expect UIO1 HIGH with the same logical-P2 program.
control.stop()
```

`pin_mapping` maps logical P0–P3 to physical UIO0–7. `writable_mask` reserves
outputs by **logical** pin; this optional example permits P2 on UIO1. Inputs
may share a physical wire. Output reservations must be exclusive even for idle programs.
START checks all four active entries and permissions against the declaration.
A descriptor readback verifies configuration, not wiring or analog behavior.

`configure_pins(mapping, writable_mask)` changes the selected declaration only
on successful commit and readback. The selected engine must already be stopped;
a paused engine remains running. A conflict leaves active routes unchanged.
Use explicit `stop()` on that engine to clear a rejected commit, then retry.
The peer is never implicitly stopped. `select_engine()` on Buscraft requires
the target engine's explicit `pin_mapping` and `writable_mask` too; serialize
all operations through this controller's shared link. To transfer a reservation,
first select and explicitly stop/reconfigure its current owner.

STOP and CLEAR retain active routes. Startup and `close()` are global operations
that reset both engines, invalidate their programs and restore bank defaults
`(0,1,2,3)` / `(4,5,6,7)`, both with mask15. Every reset, disable, deselection or
power loss requires a new controller, complete reload and route configuration.
`flex-v2` remains the fixed-bank interface; it rejects routing declarations.
Manual clock steps remain an isolated smoke test, not a real-time peer guarantee.
