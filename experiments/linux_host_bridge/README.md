# Reference Linux host for a future physical trial

**Current selected hardware: Buscraft, with explicit pin routing and output permissions.**
See the [current migration guide](../../docs/pin-routing-migration.md) and the current-profile instructions below
before wiring or loading. Earlier `legacy-v1` and fixed-bank `flex-v2` examples
are retained compatibility workflows; their pin assumptions do not declare a
Buscraft route. Always select the actual hardware profile explicitly.


This adds a concrete Raspberry Pi 4 Model B host implementation. It is source
and digital evidence, not a tested Pi installation or assembled-board result.
Use it only after binding the [current bring-up guide](../../docs/build-and-bringup.md)
to the actual shuttle, breakout, supply rails and project identifier. The
[older board contract](../../docs/archive/notes/board-integration-contract.md) retains useful
source/electrical context but its legacy loader assignments are not Buscraft wiring.
The primary source review is in [source-audit.json](source-audit.json).

## Wiring and ownership

| Pi4 connection | Function |
| --- | --- |
| BCM GPIO2 / header pin3 | Native I2C1 SDA to MCP23017 SDA and ASIC P0 observation. |
| BCM GPIO3 / header pin5 | Native I2C1 SCL to MCP23017 SCL and ASIC P1 observation. |
| BCM GPIO17 / header pin11 | Input from the separate two-input AND gate's output; shared level-low IRQ. |
| BCM GPIO27 / header pin13 | Active-low second source to one AND input. MCP23017 INTA drives the other input. |
| Ground / e.g. header pin6 | Common signal ground. |
| USB | Local JSON control of the demo-board RP2350; no external clock source. |

The Pi table names logical ASIC pins. For the current engine-0 example below,
`pin_mapping=(2, 0, 1, 3)` means **SDA → UIO2, SCL → UIO0 and GPA0 stimulus ←
UIO1**. This is the continuous application's map, distinct from the isolated
identity-map smoke test. Match it in the board controller and Linux command.
The RP2350 drives no UIO pins; it uses the dedicated UI/UO loader interface.
Check physical header positions against the delivered board revision.

The sources are separate gate inputs. Do not join push-pull INTA and GPIO27.
An external pull-up must hold the GPIO27 gate input inactive while the Pi boots
or is unpowered, subject to the chosen gate's power sequencing specifications.
The overlay disables internal pulls on GPIO17/27 and initially selects inputs;
the module then takes GPIO27 as an output with initial physical HIGH. The Pi's
fixed I2C pull-ups and any MCP board pull-ups must be included in the actual
load calculation; the earlier 4.7 kΩ delay experiment is not a measurement of
this Pi bus. No independent power supply outputs are joined by this map.

The overlay requests 83,333 Hz from the native BCM2711/BCM2835 I2C controller.
Its actual divider, waveform, framing, rise time and load still need measurement.
In particular this does **not** inherit the earlier simulation's 7 µs framing
guards merely by selecting approximately the same bit frequency.

MCP A2:A0 are low (address0x20), with defined reset and local decoupling. The
app requests GPIO7 and GPIO15 output-low and holds both handles throughout the
trial. Leave these output-only pins unconnected. GPA0 is the ASIC P2 stimulus
input, with a defined LOW when the ASIC releases it. Other input pins need
defined levels. GPIO0 is requested for rising-edge events through the complete
kernel driver; the app never calls its interrupt handler directly.

## What is implemented

`tt_linux_bridge.c` is a normal platform driver for the overlay. It requests the
same IRQ as the complete MCP driver with shared, oneshot and level-low flags.
Its primary handler releases GPIO27 atomically, then records when the second
source was serviced. Probe rejects sleeping GPIO controllers and wrong
polarities or IRQ routing. The exclusive misc-device descriptor protects
ownership; closing it releases the other source. This adapter does not replace
the native I2C controller or the MCP driver.

`host.py` first checks the Pi model and the selected GPIO chip's actual sysfs
parent (`1-0020`), MCP identity, effective device-tree clock and IRQ/GPIO routing.
It refuses an existing result path before touching pins. The submitted chip
requires `--hardware-profile flex-v3`, the intended engine, and explicit
`--pin-mapping` / `--writable-mask` arguments, as in the complete command below.
The CLI's historical default is `legacy-v1`; omitting the profile does not select
this submission. All Pico UIO outputs remain disabled. The profile, map and
permissions must match the board-side controller and actual shuttle image;
do not infer them from an old project title. After acquiring the
MCP output-only and event lines it first requests the board description and
validates the hardware profile and engine, then prepares the bridge and sends ARM.
A mismatched description is rejected before ARM. It checks the exact 64-word program hash,
SDK revision, declared board identity, hardware profile, engine, clock readback
and clean running state. Candidate status bits are decoded separately from the
original profile; ACK/readback bits are excluded from clean-running checks.
The hash is independently bound to the compiler by `test_host.py`.

The host records CLOCK_MONOTONIC **before** transmitting ARM. GPIO27 may assert
only before that timestamp plus20ms. The kernel checks this absolute deadline
immediately before asserting the GPIO, so a process paused after a userspace
check cannot trigger late. A slow USB response invalidates the fixture rather
than becoming a driver failure. This does not promise bounded subsequent IRQ
thread or I2C scheduling.

The board runs `ContinuousLoader` and its JSON server from
[continuous.py](../../demo/asic-bringup/continuous.py). It switches to20MHz PWM
under reset, loads while the clock runs, and starts only on ARM. After replying,
it locally samples P2 until it observes a rise or reaches50ms. FINISH returns
that latched observation, even if USB collection occurs after the52.416ms ASIC
watchdog. It reports later status separately without inventing the cause of a
fault. FINISH resets the ASIC and releases the controller. The host also records
real kernel GPIO events during a bounded250ms window. A locally sampled P2 rise
is not a measured proof of which physical INTFB bit received it; that needs a
logic trace of the actual bus and P2.

The immutable expected program receipt is [program.json](program.json), SHA256
`fee215578348fae1cc5ee0c1db98191991fe86dcd283ac923ccabd2405106e04`
over unsigned16-bit words in big-endian byte order. It is the existing64-word
MCP late-event recipe; no production RTL or firmware opcode was changed.

## Future deployment

Use the **complete fixed MCP driver** (the fix ending at upstream commit
`884af72c90016cfccd5717439c86b48702cbf184`) or a reviewed later kernel containing
both fixes. The historical intermediate `race_fix` deliberately leaves a mutex
locked and can hang GPIO descriptor release. Do not use this physical runner's
normal teardown to test that broken version; the preserved isolated QEMU
experiment has different shutdown handling.

Build the module against the **exact running Pi kernel's headers**, not against
our QEMU kernel artifacts:

```sh
make -C /lib/modules/"$(uname -r)"/build M="$PWD/experiments/linux_host_bridge" modules
dtc -@ -I dts -O dtb -o tt-linux-bridge.dtbo experiments/linux_host_bridge/tt-linux-bridge-overlay.dts
```

The kernel must have native BCM2835 I2C, BCM2711 GPIO, MCP23S08 I2C/core,
GPIO character-device ABI v1, regmap-I2C, device tree and modules enabled.
The host also requires Linux 5.7 or newer and checks this before opening any
device. The [GPIO v1 event API](https://docs.kernel.org/userspace-api/gpio/gpio-lineevent-data-read.html)
uses `CLOCK_MONOTONIC` starting with 5.7; earlier kernels timestamp events with
`CLOCK_REALTIME`, which cannot be compared with this fixture's monotonic lease.
The receipt records the kernel release and expected clock convention. A custom
kernel with altered timestamp behavior needs separate review.
`bridge_remove` handles the upstream6.11 change to a void platform remove
callback; the execution evidence below is still only for the preserved5.13
kernel. Compilation against arbitrary installed Pi OS releases is untested.
Install the overlay through the target distribution's documented boot-overlay
configuration, avoiding another MCP23017 overlay for address0x20. Load the
matching MCP driver and this module, check `/dev/tt-linux-bridge`, and identify
the MCP gpiochip. We have not altered any boot configuration in this task.

On the RP2350, follow the complete
[continuous controller example](../../demo/asic-bringup/CONTINUOUS.md#prepare-before-connecting-the-linux-fixture).
Copy all seven modules together: `startup.py`, `loader.py`, `flex_host.py`,
`routing_host.py`, `continuous.py`, `clock_profiles.py` and `mcp_trigger_image.py`. The example names
their repository locations and establishes the actual board/project, matching
`hardware_profile="flex-v3"` and `design_profile="flex-v3"`, engine 0,
`pin_mapping=(2, 0, 1, 3)` and `writable_mask=4`. The controller performs the
20 MHz PWM handover under reset; configure/read back routes and replace the
complete 64-word image **after** construction. Check its requested-image digest,
then run the JSON server on a dedicated raw USB serial channel. There is no
placeholder project number that is safe to guess before the shuttle manifest.
Imports and constructor setup are not a substitute for measuring the real clock
or checking the electrical interface.

Run on the future Pi, substituting its actual ports and the same declared board
identity as the RP controller:

```sh
python3 experiments/linux_host_bridge/host.py \
  --serial /dev/ttyACM0 --gpiochip /dev/gpiochipN \
  --board-identity 'actual reviewed board and shuttle identity' \
  --hardware-profile flex-v3 --engine 0 \
  --pin-mapping 2,0,1,3 --writable-mask 4 \
  --result trial-01.json
```

The app needs access to the serial device, GPIO chip and root-only bridge.
No terminal/REPL may compete for that serial channel. Make one attempt per new
board-controller instance. A valid fixture with zero observed notifications is
retained as an outcome; an invalid timing/configuration attempt is recorded
separately. A250ms observation window does not establish a universal interrupt
latency bound. A later watchdog-driven falling edge may cause further parent
interrupt service, even though the GPIO event request is rising-only.
The v1 event buffer holds 16 events and silently drops new events on overflow.
`rising_notifications` is the observed count, not proof that every physical
edge was delivered; this interface cannot establish overflow freedom.

## Reproducible digital checks

From the repository root, using the previously built local runtime and its
preserved kernel volume (no SSH, network or hardware access):

```sh
docker run --rm --network none -v "$PWD:/repo" -v protocol-linux-integration-20261004:/kernel-work:ro -w /repo protocol-linux-integration:20261004 python experiments/linux_host_bridge/verify.py --out build/linux-host-bridge-new
```

`verify.py` copies sources into a new output directory, builds the module,
checks the Python ioctl layouts against compiled Linux C headers, compiles the
real pinned Pi4 base device tree, applies our overlay, and inspects resolved
controller pinmux, both shared IRQs and GPIO polarity/bias configuration. It
also executes host transcript/preflight controls. It never reuses a preexisting
output directory. Kernel includes, source files, commands and binary hashes
are recorded in `report.json`. Upstream base-DT warnings are preserved in their
own logs; the fixture overlay compiles without warnings.

The [separate kernel test](../linux_host_kernel_test/README.md) executes this
unchanged module's real ioctl/interrupt code inside QEMU using modeled GPIOs.
That test covers late/stale/duplicate leases and source release. It is stronger
than the host transcript tests but does not emulate BCM2711 registers or boot a
Pi. The complete-driver I2C/ASIC test remains a separate experiment. These
pieces deliberately retain their individual boundaries rather than claiming a
single physical setup has run.

## Migration evidence

The host transport tests exercise both candidate engines, profile/engine
mismatch rejection before ARM, deadlines, late fault reporting and unchanged
GPIO/bridge ABI sizes. The arrays of 64 entries in the Linux GPIO ABI are **not**
ASIC program capacity and remain unchanged. The 64-word expected program hash
also remains unchanged; each candidate engine now has 128 words available.
Run `python3 -m unittest experiments.linux_host_bridge.test_host -v`.
The board's independent public-pin tests are in
`experiments/asic_board_loader` and `experiments/continuous_board`. This is still
a simulated SDK transport and host transcript test, not a physical Pi or Pico run.

## Configurable routing declarations

The complete command above declares `flex-v3`, engine 0, map `2,0,1,3` and
mask `4`. A different physical map must be changed consistently in wiring,
board controller and Linux command. Invalid/missing maps and ownership are
rejected before opening the serial/GPIO devices. All three board identity receipts must contain the same
map and mask, and P2 must have output permission. A map mismatch prevents ARM;
a mismatch in the final receipt invalidates the trial. The board controller
must first configure the stopped engine and read back its routes. The GPIO
character-device ABI, output-only MCP pin reservations, deadline and 64-word
firmware identity are unchanged. Wiring declarations do not detect the silicon.

## Explicit 40 MHz controller

The command above still selects the default 20 MHz / 50 ms controller timing.
Add `--clock-profile experimental-40mhz-v1` only when the board controller was
explicitly constructed with that same clock profile and the current Buscraft
circuit is selected. The existing profile name is retained for compatibility;
it does not detect chip capabilities. See the
[current hardware contract](../../docs/current-hardware.md).
Keep the repository directory layout on the Linux host. The host script reads
`clock_profiles.py` and `hardware_identity.py` from `demo/asic-bringup/`.

The explicit controller profile uses 40 MHz / **24 ms**. The host validates the
clock-profile name, integer frequency and integer active deadline on description,
ARM and FINISH; its ARM request includes the complete tuple. The expected
64-word signal-driven MCP firmware digest and the native I2C settings remain
unchanged. Timed peer firmware must be rebuilt for the selected project clock.

The kernel's **20 ms trigger-submission lease is unchanged**. It does not bound
later interrupt-thread or I2C latency. A successful trigger followed by P2 at
24 ms or later is an invalid fixture, as is a missing P2 event; neither is
classified as a driver failure. A timely locally latched event can still be
collected after the 26.208 ms firmware watchdog, with later status reported
separately. The 250 ms GPIO observation window remains unchanged.

See the [40 MHz adoption contract](../../docs/clock-profile-40mhz-adoption.md)
for evidence boundaries and reproducible unit controls. These software checks
do not establish physical RP2040, USB, IRQ, or I2C response times.
