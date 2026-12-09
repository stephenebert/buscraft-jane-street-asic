# Hardware identity and verified board uploads

The current Buscraft diagnostic interface is connected to `Loader`,
`ContinuousLoader`, the [continuous sensor service](SENSOR-SERVICE.md), and the
Linux MCP trial host. `Loader` and `ContinuousLoader` default current `flex-v3`
to identity/readback; spelling the mode explicitly makes compatibility clear:

```python
control = Loader(tt, design, sleep_ms,
    board_identity=observed_board_and_shuttle_identity,
    sdk_revision=SDK_REVISION,
    exclusive_controls=True, compatible_board=True,
    hardware_profile="flex-v3", design_profile="flex-v3", engine=0,
    pin_mapping=(0, 1, 2, 3), writable_mask=4,
    program_verification="identity-readback-v1")
control.configure_pins()
receipt = control.replace_verified([0xB004, 0x1004, 0x3002])
assert receipt["slots_verified"] == 128
assert receipt["invalid_tail_verified"] == 125
# The engine is still stopped. START is a separate, explicit call.
control.start()
```

The complete manual startup example and physical prerequisites are in
[README.md](README.md). Deploy `startup.py`, `loader.py`, `flex_host.py`,
`routing_host.py`, `hardware_identity.py` and `diagnostic_host.py` together. Continuous operation also
needs `continuous.py`, `clock_profiles.py` and the selected program module.
Import performs no I/O; constructing either controller resets both engines.

## Modes and API

| Selection | Upload behavior | Supported circuit |
| --- | --- | --- |
| `identity-readback-v1` | Identify before STOP/CLEAR/write; read back all 128 slots; leave stopped | Current diagnostic `flex-v3` |
| `ack-only` (default only for legacy-v1/flex-v2) | Existing STOP/CLEAR/load with ACK checks; leave stopped | Explicit `legacy-v1`, `flex-v2` or earlier/current `flex-v3` |

Diagnostic mode checks the complete identity before every verified upload. Both
supported revisions report magic `0xBCF1`, loader ABI `0x0100` and 128 words.
Build 4 reports ISA `3` and features `0x003F`. Its predecessor, build 3,
reports ISA `2` and features `0x001F`. An image containing `EDGE_SHIFT` requires
build 4. On a mismatch the loader refuses the upload before issuing STOP or CLEAR.
The controller still selects the clock and pin map independently.
[Identity and upload replay](../../experiments/prepared_bit/README.md)

Both `replace(words)` and `replace_verified(words)` perform verification in
this mode. `replace_verified` refuses ACK-only controllers rather than changing
their mode. Images are bounded and validated before I/O, including generators.
On success, the board receipt includes `program_verification`, `identity`,
`hardware_identity`, `words_loaded`, `words_verified`, `slots_verified` and
`invalid_tail_verified`. The identity dictionaries describe the same hardware
fields. All invalid tail slots must return zero data with validity clear.

`identify()` returns the six hardware fields. `read_instruction(address)`
returns `{"word": value, "valid": bool}` for address 0–127.
`verify_program(words)` compares the existing image and tail and authorizes the
selected image for START without uploading it. These methods require diagnostic
mode; memory readback also requires an already-stopped, clean engine. PAUSE is
still running, and is refused. `stop()` is explicit and does not erase the image.

START/ARM requires successful verification in diagnostic mode. Selecting an
engine, renewing the link after reset, writing program bytes, CLEAR and failures
invalidate the saved verification. Switching back to a previously verified
engine requires a new upload or verification. The application must serialize
whole operations through one controller and must not mutate its private link,
configuration or proof state. External reset, power loss and deselection require
a new controller and complete reload; a one-bit ACK cannot detect every reset.

On an unsupported identity or corrupted readback, no automatic START or
unverified fallback occurs. Transport/readback failure invalidates the controller
and releases Pico UIO drivers without resetting the peer or stopping its clock.
A completed diagnostic-command rejection leaves framing recoverable but clears verification.
For `Loader` and bounded `ContinuousLoader`, explicit `close()` is global: reset both engines, then stop the clock and release
pins. If reset fails, cleanup leaves the clock policy unchanged and reports the
failure. The separate sensor service uses selected-engine detach for `close()`
and exposes `shutdown_all()` for deliberate global shutdown. See the existing
controller cleanup tests and startup contract.

## Continuous-clock and Linux MCP trial

Pass the same `program_verification` keyword to `ContinuousLoader`. Its reset
handover invalidates program memory before PWM begins; upload and readback happen
afterward with the clock running. `describe()`, `arm()` and `finish()` include the
verification fields. `start_peer()` also verifies the peer before its explicit
START. Verification does not suspend the other engine's watchdog, so the peer's
program must allow enough lifetime for actual board/controller upload latency.

The Linux adapter requires matching selection:

```text
--hardware-profile flex-v3 --program-verification identity-readback-v1
```

The other required board, GPIO, routing and clock arguments remain in the
[continuous guide](CONTINUOUS.md). Programmatic `host.run(...)` accepts the same
`program_verification` keyword. Before ARM, and again at ARM and FINISH, it checks
the exact identity and the MCP image's 64 verified words, 128 checked slots and
64 invalid tail slots. Missing, malformed or mismatched receipts fail closed.
Legacy receipts without a mode field are accepted only in ACK-only mode.

Clock selection is separate. The default controller contract remains 20 MHz /
50 ms. The explicit `experimental-40mhz-v1` contract remains 40 MHz / 24 ms and
requires matching ARM parameters. Its historical API name is retained for
compatibility; digital qualification does not establish a physical carrier clock.
Neither physical clock/duty-cycle nor USB scheduling is measured by identity.

`ContinuousLoader` is the bounded MCP event-trial controller, not a general
continuous program runner: ARM requires logical P2 output permission and observes
P2. Programs that use P2 as an input, including the MAX31855 sequence, should use
the portable `diagnostic_host.Link`/`Engine` with explicitly owned clock callbacks,
route configuration and explicit `engine.start()`. A typed host program can use
`tools.diagnostic_upload.upload_verified_program(...)`; it also works with a
board Loader in diagnostic mode and never starts the image.

## Executed validation and limits

[The adapter experiment](../../experiments/identity_adapters/README.md) runs the
actual constructor, selected-engine methods, continuous reset/PWM handover,
ARM/event/FINISH and cleanup against public RTL pins. CPython and cached Unix
MicroPython use the same test client, including a 128 KiB MicroPython heap.
Old-hardware and corrupted-loader-byte controls are retained. The surrounding
controller/host suite checks callback failures, interrupts, changed ownership,
reset failures, serial replies and clock contracts.

This is an SDK-shaped facade, not execution of SDK internals or RP2040/RP2350
firmware. ASIC responses come from RTL; facade pin direction, clock ownership
and SDK properties are software models. No new test here runs on a physical
board or establishes electrical contention, propagation delays, board heap use,
physical clock waveform, USB latency or silicon behavior. Actual board/shuttle
selection, pad voltage/current/threshold limits, wiring and exclusive ownership
remain the operator's prerequisites in the physical integration contract.
