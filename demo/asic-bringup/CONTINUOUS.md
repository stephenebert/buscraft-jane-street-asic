# Continuous-clock board controller

**Current selected hardware: Buscraft, with hardware identity, stopped instruction readback, explicit pin routing and output permissions.**
See the [current migration guide](../../docs/pin-routing-migration.md) and the current-profile instructions below
before wiring or loading. Earlier `legacy-v1` and fixed-bank `flex-v2` examples
are retained compatibility workflows; their pin assumptions do not declare a
Buscraft route. Always select the actual hardware profile explicitly.


For the lead MAX31855 use case, use the separate
[continuous sensor service](SENSOR-SERVICE.md), which consumes clock-bound images
and restarts only the sensor after the harness declares acquisition readiness.

`continuous.py` adds the free-running path for the specific MCP23017 interrupt
trial. The controller supports both the original and candidate hardware profiles. This code
has executed under CPython through an SDK-shaped transport against real RTL;
it has **not** executed on an RP2350, an installed MicroPython SDK, or silicon.

The reference carrier is the audited ETR revision 3.3, subject to the final
competition shuttle/board identity and electrical checks. It is not an assertion
that the organizer will supply that revision. See
[the board integration contract](../../docs/archive/notes/board-integration-contract.md)
for exact connections and ownership. For `flex-v2`, engine 0 P0/P1/P2 are UIO0/UIO1/UIO2, and engine 1
P0/P1/P2 are UIO4/UIO5/UIO6. **All Pico UIO outputs remain disabled.** The
old `legacy-v1` profile uses UIO4/UIO5/UIO6 and Pico enables `0x07`.
The SDK's generic I2C Pmod mapping cannot be used for either fixture.

## Prepare before connecting the Linux fixture

Copy these nine files to the MicroPython import path together:

- `../asic-startup/startup.py`
- `loader.py`
- `flex_host.py`
- `routing_host.py`
- `hardware_identity.py`
- `diagnostic_host.py`
- `continuous.py`
- `clock_profiles.py`
- `mcp_trigger_image.py`

Use the real `tt` DemoBoard object and select `design` from the shuttle's
project list. Take exclusive control of the project selection, reset, clock
and loader pins.
Initializing the SDK can access hardware. Keep startup isolated until the
specified output ownership and pulls have been established. The compatibility
and identity arguments below are operator declarations, not detected facts.

```python
import sys
from time import sleep_ms, sleep_us, ticks_us, ticks_diff
from loader import SDK_REVISION
from continuous import ContinuousLoader, run_server
from mcp_trigger_image import WORDS, SHA256

design = tt.shuttle.get(actual_project_name)
if design is None:
    raise RuntimeError("project absent from this shuttle manifest")
engine = 0  # Choose 0 or 1, and wire the corresponding map below.
pin_mapping = ((2, 0, 1, 3), (6, 4, 5, 7))[engine]
control = ContinuousLoader(tt, design, sleep_ms, sleep_us, ticks_us, ticks_diff,
    board_identity=observed_board_and_shuttle_identity,
    sdk_revision=SDK_REVISION,
    exclusive_controls=True, compatible_board=True,
    hardware_profile="flex-v3", design_profile="flex-v3", engine=engine,
    pin_mapping=pin_mapping, writable_mask=4,
    program_verification="identity-readback-v1")
control.configure_pins()  # PWM handover has reset both engines and their routes.
receipt = control.replace(WORDS)
if receipt["program_sha256"] != SHA256:
    control.close()
    raise RuntimeError("unexpected program image")
# Run as the foreground program on a dedicated raw USB serial connection.
# Do not multiplex REPL, logging, another console or other writes on this link.
run_server(control, sys.stdin, sys.stdout)
```

On real MicroPython `sys.stdin`, `run_server` disables Ctrl-C interception during
the raw channel and restores character 3 on return. To restore a different
known setting, pass `restore_interrupt_char` explicitly; MicroPython cannot
report the previous value. Alternate streams are unchanged.

The code asserts reset **before** switching the parked project clock to PWM,
requests 20 MHz and reads the actual SDK frequency property. It releases reset
with PWM running and reloads the complete program afterward. Thus the possible
first partial PWM pulse cannot execute a previously loaded program. Frequency
readback is an API check, not a measured frequency/duty-cycle certificate.
Actual oscillator tolerances, edge quality and board clocks still require
measurement when hardware exists.

Loading occurs with continuous PWM and a REQ/ACK handshake: data and command
settle for at least 2 microseconds before REQ toggles. Legacy polls for at most
1 millisecond. Candidate framing performs at most 16 ACK polling iterations by
default, each waiting at least 2 microseconds plus SDK access overhead; this is
a bounded polling count, not a guaranteed wall-clock deadline. Every loader byte
takes three frames. Earlier host-assisted latency evidence does not transfer. The 64-word image is the existing address `0x20`, pointer `0x0e`,
data-byte 1, falling-edge 3 trigger. Its SHA-256 is
`fee215578348fae1cc5ee0c1db98191991fe86dcd283ac923ccabd2405106e04`,
over big-endian unsigned 16-bit words. The hash is computed from the requested
image. In the diagnostic mode shown above, that image is also compared against
all 128 on-chip data/validity slots, including the invalid tail. The receipt carries
`hardware_identity`, `words_verified`, `slots_verified` and `invalid_tail_verified`.
ARM requires successful verification of the selected image. The profile constant
identifies interface lineage; it does not measure frequency, detect voltage or
validate board wiring.

For frozen hardware without these diagnostics, explicitly choose
`program_verification="ack-only"` on the controller and Linux host. This is the
default only for `legacy-v1`/`flex-v2`; `flex-v3` defaults to identity/readback. Its hash describes the requested image and its upload
has no byte-for-byte hardware confirmation. Diagnostic mismatch or readback
failure never falls back to ACK-only and never automatically starts the engine.
See [the adapter migration notes](ADAPTER-MIGRATION.md).

## Optional independent peer

For a UART program that drives logical P0, insert this after `control.replace`
and before `run_server` in the example above. Supply the assembled UART image
as `uart_words`; the peer starts immediately, before the host can request ARM.

```python
peer_engine = 1 - engine
peer_mapping = ((0, 1, 2, 3), (4, 5, 6, 7))[peer_engine]
control.start_peer(peer_engine, uart_words,
    pin_mapping=peer_mapping, writable_mask=1)
```

With trial engine 0, the UART output is UIO4; with trial engine 1, it is UIO0.
These routes stay within the peer's reset-default bank and do not claim the
trial's event output. Check the wiring and output ownership before starting.
For Buscraft, both routing arguments are required. The helper uses the same
serialized Link, restores the primary engine's status selection before
returning, and rejects selecting the primary engine or calling it after ARM.
In diagnostic mode, `start_peer()` also identifies, uploads and verifies all 128
slots before its explicit START. Verification does not stop a running peer or
change PWM, but the peer's watchdog continues to count throughout the transfer.
Upload wall-clock duration on a physical board is not measured here.
Normal FINISH and
`close()` reset both engines; the one-shot server requires whole-chip ownership.
The continuous public-pin experiment keeps a peer running while it injects an
incorrect Pico drive mask on an unused pin: the controller releases that mask
without reset, and the peer remains driven through more than 2,000 further
clock edges. This is a digital ownership-control test, not electrical contention
on a physical board.

## Linux coordination and receipts

The host requests `{"id":1,"op":"describe"}` and validates hardware profile,
engine, image digest/count, SDK and board identity **before ARM**. For the example
above, pass `--program-verification identity-readback-v1` to
`experiments/linux_host_bridge/host.py` (or the same `program_verification` keyword
to `host.run`). The host requires the exact circuit identity, all 128 verified
slots, 64 verified image words and 64 invalid tail slots in DESCRIBE, ARM and FINISH
receipts. A missing or mismatched DESCRIBE receipt prevents ARM and triggering.
The host's default `ack-only` mode accepts historical receipts lacking a mode
field, and refuses a diagnostic-mode receipt until the operator selects the
matching mode. It completes
device/IRQ/application setup, then sends:

```json
{"id":2,"op":"arm"}
```

The controller starts the already-loaded program, checks running status and
initial P2 LOW, writes an `ok:true` ARM response, and then samples P2
locally until it observes HIGH while the core remains clean and running.
Replies escape Unicode with JSON `\u` sequences, preserving the decoded value
while making character counts and UTF-8 byte counts agree across runtimes.
Counted text streams are retried after a positive short write; zero or invalid
counts end the transport through global shutdown before monitoring. An adapter
that returns `None` must accept the entire supplied text or raise an exception.
Successful writes and flushes do not establish USB delivery. The Linux host
still requires a complete reply with the matching ID before it triggers a trial.
Buffered streams are flushed when they provide `flush`; MicroPython's standard
unbuffered stdout has no such method. The latter API difference is visible in
[MicroPython's standard stream implementation](https://github.com/micropython/micropython/blob/a129b2fba1a3348088c94d0462eef16d20874dea/shared/runtime/sys_stdio_mphal.c).
The reviewed source hash is recorded in `continuous-sources.json`; this is not
an assertion about which MicroPython revision the final board firmware embeds.
The program clock continues independently of USB and the controller loop.
The local deadline is 50 ms, shorter than the program's 52.416 ms watchdog at
20 MHz. The host must independently enforce its earlier trigger deadline;
no fixed USB or Linux scheduling latency is assumed.

The Linux adapter must match the response ID, supplied board identity, pinned
SDK revision, 20 MHz frequency, 64-word count and expected image digest.
After recording the driver outcome it sends:

```json
{"id":3,"op":"finish","require_event":true}
```

Requests require strictly increasing integer IDs. The board processes queued
FINISH only after its local monitor has observed the event or rejected a trial.
FINISH returns the latched event timestamp/status and **separately** the final
status, then asserts reset before stopping PWM and releasing Pico outputs.
A delayed FINISH may report a valid earlier stimulus and a subsequent chip
fault; this code does not assign a cause to that later fault. A missing or late
event, stopped/faulted core before event capture, changed clock/ownership,
unexpected ACK, malformed request or unsupported operation cannot produce a
valid complete receipt. Legacy errors trigger global cleanup. Candidate command
failures invalidate the link and attempt to release Pico UIO drivers while
preserving the peer clock; the server reports that no global reset was issued.
Serial stream failures, `close`, normal FINISH, stream EOF and controller reconstruction are
explicit whole-chip lifecycle operations and stop both engines. This bounded
one-shot server assumes exclusive ownership of the chip for those operations.

`poll` and `close` are also supported. One controller instance permits one arm.
After finish, or after explicitly closing a failed trial, create a new controller and reload for the next trial.
The bounded physical profile requires an event; `require_event:false` is
explicitly unsupported.

The event receipt proves only that the board-side controller sampled its P2
readback before its deadline. It does not itself prove the edge reached the
MCP, occurred at the intended I2C bit, or generated a Linux event. Keep the
independent bus/IRQ capture for those checks. The reference Linux wiring also
needs a defined GPA0 LOW when the ASIC releases its output after cleanup or
expiry. Do not treat a later cleanup transition as the trial's stimulus.

## Reproduced evidence

See the [simulation runner](../../experiments/continuous_board/run.py) and
[public-pin checker](../../experiments/continuous_board/audit.py).
The preserved legacy local run is `build/continuous-board-05/`, with an independent
public-pin audit and five deliberate evidence corruptions that were rejected.
Neither Python transport timing nor the synthetic I2C vector is a physical
RP2350/USB/Linux timing model.

## Routing profile

The example above uses these Buscraft routes, with `writable_mask=4`:

| Engine | P0 / SDA | P1 / SCL | P2 / event | P3 / unused |
| --- | --- | --- | --- | --- |
| 0 | UIO2 | UIO0 | UIO1 | UIO3 |
| 1 | UIO6 | UIO4 | UIO5 | UIO7 |

Each event output stays within its engine's reset-default reservations, so the
peer need not be reconfigured. Passing engine 1 with engine 0's map would
instead conflict with engine 0's UIO1 reservation and be rejected. A cross-bank
output requires the stopped peer to explicitly release that reservation first,
as in the [routing migration](../../docs/pin-routing-migration.md#configure-load-then-arm).

Call `configure_pins()` after construction, then replace the 64-word trigger
image. The PWM handover performs a global reset, so configuring
before constructing the controller is insufficient. `describe()`, `arm()` and
`finish()` include the verified map and permissions; event monitoring follows
the declared physical P2 pin. ARM refuses an unapplied or stale declaration,
and requires logical P2 write permission (`writable_mask & 4`) before any ARM
I/O. An input-only alias cannot certify a peer engine's output as its own event.

Use one controller/link for both engines. `start_peer(engine, words,
pin_mapping=..., writable_mask=...)` validates the peer declaration before I/O,
then explicitly replaces/configures/starts that engine; configure a peer before
ARM. A running or paused engine cannot be remapped. Ownership and timeout failures
leave the shared PWM running and avoid a global reset. `finish()` / `close()`
remain the documented global shutdown for this exclusive bounded trial.

## Explicit 40 MHz timing profile

The examples above retain the supported `supported-20mhz-v1` timing contract.
The separate `experimental-40mhz-v1` profile selects 40 MHz on the current
Buscraft circuit and requires explicit selection on both controller and host.
The identifier is retained for compatibility; neither it nor `flex-v3`
provides chip capability readback. See the
[current hardware contract](../../docs/current-hardware.md). It is not a
claim of board, oscillator, USB timing, or silicon qualification. Read the
[adoption contract](../../docs/clock-profile-40mhz-adoption.md) before using it.

Pass `clock_profile="experimental-40mhz-v1"` to `ContinuousLoader` and
`--clock-profile experimental-40mhz-v1` to the Linux host. The controller
requests 40 MHz, checks the SDK frequency readback, and uses a **24 ms**
local P2 observation window. The unchanged MCP program's watchdog is
**26.208 ms** at this clock. A late or absent P2 observation invalidates the
fixture, even if the Linux trigger met its separate 20 ms lease.

ARM under this profile must explicitly acknowledge all three timing fields:

```json
{"id":2,"op":"arm","clock_profile":"experimental-40mhz-v1","frequency_hz":40000000,"active_limit_us":24000}
```

Direct Python callers pass the same three keyword arguments to `arm()`;
`start()` without timing arguments is supported only for the default profile.
New description, load, ARM, poll and FINISH receipts carry the timing tuple.
The host verifies it before ARM, after ARM, and after FINISH. A missing field,
wrong frequency, different window, or non-integer numeric value refuses the
40 MHz trial. Old default-profile receipts remain readable without
being relabeled as 40 MHz evidence.

Firmware WAIT/DELAY counts are project-clock cycles. A peer UART that used
128 cycles per bit at 20 MHz must use **256 cycles per bit** at 40 MHz to retain
156,250 baud. The MCP image remains signal-driven and retains its existing
64-word digest; its shorter watchdog is handled by the reduced active window.
