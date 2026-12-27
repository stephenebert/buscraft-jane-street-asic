# How far does the CAN ACK move when the peer drifts?

**When the peer’s bit period was 1% longer or shorter, Buscraft used
the correct byte but missed the peer’s ACK midpoint.** The digital peer
won arbitration at the first identifier bit. Buscraft acknowledged too early for the
slower peer and too late for the faster one. A fresh request still
returned the correct `555#33` in both cases.

This follow-up to page 8 uses the [SocketCAN images](../../results/build7/socketcan/fixture/)
and a subset of the [recorded inputs](../../results/build7/socketcan/rtl/session.json).
It runs the four engines on unmodified functional RTL at 50 MHz. All
periods below describe **only the competing peer frame**. Buscraft
keeps its 8 µs bit period throughout.

## What changed at the pins?

In this sweep the peer starts 3 ns after the local start edge to keep
peer transitions off clock edges. Positive offsets mean **longer** bits.
The ACK interval is the time TXD spent low relative to the peer’s ACK
slot start. Negative times fall in the preceding CRC delimiter. A release
later than one peer bit falls in the following ACK delimiter.

| Peer period offset | Peer bit | ACK on to off (µs) | Low at midpoint? | Automatic retry | Fresh reply |
|---|---:|---:|---|---|---|
| −1.25% | 7.900 µs | none | no | 37 | 37 |
| −1% | 7.920 µs | 4.437 to 10.477 | no | 37 | 33 |
| −0.5% | 7.960 µs | 2.757 to 8.797 | yes | 37 | 33 |
| −0.25% | 7.980 µs | 1.837 to 7.877 | yes | 37 | 33 |
| 0 | 8.000 µs | 0.917 to 6.957 | yes | 37 | 33 |
| +0.25% | 8.020 µs | 0.157 to 6.197 | yes | 37 | 33 |
| +0.5% | 8.040 µs | −0.763 to 5.277 | yes | 37 | 33 |
| +1% | 8.080 µs | −2.603 to 3.437 | no | 37 | 33 |
| +1.25% | 8.100 µs | none | no | 0D, bad CRC | untested |

All reply bytes are hexadecimal, with ID `555`. In the [period sweep](summary.csv),
the ACK stayed inside its slot at every sampled offset through ±0.25%.
At ±0.5% it crossed a delimiter, even though the midpoint was dominant.
In a separate test at equal bit rates, delaying just the peer launch by
1.003 µs moved the ACK onset 0.563 µs ahead of the slot. At 3.003 µs
of launch lag the midpoint was recessive.

The [sampler](../build7/can_transceiver/firmware.py) waits for a start
edge and then advances with fixed instruction delays. For every case
where all 42 unstuffed bits matched, all 42 public strobe edges occurred
at the same times relative to the local start as in the aligned run.
The strobe timing did not track the peer’s later edges. The transmitter
polls for an ACK request, so the pulse timing also depends on when it polls.

## Why did the automatic retry fail?

At −1.25% and −1.5%, the strobed bits differed from the sent bits.
The node kept its old reply.
At +1.25% and +1.5%, 40 and 34 data strobes respectively preceded a
19.54 µs abort strobe. Buscraft then retried with invalid CRCs, with
remainders `3577` and `200D`.

A single incorrect stuff bit reproduced each bad retry at **nominal
rate**. Each control flips just one bit of the otherwise valid `155#96`
frame, counting the start bit as position 0. None drew an ACK.

| Stuff bit flipped | Data strobes before abort | Retry byte | Retry CRC | CRC remainder |
|---|---:|---|---|---|
| None | 42, no abort | 37 | 1ED7 | 0000 |
| 17, header | 17 | BF | 7FFF | 373C |
| 35, CRC sequence | 34 | 00 | 1B9E | 200D |
| 42, CRC sequence | 40 | 0D | 67B5 | 3577 |

The [sampler](../build7/can_transceiver/firmware.py#L97-L99) sends a
long strobe on abort. The [CRC engine](../../examples/build7/buses/can_ack.py#L153-L157)
detects its width and restarts. The [application](../build7/can_arbitration/firmware.py#L181-L190)
counts 15 CRC strobes without checking their width. After a short frame,
it can consume strobes from the retry before starting its next header.
For the two CRC-sequence aborts, the complete 23-bit retry payload and
CRC equal the nominal tail shifted right by the number of missing data
strobes, eight and two respectively. The checker verifies both shifts.
These controls expose a firmware recovery limit outside the original
SocketCAN test, which injected a CRC error into an otherwise complete frame.

A separate scratch diagnostic checked this interpretation. Adding a
long-strobe check only in the application's receive CRC loop restored
`555#37` for both CRC-sequence flips and both positive offsets above.
The header flip still failed. The 27 recorded runs all use the original
222-word application. The diagnostic changed no submitted files.

## What was tested?

1. Each run starts from reset. The [existing bench](../build7/can_transceiver/can_tb.sv)
   uploads the four programs through the loader. TXD and the peer drive
   resolve dominant low. RXD sees the result 80 ns later.
2. A nominal `223#92` seeds a pending reply of `555#37` (92 XOR A5).
   The [scripted peer](traffic.vh) then sends `155#96` against a local
   request. This frame has 45 wire bits through CRC, including three
   stuff bits. The peer's ACK slot starts 46 peer bit periods after its
   launch. The checker tests the ideal bus at the slot midpoint and
   separately checks containment of the entire TXD pulse.
3. A nominal-rate receiver acknowledges only an exact automatic
   `555#37` retry. After that ACK, a new request reveals whether the
   peer changed the published byte to `33` (96 XOR A5). For malformed
   retries the test ends without an ACK or new request. In the CRC
   control, flipping just the last peer CRC bit at nominal rate suppresses
   the node ACK and leaves both replies at `37`.

This is a scripted timing stress test. The peer applies no resynchronization
or CAN error response and makes no retransmission of its own. The midpoint
is a chosen observation, and full containment is a stricter fixture check.
These discrete results establish neither a tolerance range nor CAN compliance.
No Linux guest, delayed gates, physical transceiver or silicon was used.

## What matched on functional gates?

The [functional netlist captures](gates.zip) cover the aligned case,
+1.25% and the nominal-rate flip at position 42. The request, peer,
TXD, RXD and direction histories match RTL byte for byte in all three
cases, including both invalid `555#0D` retries. The additional UIO1
strobes rose one 50 MHz clock (20 ns) earlier on gates with the same
widths and UIO2 values. The checker verifies this difference explicitly.
At 80 ns the local start reaches RXD exactly on a clock edge. In separate
scratch runs at 79 and 81 ns, gate and RTL strobes agreed at each delay.
The nominal-rate flip at position 42 still produced the same malformed
retry in all four runs. The saved captures use the original 80 ns.

## Recheck or rerun

From the repository root, run the first command with Python 3.11+ to
check the saved data. For the 27 RTL runs, put Icarus Verilog (`iverilog`
and `vvp`, tested with 14.0 devel) on PATH and run the second command.
The optional third command runs the three gate cases with the original
physical release ZIP.

```sh
python3 -B experiments/can-drift/run.py
python3 -B experiments/can-drift/run.py --out "$(mktemp -d)/can"
python3 -B experiments/can-drift/run.py --out "$(mktemp -d)/gates" --physical /path/to/Buscraft-physical.zip
```

The [runner](run.py) checks the four compiled images and the saved
loader setup against the [SocketCAN lock](../build7/socketcan/lock.json).
The [checker](check.py) reads [both CSVs per case](captures.zip),
reconstructs RXD from both drives, verifies directions and frame edges,
removes stuff bits, divides by the CRC polynomial, and compares the
UIO1 strobes and UIO2 data to the peer frame. For a stuff-bit control
it checks six equal bits on the wire, then reverses the injected error in
a copy to identify the original frame. Fresh runs compare each CSV byte
for byte with its own model’s saved capture. Reproducing a malformed retry
counts as a matching recording.
