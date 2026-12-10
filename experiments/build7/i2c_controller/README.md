# Buscraft as an I²C controller

A single 50 MHz engine drives UIO0 (SDA) and UIO1 (SCL) using the
`flex-quad-wide-v1` profile. The first two images come directly from
`i2c_write_program` and `i2c_read_program`. The third uses the same production
assembler, START and transmit helpers. It writes a register pointer, issues
repeated START, then reads three bytes and stores them in shared words 0–2.
Only after STOP does the host retrieve the bytes via RX snapshots and RESUME.

A simulated open-drain register peripheral at seven-bit address `48` responds
to the bits it receives. Its pointer starts at zero, accepts a write and
increments on each returned byte. It waits for the controller's ACK or NACK.
In the alternate case only the register contents change. The 135-word image
stays identical. Each trial checks profile `0701`, route `BA98` and every
uploaded word via acknowledged public reads before one START command.

## Captured transactions

The table uses hexadecimal wire bytes including the direction bit. A and N
denote the ninth bit (ACK or NACK). Sr marks repeated START. Times run from
the first START to STOP, or to the fault when there was no STOP.

| Trial | Words | Wire bytes and responses | µs | Outcome |
| --- | ---: | --- | ---: | --- |
| write | 50 | 90 A 12 A | 197.740 | STOP, pause |
| read | 47 | 91 A 96 N | 197.680 | STOP, RX 96 |
| combined | 135 | 90 A 12 A Sr 91 A 69 A A3 A 5C N | 578.680 | STOP, all three bytes read back |
| stretched | 135 | Same as combined | 589.480 | Same bytes after target held SCL low |
| alternate | 135 | 90 A 12 A Sr 91 A 00 A FF A 87 N | 578.680 | STOP, all three changed bytes read back |
| nack_address | 47 | 91 N | 96.320 | Fault and release without STOP |
| nack_data | 50 | 90 A 12 N | 187.620 | Fault and release without STOP |
| nack_restart | 135 | 90 A 12 A Sr 91 N | 304.620 | STOP, then fault 5.020 µs later |

The two stock generators branch to TRAP on a missing target ACK while SCL
is high. Both wires are already released. **Neither stock error path makes
a STOP edge.** The initial combined prototype inherited this behavior.
The recorded combined image instead lowers SCL, pulls SDA low, raises SCL
and releases SDA before trapping. The controller's normal final read NACK
is intentional and leads to STOP and successful completion.

With a 250-clock phase delay, the shortest observed rising-edge interval
was 10.120 µs (98.81 kHz). Ordinary SCL low and high phases measured
5.040–5.480 µs and 5.080–5.100 µs. The minimum observed SDA setup to SCL
rise was 4.637 µs. On the first returned data bit in the stretched trial,
the target held SCL low for 10.843 µs after the controller let go. The
total low phase was 15.903 µs. The watchdog budget is 65,536 clocks,
including waits and host pauses. These are digital functional simulations
with ideal pull-ups, no SDF and no board measurements. They exercise one
controller, a fixed address and bounded transfers. They do not test
arbitration, bus recovery, analog margins or full I²C compliance.

## Sampling-edge diagnostic

In the eight main trials the peer updates SDA 403 ns after SCL falls.
Every recorded pin and loader row matches byte for byte between RTL and
the frozen hosted functional netlist. An earlier fixture changed SDA
exactly on a rising core clock. The [phase captures](../../../results/build7/i2c_controller/phase/)
retain that boundary alongside the opposite off-edge observation.

| Peer response | RTL repeated START (ns) | Gate repeated START (ns) | Maximum time difference |
| ---: | ---: | ---: | ---: |
| 397 ns | 198270 | 198270 | 0 ns |
| 400 ns | 198290 | 198270 | 20 ns |
| 403 ns | 198290 | 198290 | 0 ns |

The 400 ns input coincides with a sampling edge. In Icarus 14.0 devel
(`s20260301-474-g5591c2dde-dirty`), 49 recorded rows differ by one core
cycle beginning on the SCL rise before repeated START. This is consistent
with a simulation scheduling race. The wire states
in order, decoded data, STOP at 578790 ns and all loader responses agree.
The coincident result may depend on simulator scheduling. It provides
no physical setup or hold guarantee.

## Replay

Run from the root of [`buscraft-review-50mhz-r2`](../../../docs/current-release.md#check-the-tagged-checkout). The first command needs only Python 3.11+
and the saved [captures and record](../../../results/build7/i2c_controller/).
The next commands regenerate both models in a new directory with Icarus
Verilog and the original physical package provided locally.

```sh
python3 -B -m experiments.build7.i2c_controller.check
python3 -B -m experiments.build7.i2c_controller.run --physical Buscraft-physical.zip --out build/i2c-replay
python3 -B -m experiments.build7.i2c_controller.check --results build/i2c-replay
```

The runner verifies the frozen input hashes through the blind-test
helpers. It compares both raw model captures before retaining a single
copy for each main case. The phase probe additionally retains each model
at 397 and 400 ns. Offline replay reassembles each image, decodes existing
captures and compares hashes and observations to the saved record. A fresh
run is needed to repeat the model comparison.

In each pin CSV, `ns` is decimal time from the return of the loader START
command. The remaining fields are hexadecimal. `drive` is the target's
low mask, `host` its complement, `pads` the resolved bus, `oe` the chip's
low mask and `status` the upper three UO bits. The fixture rejects any
enabled high driver. The loader CSV records the acknowledged UO byte for
each status and RX nibble read. The independent decoder checks ownership,
START, repeated START, STOP, clock phases, bits, ACKs, status and RX. Its
28 corruption checks change address bits, shorten clock highs, fake ACK
ownership, change readback, remove stretching or erase the abort STOP.
