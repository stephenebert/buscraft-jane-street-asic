# CAN with separate TXD and RXD pins

**Can the node tell that another transmitter won?** Buscraft and a peer
started together at 125 kbit/s. Buscraft sent a recessive first identifier
bit but read a dominant one on RXD. It yielded, checked the winner's CRC,
acknowledged on TXD and retried its original byte.

Changing just one public routing setting made the transmit engine read its
own TXD instead. It missed the loss and drove low for the entire next bit
(8 µs). The peer was already driving low, so the fault was invisible on the
resolved bus. The first difference on TXD occurred at 648.270 µs on both
RTL and the unmodified hosted gate netlist. The control ends after that race.

## Pin model and results

The [earlier test](../can_arbitration/) tied two pads together. Throughout
this capture **UIO0 is input-only RXD** and **UIO5 alone drives TXD**,
actively high or low for data and ACK. The digital fixture resolves the peer and node with dominant
zero, then presents that result to RXD after an assumed 80 ns. The peer
starts on the node's start edge during contention and checks incoming stuffing
and CRC before acknowledging.

Four firmware images use **289, 140, 178 and 222 words** on the final
50 MHz design. The sampler requests an ACK through shared SRAM word 257.
The transmit engine services it even while awaiting a retry. Its normal route
is `076D`. The control uses `576D`, changing only its readback pin. The same
four images ran in both histories and the control. The loader stayed idle
during traffic.

| Observation per 13-frame history | Result |
|---|---|
| Arbitration with local ID 555 | Node lost at ID bits 1, 11 and 3 and won at bit 2, MSB first |
| Faults | Both invalid CRCs went unacknowledged. The node never acknowledged its own frame |
| Four automatic retries | Three followed arbitration losses and one followed a withheld peer ACK |
| Four accepted peer bytes | 11, A1, 5A, CD changed to AB, 33, DC, 08 |
| Corresponding node bytes | B4, 04, FF, 68 changed to 0E, 96, 79, AD |

The table shows identifiers and data bytes in hexadecimal. A new send
uses the last accepted byte XOR A5. A retry preserves its pending byte.
Each functional RTL/gate pair produced byte-identical captures, including
all 352 RXD transitions per full history. The [receipt](../../../results/build7/can_transceiver/receipt.json)
records each run's digest and keeps one CSV per identical pair. The checker
decodes RXD and independently checks both transmitters, feedback delay and
pin directions. It must reject four edited traces per full history. These
edits are separate from the simulated routing control.

The primary history also passed **13 of 13 frames at each of three delay
corners**. Across fast, typical and slow, the node asserted ACK 0.392–0.920 µs
into the 8 µs slot and released it by 6.960 µs. In each run every RXD edge
matched the digital feedback model. The [registered SDF reconstruction](../census/views.py)
models propagation. Icarus skips 3,044 timing-check sections per corner and
the model adaptation strips 266 checks per SRAM instance. The alternate
history and the deliberately wrong route ran on RTL and functional gates only.

The fixed-ID, one-byte test uses all four engines and eight bidirectional
pads. It omits clock drift, resynchronization, error flags and fault
confinement. New requests arrive on idle. This is a digital simulation,
without a physical transceiver, differential cable model or bench measurement.

## Reproduce

Replay the saved captures from the repository root with Python 3 alone.

```sh
python3 -B -m experiments.build7.can_transceiver.check
```

For a new simulation set `B7_PHYSICAL` to the original `Buscraft-physical.zip`
and use Icarus with interconnect support.

```sh
work=$(mktemp -d)
python3 -B -m experiments.build7.can_transceiver.run --out "$work/main"
python3 -B -m experiments.build7.can_transceiver.run --out "$work/alt" --alternate --modes rtl gates
python3 -B -m experiments.build7.can_transceiver.collect "$work/main" "$work/alt" "$work/results"
python3 -B -m experiments.build7.can_transceiver.check --results "$work/results"
```
