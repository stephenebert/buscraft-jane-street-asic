# Continuous sensor service

`service.py` provides the board-side controller path for the lead MAX31855
reply-sequence program. `ContinuousService` uses the shared PWM transport and
requires current hardware identity plus complete instruction readback. The
separate `ContinuousLoader` API remains the bounded MCP/P2 event trial.

This path has executed under CPython with an SDK-shaped facade and the unchanged
production RTL at explicit 20 and 40 MHz simulation clocks. It has not executed
on a physical board, the installed Tiny Tapeout SDK, or an on-device MicroPython
VM. Neither PWM frequency readback nor the simulated callback delays measure a
physical clock or controller latency.

## Prepare and load

Follow the board, electrical and exclusive-ownership requirements in
[README.md](README.md). Copy `startup.py`, `loader.py`, `flex_host.py`,
`routing_host.py`, `hardware_identity.py`, `diagnostic_host.py`, `continuous.py`, `clock_profiles.py`
and `service.py` onto the board import path. Importing performs no I/O;
constructing the controller resets both engines before switching to PWM.

Generate an image on the host into a new ignored output directory:

```sh
mkdir -p build/sensor-service
python tools/reply_sequence.py --clock-mhz 40 --format json \
  --output build/sensor-service/sequence.json
python tools/reply_sequence.py --clock-mhz 40 --format hex \
  --output build/sensor-service/sequence.hex
```

Use the generated JSON on the board. This example maps engine 0 SO/SCLK/CS to
UIO0/1/2, reserves only SO, and leaves all Pico UIO output enables zero. The
external SPI controller owns SCLK and CS. Provide the external SO pull-up and
respect all timing bounds in the image's `clock` contract and
[production firmware guide](../../experiments/reply_sequence/PRODUCTION.md).
The pull-up does **not** turn every interrupted frame into a detectable fault;
a late release can preserve a clear MAX31855 fault bit.

```python
import json
from time import sleep_ms, sleep_us, ticks_us, ticks_diff
from loader import SDK_REVISION
from service import ContinuousService
from clock_profiles import EXPERIMENTAL

# tt and design come from the actual board/shuttle; do not copy simulation IDs.
control = ContinuousService(tt, design, sleep_ms, sleep_us, ticks_us, ticks_diff,
    clock_profile=EXPERIMENTAL,  # explicit 40 MHz; DEFAULT explicitly selects 20 MHz
    board_identity=observed_board_and_shuttle_identity,
    sdk_revision=SDK_REVISION, exclusive_controls=True, compatible_board=True,
    hardware_profile="flex-v3", design_profile="flex-v3", engine=0,
    pin_mapping=(0, 1, 2, 3), writable_mask=1)
# At this new controller startup both engines are stopped. Release the peer
# reset-default reservations before claiming any cross-bank sensor pins.
control.stop_peer(1, release_routes=True)
with open("sequence.json") as source:
    receipt = control.load_image(json.load(source))
# uart_words must have been assembled for this declared frequency.
control.start_peer(1, uart_words, frequency_hz=40_000_000,
                   pin_mapping=(4, 5, 6, 7), writable_mask=1)
control.start()  # diagnostic reads may now consume the sensor sequence
```

`load_image` checks the declared frequency against the selected PWM profile,
word count, output permission, ISA label, little-endian encoding and SHA-256
before transport I/O. For an `edge-shift-v1` image, it reads the selected engine's
status first. A running engine with clean status continues executing during the
build 4 identity check. If a stopped engine reports a fault or loader error, a selected
STOP clears the error so identification can proceed. An active or paused engine
with a latched error requires an explicit `stop()` before retrying the load.
Base and byte-operation images use selected STOP before identification. After
confirming compatibility, the service configures routes on the stopped engine,
uploads the words, and verifies all 128 data/validity slots.
There is no ACK-only service mode or implicit clock choice. The receipt's
`image_sha256` uses the same little-endian encoding as the generator. All
controller access must remain serialized through this instance. The sensor
engine is fixed for the service lifetime; `select_engine` is refused so detach
cannot accidentally target the peer. The clock and ISA fields are declarations
bound to the uploaded word digest, not an analysis of the words' timing. Use the
matching generated image rather than relabelling a program for another clock.

Reset reserves UIO0--3 for engine 0 and UIO4--7 for engine 1, even while stopped.
STOP alone preserves those reservations. The explicit `stop_peer(...,
release_routes=True)` above stops that peer and clears its writable mask so a
sensor mapping such as `(5, 0, 2, 7)` can be installed. Then choose peer routes
whose writable pins do not overlap the sensor's. For that mapping, a UART on
`(4, 1, 6, 3)` with writable mask 1 reserves only UIO4. Input aliases do not
reserve outputs. Neither a sensor reload nor a failed route commit stops a
running peer implicitly.

`start_peer` refuses an already-running or paused peer. Use `stop_peer(1)` if
replacing that program is intentional. A rejected setup can leave a stopped
peer's loader error latched; a corrected `start_peer` clears it with selected
STOP before identification. `load_image` similarly recovers a selected sensor
fault. A route rejection leaves the active routes unchanged. Correct the
conflicting writable reservations, then retry; a full-chip reset is unnecessary.

## Acquisition handoff and post-read fault check

The external test harness first enables the application's acquisition buffer,
finishes diagnostic reads, and keeps CS high/SCLK low. It then calls:

```python
control.restart_acquisition(acquisition_ready=True, acquisition_id=1)
# The harness now fires its three SPI acquisition triggers, respecting timing.
checked = control.check_acquisition(acquisition_id=1)
# Separately compare each row with the intended frame and check the bus contract.
# This status sample does not validate row contents.
```

Readiness is an explicit assertion by the harness. It is not inferred from a
read count, the application process, or chip state. The service samples the
physical CS pin at logical input 2 before and after restart. Low CS refuses
the request; if it becomes low after START, the service stops only the sensor
and leaves the acquisition ID available for retry. These two samples cannot
exclude a pulse or a transaction between them. The harness must keep the SPI
bus idle throughout the call, and logical input 2 must be wired to CS.
A successful restart sends exactly two
selected-engine commands, STOP then START (six loader frames); the peer's clock
and program continue. No route read, program rewrite, global reset or P2 event
monitor is part of that handoff. A direct Python caller can reuse the acquisition
ID after correcting a rejected START if the controller still has a valid link.

`check_acquisition` samples selected-engine status once after the last read and
rejects a stopped, paused, faulted or loader-error state. It also samples CS
before and after that status request and refuses a low sample. It does not restart or
clear the fault. This catches the firmware selection watchdog expiring, even
when the partly received word appears plausible. It does not establish external
clock timing or detect every possible incorrect sample. Accepting samples also
requires the documented CS/SCLK timing and exclusive ownership; do not STOP,
START or clear status between sampling and this check. On timeout or failed
status, discard that acquisition, deselect CS, then explicitly request a new
acquisition ID after the harness is ready again. Its receipt explicitly reports
`frame_contents_verified=False` and `check="single_status_sample"`.

An aborted read retries the same frame, so a retry changes the expected row
sequence. Compare row contents with the intended frames separately. A too-fast
clock or a brief CS glitch can produce wrong data without a latched fault.
For the generated 20 and 40 MHz profiles, each SCLK half-cycle must be 3.2 to
12 microseconds. With symmetric half-cycles that is about 41.67 to 156.25 kHz;
it is not a universal limit for arbitrary firmware. The setup, final-rise hold,
CS-high and 800-microsecond total selection bounds still apply, including stalls.

For a dedicated raw serial harness channel, call
`run_service(control, sys.stdin, sys.stdout)`. Requests and replies are
line-delimited JSON with strictly increasing integer IDs. The sequence is:

```json
{"id":1,"op":"describe"}
{"id":2,"op":"start"}
{"id":3,"op":"acquisition_ready","ready":true}
{"id":4,"op":"acquisition_complete","acquisition_id":3}
{"id":5,"op":"detach"}
```

The serial channel consumes each request ID even when START is rejected.
After correcting the problem, send `acquisition_ready` with a higher ID and
use that successful ID for `acquisition_complete`.
The harness waits for the successful readiness reply before its acquisition
triggers, then sends `acquisition_complete` after the final read. `detach` stops
only the selected sensor, acknowledges the request, and returns without waiting
for EOF. `stop` keeps the channel open. This channel exposes no
global shutdown. On MicroPython's real `sys.stdin`, the server disables Ctrl-C interception while
active and restores character 3 on return. Pass `restore_interrupt_char=-1` to
keep interception disabled, or the previously configured character if different;
MicroPython has no getter for that setting. Other streams are not changed.
Do not share this raw channel with the REPL or logging.

Explicit `detach`, EOF, input/output failure and `close()` detach the service by
stopping only the sensor if the link is still valid. Incomplete framing or lost ownership
invalidates the controller, releases Pico drivers, and leaves the common clock
unchanged; no further STOP is attempted on an unknown handshake. The peer may
continue driving. `shutdown_all()` explicitly resets both engines and stops the
clock; constructing another controller also performs global startup.

## Reproduce the simulation

```sh
python -m pytest -q test/test_adapter_review.py test/test_continuous_service.py test/test_edge_identity.py
# Put Icarus iverilog and vvp on PATH. The output directory must not exist.
BUSCRAFT_ADAPTER_OUTPUT=build/sensor-service-rtl \
  python -m pytest -q test/test_sensor_service_rtl.py
```

The public-pin test uses the actual generated sensor image, complete readback,
five diagnostic reads, an explicit harness handoff and three acquisition reads.
At both clocks, the restart yields healthy/fault/recovery; the no-restart control
repeats the final frame. The UART output and enable agree at every common core
cycle between those runs. A prolonged selection is rejected by the post-read
fault check, and an explicit selected restart recovers. Additional cases check
latched-fault reload, a rejected peer route followed by a corrected retry,
refusal to replace a running peer, cross-bank route staging, sampled-CS guards
and explicit channel detach. A 20 MHz case reloads edge-shift firmware on
engine 1 after watchdog expiry and a route conflict while engine 0 runs.
Both clocks also deliver the three expected frames
on the custom sensor mapping. EOF stops the sensor
while the UART keeps running. Synthetic per-callback clocks exercise peer
continuity; they are not an SDK speed model. Ownership audits remain enabled;
no real-time ARM or USB deadline has been qualified.
