# A fixed USB Power Delivery exchange

One Buscraft engine completed an eight-packet exchange with a scripted sink
in functional RTL. It advertised one 5 V, 1.5 A supply and accepted a
request for 1 A. The same 465-word program stopped when the sink changed
one bit of the request CRC.

This is a **digital message test**. The voltage and current are fields on
the wire. The program waits 30 ms before sending PS_RDY. It has no voltage
feedback, and the test delivered no power.

| Sender | Message | ID | First edge in the nominal run |
|---|---|---:|---:|
| Buscraft | Source_Capabilities, one fixed supply | 0 | 9.530 µs |
| Sink | GoodCRC | 0 | 680.000 µs |
| Sink | Request, supply 1, 1 A operating and maximum | 0 | 1,300.000 µs |
| Buscraft | GoodCRC | 0 | 1,971.030 µs |
| Buscraft | Accept | 1 | 2,569.110 µs |
| Sink | GoodCRC | 1 | 3,110.000 µs |
| Buscraft | PS_RDY | 2 | 33,605.750 µs |
| Sink | GoodCRC | 2 | 34,150.000 µs |

## Did the peer matter?

Each case started from reset with the same program and one START. The
[peer](check.py) scheduled its packets in advance. It drove only UIO0 and
never used the loader during capture.

* **Delayed request.** Delaying the Request and later sink packets by
  73,417 ns moved the source GoodCRC by 73,420 ns. Both runs completed.
* **Bad CRC.** The Request with CRC `5e4964c7` instead of `de4964c7` raised
  a mismatch. Buscraft never acknowledged that request.
* **Stale ID.** A valid GoodCRC for ID 0 after Accept ID 1 raised a
  mismatch. The source parked before PS_RDY.
* **Missing final GoodCRC.** The source sent PS_RDY but still had no
  completion flag when the recording ended at 36 ms.

The [firmware](firmware.py) handles one exact sequence. Its assembler
precomputes the expected packets including CRCs and 4b5b codes. The engine
generates biphase mark coding (BMC) at about 301 kbit/s. On receive, it
waits for the first falling edge and compares one sample of each half-bit
against the expected level. UIO0 is the half-duplex digital CC line. UIO1
and UIO2 are scratch outputs read back through the pads. UIO3 is released
while waiting, driven high on completion and low on a mismatch.

The earlier [live-byte encoder](../build7/live_data/) computed a CRC
over a variable field. Here the engine checks fixed templates only.
A different valid request can also fail the template match. There is no
clock recovery, retry policy, timeout, electrical CC model, VBUS model,
gate timing or compliance test.

## Recheck the results

From the repository root, Python 3.9 or newer can rebuild the image, check
the [five saved pin histories](captures.zip) and print all eight nominal
packets in wire byte order.

~~~sh
python3 -B experiments/pd-contract/run.py
~~~

The [checker](check.py) reads CC transitions and ownership, recovers the
BMC bits, checks framing and message fields, and computes a bitwise CRC
residue independently of the assembler. It also checks the result pin
and the movement of the response to the delayed request.

To repeat all five simulations, use a new output directory with
`iverilog` and `vvp` on PATH. This run used Icarus 14.0 development.
The runner checks the RTL, SRAM models and loader against the
[Build 7 hashes](../build7/blind/freeze.json). The [50 MHz fixture](../build7/blind/pins_tb.sv)
loads and reads back every word using the public pins and rejects drive
collisions. The runner compares every fresh capture to the saved bytes.

~~~sh
python3 -B experiments/pd-contract/run.py --out /tmp/buscraft-pd-run
~~~

The optional [sigrok cross-check](sigrok_check.py) uses a local copy of
the unmodified USB PD decoder from Debian `libsigrokdecode4` 0.5.3-4.
Pass its `pd.py` file after `--decoder` on either command. The adapter
checks the [recorded decoder hash](../build7/census/external/inventory.json)
and supplies only the observed CC edges and idle timeouts. It decoded
all 32 packets across the five cases and flagged only the deliberately
corrupted CRC.
