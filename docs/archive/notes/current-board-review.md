# Does the current circuit fit the proposed bench?

> **Earlier design · 6×4 at 40 MHz.** This study checked a proposed bench on paper. For the final design, see the [hardware description](../../current-hardware.md) and [bring-up guide](../../build-and-bringup.md).

The design is consistent with the proposed Tiny Tapeout carrier, ASIC breakout
and external Linux fixture at the schematic and digital-interface level. We
have not assembled that system. Buscraft is an ASIC design and controller
software, not a newly designed PCB.

The identity/readback upgrade preserves the pinout. UI carries loader requests,
commands, engine selection and data; UO returns ACK, data and status. The eight
UIO pins remain protocol signals. Readback adds no external pins or power rails.
The qualified circuit passes 28 physical checks and nine official prechecks in
the same 6×4 outline at a 25 ns clock target. These are block-level results.

## Before connecting hardware

1. Identify the delivered carrier, ASIC breakout and selected project. Confirm
   their supply and pad-voltage limits from that board's documentation. The
   library's nominal 1.20 V core corner is not an instruction to attach an
   external supply. The reference carrier's 3.3 V I/O must be compatible with
   the delivered breakout and every attached device.
2. Use the pin map and startup sequence for the exact circuit on the carrier.
   Keep the RP controller's UIO output-enable mask at `0x00` and remove its UIO
   pulls. The legacy `0x07` mask belongs to another circuit. Choose one example's
   physical route map and wiring together; the MCP fixture and generic smoke
   example deliberately use different routes.
3. Share ground and provide only the pull-ups or quiet input bias required by
   the selected protocol. Prevent competing push-pull drivers. In the MCP23017
   fixture, GPIO7/15 are reserved outputs and the two push-pull interrupt outputs
   feed separate host inputs. They must not be wired together.
4. Reset with the documented clock edges, then release reset with the clock
   low. Starting the free-running clock resets both engines; load their programs
   afterward. Parking the clock also stops a watchdog, so it is not a way to
   release an actively driven output. Use STOP or reset first.
5. Explicitly select `identity-readback-v1` in the new adapters. Check all stored
   instruction slots before START/ARM. A successful identity check establishes
   the digital interface revision; it cannot measure voltage, wiring or clock
   quality. Start with a single output and verify its waveform before attaching
   the complete Linux experiment.

The MAX31855 example emulates sensor replies. It does not require a real
thermocouple converter to produce those test frames. An actual external device
must not drive the emulated MISO line at the same time.

## What was checked

The [October integration record](../../../results/identity_integration_20261030.json) identifies the tested revision and adapters. The separate board review receipt,
`identity_board_review_20261030.json`, is absent from this checkout.

The [adapter integration receipt](../../../experiments/identity_adapters/integration_receipt.json)
binds actual public-port RTL responses to the board Loader, continuous-clock
controller and Linux host. Nine cases passed in CPython and the same nine in a
128 KiB Unix MicroPython VM, including wrong identity, corrupted images,
ownership loss, clock handover and explicit 40 MHz arming. Four controls cover
the frozen and preceding hardware. These use an SDK-shaped facade, not a
complete RP2350, real SDK internals, USB timing or physical board.

The [physical packet](../../../experiments/identity_physical/PACKAGE.md) retains layout,
netlist, extracted parasitics, raw timing reports and functional gate tests.
It includes three cell PVT corners with nominal RC. Gate tests have no SDF
delays. These are block-level implementation checks.

The earlier [20 MHz delay study](physical-bringup-review.md) remains useful as
a model of how pull-ups and loading can fail, but its accepted envelope is not
new 40 MHz board qualification. Actual pad behavior, package parasitics,
metastability, power, heat and signal integrity remain unmeasured. No simulation
here guarantees a manufactured chip will work at every board condition.
