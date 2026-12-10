# What reached Linux when two CAN transmitters started together?

Linux sent 12 messages and received 11 replies. The missing reply was
intentional. I damaged one request after it left Linux, then checked which
byte Buscraft used for its next reply.

| Event | Observed at the pins and at the client |
|---|---|
| Seed, then corrupt a request | The node acknowledged 223#92 and withheld ACK on 258#FC. The first reply was 555#37, since 92 XOR A5 is 37. Accepting FC would have produced 59. |
| Ten simultaneous starts | Buscraft lost five and won five. On each loss it acknowledged the winner and retried its previously pending byte. On each win the simulated adapter retried the queued Linux frame. Neither side needed a second application send. |
| Reject the final reply at the adapter | The wire frame was valid. I flipped the last CRC bit in the receiving adapter, which withheld ACK and discarded its copy. Buscraft sent 555#5F again. Linux reported it once. |

Identifiers and payloads above are hexadecimal. All **24 wire frames** in
each run used standard 11-bit identifiers, one data byte and 125 kbit/s.
The two [functional runs](../../../results/build7/socketcan/receipt.json)
produced identical pin logs, including all 712 RXD transitions. Each guest
completed 13 quiet checks and reported zero kernel drops or errors. The
errors were below the serial interface. They do not test Linux error frames.

## Which part did what?

1. [Linux in QEMU](guest/) ran the stock serial CAN driver, `cansend` and
   `candump`. The [serial bridge](run.py) took outgoing messages from
   the driver. It returned the identifier and data decoded from RXD after
   an adapter ACK. See the [guest console](../../../results/build7/socketcan/gates/guest/guest.txt).
2. The [test adapter](adapter.vh) serialized each Linux frame. It queued
   ten of them to compete at the node's next start edge. It supplied
   eleven explicit UIO7 send requests, including a final drain. After the
   intentionally corrupted host write the adapter suppressed retransmission.
   The adapter handled acknowledgments and retries on the peer side.
3. Four [existing programs](../can_transceiver/) of 289, 140, 178 and 222
   words ran unchanged. UIO5 drove TXD and UIO0 sampled RXD. The fixture
   resolved both drives with dominant zero and fed the result back after
   80 ns. It made no loader transactions during traffic. Final status
   readback showed all four engines active. The separate [Pico test](../rp_host/)
   checks every program slot with a different workload.
4. The [offline checker](check.py) reconstructs the bus from the two drives,
   validates RXD, removes stuff bits and divides by the CRC polynomial.
   It verifies the competing prefixes, losing transmitter's release, ACK
   ownership, serial stream and replies. It checks each non-ACK drive edge
   against a 50 ns window around the nearest 8 µs boundary relative to that
   frame's start. This is a fixture check, not a measured timing margin.

Six altered pin logs per run test feedback skew, a missing ACK, a hidden
drive, a missing request and a transmitter driving its own ACK in either
direction. The [guest controls](guest/controls.py) reject six more edits
per Linux session. The two self-ACK controls were added after review found
the original checker could miss a pulse masked by the other transmitter.

## Scope and timing

Neither endpoint models a physical transceiver. Simulation waits during
guest I/O. The test covers a specific data format, retry policy and bit
rate. It does not exercise a complete CAN controller, bus-off behavior or
real-time Linux latency. I recorded the [test contract](PLAN.md) and the
[four image hashes and seed](lock.json) locally before the run. The draw
was private and had no independent witness.

The third run replayed the serial inputs without booting Linux. All 24
decoded frames, CRCs, arbitration outcomes, ACKs and retries matched the
functional runs. Across 710 non-ACK drive changes, the largest displacement
from the nearest bit boundary relative to the start of its own frame was
270 ps. The replay uses
[the registered propagation view](../../../results/build7/census/delay-inputs.json)
at 1.08 V and 125 °C, with maximum delays. The simulator skips 3,044
timing-check sections. The adapted SRAM models omit 266 checks per macro.
This tests delayed logic behavior, with setup and hold outside its scope.

The recorded delay run started before I changed the Python formatter
from fixed reply ID 555 to reading both ID and byte from the wire. This
affected only rendering of an accepted reply after simulation. The two
live sessions use the updated decoder. Collection requires identical HDL
fixtures, loader sequences, image bytes, serial steps and decoded frames
apart from timestamps. The [saved fixture](../../../results/build7/socketcan/fixture/)
and the full slow pin log let the offline checker verify the actual ID.

## Replay and regenerate

From the root of [`buscraft-review-50mhz-r2`](../../../docs/current-release.md#check-the-tagged-checkout), recheck the saved data with Python 3.11 or later.

~~~sh
python3 -B -m experiments.build7.socketcan.check
~~~

To run again, set `B7_PHYSICAL` to the path of `Buscraft-physical.zip`,
install Icarus Verilog with interconnect support (tested on 14.0 devel,
revision 5591c2dde) and follow the
[ARM64 guest recipe](guest/README.md). Use new output directories.

~~~sh
for mode in rtl gates
do
  python3 -B -m experiments.build7.socketcan.run --mode "$mode" \
    --guest-build build/socketcan-guest --out "build/socketcan-$mode"
done
python3 -B -m experiments.build7.socketcan.run --mode slow --out build/socketcan-slow
python3 -B -m experiments.build7.socketcan.collect --rtl build/socketcan-rtl \
  --gates build/socketcan-gates --slow build/socketcan-slow --out build/socketcan-proof
python3 -B -m experiments.build7.socketcan.check build/socketcan-proof
~~~

Capture times and Linux boot lines can vary. The collector normalizes
console and fixture line endings and trailing spaces and counts the unsupported
timing warnings separately. It records both compiled and display hashes of the fixture. Pin CSV files are copied byte for byte.
