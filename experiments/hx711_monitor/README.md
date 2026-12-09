# Catch a wrong HX711 reading while Linux is reading it

Linux reads A, A, B, B, A from a two-channel HX711. Engine 0 plays the sensor.
Engine 1 listens to the same clock and data wires. Its firmware knows the two
test words, counts the clocks that select the next channel, and compares all
24 bits of the next conversion. A mismatch pulses a spare output while the
read is still in progress. Linux uses its usual driver and receives the
sensor's unmodified reply.

In four fresh QEMU boots against the released 8×4 RTL, we ran the correct
sensor and a sensor that always returned A, each with the monitor stopped and
running. All five application reads succeeded in each boot. The correct sensor
produced zero alarms. With stale data the monitor emitted three pulses of
4.825 µs each. The driver uses seven conversions to deliver five application
readings because it discards a conversion when switching channels.

| Wire frame | Application read | Channel on the wire | Disposition | Alarm with stale sensor |
| --- | --- | --- | --- | --- |
| 1 | 1, A | A | returned | quiet |
| 2 | 2, A | A | returned | quiet |
| 3 | 3, B | A | discarded | quiet |
| 4 | 3, B | B | returned | pulse |
| 5 | 4, B | B | returned | pulse |
| 6 | 5, A | B | discarded | pulse |
| 7 | 5, A | A | returned | quiet |

The two B reads returned A's application code, 9,581,654, in place of
6,407,047. Within each pair of boots the complete clock/data CSV and all
568 timestamped GPIO exchanges matched byte for byte with the monitor on
and off. After aligning the start of capture, the same signals also matched
the [original routed Linux recordings](../hx711_linux/README.md#recheck-the-routed-experiment).
The fixture checks the full pin drive mask during acquisition. Only engine
0 can drive the sensor data on UIO1. Engine 1 can drive only the alarm on
UIO4. UIO0 is the reader's clock. Both engines are configured before the
first frame. No controller intervention is needed during the reads.

## What the monitor recognizes

The [72-word program](firmware.py) uses the preceding frame's 25 or 26
pulses to select its A/128 or B/32 expectation. Its defaults are raw words
`0x123456` and `0xe1c387`. Arm it before the initial A/128 conversion.
It compares bytes as they arrive, remembers any mismatch, and pulses the
alarm after the 24th falling edge. A 27th pulse selects the unsupported A/64
gain and produces a distinct held alarm. This is a checker for a controlled
stimulus with known channel values. An arbitrary sensor reading by itself
does not identify its channel.

We also replayed the driver's clock sequence against both the RTL and the exact
released routed netlist. The five fixtures used correct data, stale B, a low
bit flipped on A, and single middle-byte or high-byte flips on B. For each
fixture and monitor setting, clock/data, GPIO and alarm traces matched across
the two implementations. A separate core test changed each of the 24 bit
positions individually on both channels with two different A/B word pairs.
All 96 single-bit corruptions produced an alarm.

The four live boots used full conversion delays and 2.5 µs clock halves with
the verified kernel and GPIO module. The separate routed replay kept those
clock halves and shortened the conversion waits. An initial short-wait
fixture disagreed with the released busy response at GPIO request 4. The
corrected fixture checks both busy polls and all nominal and stale responses
against the original recording. Routed simulation used functional cell
models without SDF. These results cover the modeled digital bus.

## Recheck the captures

From the repository root, use Python 3.11 or later. The archive contains the
Linux console, firmware images and raw GPIO, bus and alarm traces for the
four boots, plus the matched RTL and routed replays. These recordings predate
the end-of-capture marker. The `--archived` option checks every file against
the bundled archive pinned by SHA-256 before decoding the traces and checking
the firmware images against their source.

```sh
capture=$(mktemp -d)
python3 -m zipfile -e experiments/hx711_monitor/recordings.zip "$capture"
(cd "$capture" && shasum -a 256 -c SHA256SUMS)
python3 -B experiments/hx711_monitor/check_linux.py --archived "$capture/linux"
python3 -B experiments/hx711_monitor/check_replays.py --archived "$capture/rtl" "$capture/routed"
```

## Run new simulations

The [Linux instructions](linux/README.md) rebuild the simulator and initramfs
and run all four boots using the pinned kernel and module. Even when the alarm
stays low, the simulator writes an `end` row after the final frame. The verifier
checks its timestamp against the last GPIO exchange. For the shorter
replay below, follow the [November 20 layout setup](../hx711_linux/README.md#rebuild-the-november-20-layout-and-boot-linux)
through the layout audit. Run these commands from the repository root with
Icarus Verilog and `vvp` on your path and fresh output directories. The first
two lines use the setup's default paths. If you built elsewhere, use your
PDK tools directory for `assets` and the directory containing `audit.json`
for `attempt`.

```sh
assets="$PWD/build/layout-tools"
attempt="$PWD/build/layout-hx711-nov20"
python3 -B -m unittest experiments.hx711_monitor.test_firmware
python3 -B experiments/hx711_monitor/replay.py build/hx711-observer-rtl --short-conversions
python3 -B experiments/hx711_monitor/replay.py build/hx711-observer-routed --short-conversions \
  --layout "$attempt" \
  --models "$assets/official-pdk/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog"
python3 -B experiments/hx711_monitor/check_replays.py build/hx711-observer-rtl build/hx711-observer-routed
```

The hardware and Linux reference are from the verified 8×4 review commit
`bd29a037c93f27df2a7130fcbe540de369356ac4`. The monitor is a separate
firmware experiment on that design.
