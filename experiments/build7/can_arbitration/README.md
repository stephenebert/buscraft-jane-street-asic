# Losing CAN arbitration and retrying

Buscraft started a one-byte Classical CAN data frame at **125 kbit/s**. On the
last identifier bit it released the bus for a one and read back a zero. It
yielded to the lower ID, checked the winning frame, acknowledged it and retried
its original byte. The *next* send request used the byte learned from the
winner. Four firmware programs did this on the final 50 MHz design.

The [receipt and captures](../../../results/build7/can_arbitration/) cover two
13-frame histories on RTL and the unmodified hosted functional netlist. Each
row below follows the same firmware through a single uninterrupted history.
Hexadecimal data in the last two columns came from independent pin decoding.

| Frame | What happened | Primary | Changed peer |
|---|---|---|---|
| 1 | Receive and ACK ID 223 | 11 | AB |
| 2 | Lose to 155 at ID bit 1, ACK winner | A1 | 33 |
| 3 | Retry original pending byte, peer ACKs | B4 | 0E |
| 4 | Lose to 554 at ID bit 11, ACK winner | 5A | DC |
| 5 | Retry byte derived from frame 2 | 04 | 96 |
| 6 | Reject 258 with incorrect CRC, no ACK | C7 | C7 |
| 7 | Beat 755 at ID bit 2, send byte derived from frame 4 | FF | 79 |
| 8–9 | Peer withholds ACK, node retries, peer ACKs | FF | 79 |
| 10 | Lose to 455 at ID bit 3, reject bad CRC | 20 | 20 |
| 11 | Retry the pending byte | FF | 79 |
| 12–13 | Accept 123 and send the resulting byte | CD → 68 | 08 → AD |

Bits are numbered from the most significant ID bit, starting at one. The peer
changed four input bytes and their CRCs and stuff bits. The program images
stayed identical. In each history all 381 records of the request, peer drive
and output enables agreed exactly between RTL and functional gates. Some
auxiliary pin transitions shifted by one 20 ns clock at coincident input and
clock edges. This affected 564 of 4,539 settled records in the primary
history and 560 of 4,505 in the changed history. All values stayed the same.
A settled record is the last observed pin state at a given simulation timestamp.

## What runs on the chip

| Engine | Words of 512 | Work |
|---|---:|---|
| 0 | 288 | Sample every 400 clocks, de-stuff, check the one-byte header and inhibit self-ACK |
| 1 | 140 | Check received CRC-15 over the 42 unstuffed bits, including the transmitted CRC |
| 2 | 159 | Send fixed ID 555, read the bus during arbitration, stuff data and CRC, sample ACK and retry |
| 3 | 222 | Derive the next byte and its CRC from the received bits and preserve the pending transaction |

The receive path adapts the [earlier CAN receiver](../../../examples/build7/buses/can_ack.py).
Engine 3 computes the next reply as the last accepted peer byte XOR A5.
For this fixed header, CRC-15 is an affine function of the eight input bits.
Firmware accumulates each set bit's contribution into three shared SRAM words
holding the reply and its CRC. It snapshots these words when a new transmission
begins, before arbitration. Separate pending and published values let a retry
preserve the original payload even when the winner supplied a new byte.

The [fixture](can_tb.sv) ties UIO0 (ACK and receive) and UIO5 (transmit and
readback) to a single ideal dominant-low line with a peer and a pull-up.
UIO1–4 carry the receive strobe, bit, CRC status and feedback. UIO6 streams the
outgoing tail. UIO7 requests a fresh send. On a race the peer aligns its start
to the node's start edge, reads the resolved bus and yields if it loses. It
de-stuffs and checks the actual transmission before ACK. No loader commands
or resets occur during capture.

The [decoder](check.py) reconstructs the bus from the external drives,
locates starts after idle, checks stuffing and polynomial divisibility,
records each side's contribution and verifies the pending byte, ACK owner,
trailer and retry sequence. Two altered captures must fail each time. One
drops a valid ACK. The other adds a prohibited node drive after a loss,
hidden electrically by the winner already driving low.

## Timing on the routed design

The primary history passed all 13 frames in each of three propagation
simulations. The largest deviation of a transmit edge from the 8 µs bit grid
relative to that frame's start was 0.150 ns at fast, 0.230 ns at typical and
0.360 ns at slow. The four node ACKs per run began 0.340–0.395 µs into the
slot and ended 7.660–7.716 µs into it. These figures describe the observed
digital pin events with an ideal peer. They do not bound oscillator tolerance
or physical bus delays.

The [registered reconstruction](../census/views.py) checks the hosted SDF
files against the registered route after normalizing only the date. It then
recreates the simulator-specific netlist, SRAM and delay views by hash.
Each file includes 62,854 interconnect arcs and 87,969 cell paths.
I count [cell delays only](../../timing-runs/) for this replay. Icarus omits
timing checks. Its 3,044 unsupported sections per corner and the separate
266 checks removed per SRAM instance limit this study to propagation delays.

## Scope

This is a firmware demonstration of selected behavior from the
[Bosch CAN 2.0 specification, Part A](https://www.staffannilsson.eu/developer/can2spec.pdf).
It uses standard 11-bit data frames, DLC 1, a fixed local identifier and
prepared peer inputs. New send requests arrive only on an idle bus. The
retry policy waits for 22 sampled recessive bits. The peer is synchronous,
with no oscillator drift, cable model or analog transceiver. The deliberate
CRC errors are silently discarded. Error flags, fault confinement, complete
malformed-frame recovery, resynchronization, extended IDs and CAN FD are
outside this test. All four engines and eight bidirectional pads are in use.

## Reproduce

From the repository root, the saved captures require only Python 3.

```sh
python3 -m experiments.build7.can_arbitration.check
```

For fresh simulations, set `B7_PHYSICAL` to the original
`Buscraft-physical.zip` and use an Icarus build with interconnect support.
The collection step verifies the assembled images and stimulus against each
run. It also checks the CRC contribution constants for all 256 input bytes
on the host, separately from the simulated frames. It writes a new results
folder in the temporary directory.

```sh
work=$(mktemp -d)
python3 -m experiments.build7.can_arbitration.run --out "$work/primary"
python3 -m experiments.build7.can_arbitration.run --out "$work/alternate" --alternate --modes rtl gates
python3 -m experiments.build7.can_arbitration.collect "$work/primary" "$work/alternate" "$work/results"
python3 -m experiments.build7.can_arbitration.check --results "$work/results"
```
