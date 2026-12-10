# Modbus RTU diagnostic

> **Earlier design, November 8×4 at 40 MHz.** The [final program](../examples/build7/README.md) handles the register read on one engine at 50 MHz.

We tested whether one engine could handle a small Modbus RTU register-read
workload using the 40 MHz design and its 128-word instruction store.
The [plan](archive/notes/modbus-diagnostic-plan.md) committed the serial settings,
accepted requests and recovery checks before implementation.

| Stage | Observation |
| --- | --- |
| Frozen UART and CRC | Separate RX and TX controls passed. The 90-word UART-plus-CRC firmware received contiguous characters at 19,200 baud and computed the CRC-16 residue. It reported that residue on debug pins. |
| Request parser | The 121-word parser recognized three register selections and rejected six invalid request bodies. It needed the accumulator to retain the selection. The software CRC routine also needed that accumulator. |
| Exact final functional gates | Six isolated or combined UART/CRC RTL and routed pin-capture pairs matched byte for byte. They used the final netlist and the qualified simulator reset adapter, without SDF. |
| Isolated RTL prototype | A separate 16-bit CRC-state helper reduced UART plus CRC from 90 to 41 words. The assembler rejected the complete single-engine target draft at 182 words, before resolving branches or simulating a target. |

The oversize draft measures this single-engine implementation attempt. The
[original result record](../results/modbus_diagnostic_20261124.json) identifies
the hardware, results and retained development archive.

## Two-engine follow-up

We split the work across the two engines of the same 40 MHz design. The
85-word program on engine 0 received contiguous 8N2 characters at 19,200 baud
and computed the incoming CRC-16/MODBUS residue. The 128-word program on
engine 1 checked the request fields, length and checksum verdict, then
transmitted a reply for either of two fixed register values.

Both engines were loaded and armed once. In nine requests, five valid reads
produced the expected reply and four controls kept TX idle. The controls
exercised a bad CRC, an unsupported register with a valid CRC, a missing CRC
trailer and an extra byte that preserved a zero CRC residue. Each was
followed by a valid read in the same session. The two models matched all
3,081 pin rows byte for byte.

The workload covers function 03 reads of one register at unit `0x11`, with
fixed values at `0x0120` and `0x0121`. Both reply byte sequences, including
their checksums, were precomputed. The independent decoder checks the emitted
responses and calculates their wire checksums. The gate fixture uses the
exact final netlist, the qualified simulator reset adapter and functional
cells without SDF. Physical RS-485 operation and general Modbus conformance
remain unmeasured. The passing layout came from hardware commit `7618e92`.

The 3,081 rows above come from the original 40 MHz run. For the 50 MHz
rerun of the same nine requests, open `fc03-rtl/verified.json` and
`fc03-gates/verified.json` under `receipts/history/modbus/` in the
[historical replay download](historical-replays.md#check-the-recordings).
Both records show five replies and four silent requests. The [50 MHz Modbus evidence](historical-replays.md#modbus-at-50-mhz) also covers the gap before the CRC and the later client test that drained a delayed reply.

## Sender timing sweep

We kept the E64 firmware and 40 MHz clock fixed. For a read of register
`0x0120` at nominal 19,200 baud (8N2), a 4.00 µs idle gap before the first
CRC byte still got a reply. At 4.75 µs, the checksum engine accepted the
request and TX stayed idle. The next nominal request succeeded without
rearming either engine.

For contiguous characters, 2,067 and 2,085 clocks per bit were the fastest
and slowest passing points tested. At the next tested points, 2,066 and
2,086 clocks per bit, TX stayed idle despite a valid CRC. A replay of the
boundary cases matched all 3,909 pin samples between RTL and the exact final
functional gates. All 17 nominal follow-ups in the primary RTL sweep passed.
These bounds apply to the tested request and gap position in digital
simulation without SDF. [Timing captures and checksums](../results/modbus_timing_envelope_20261125/README.md#tested-brackets)

## Linux client recovery

We ran the same 85-word checksum and 128-word parser and transmitter
images against a Linux client using unmodified upstream libmodbus 3.2.0.
Its two initial reads returned the expected fixed values. The bridge
then changed one request CRC bit between the pseudo-terminal and the
modeled RX pin. Buscraft's checksum verdict stayed low and TX stayed
idle. The client reported ETIMEDOUT, then received the expected reply
on the next call with the same open descriptor. The simulator kept the
same loader session with one ARM per engine. All 1,434 RTL and final
functional gate pin rows matched byte for byte.

The independent verifier checks the actual client and wire frames.
The profile still uses two fixed registers and precomputed replies.
The harness set wall-clock response timeouts of 6 s on RTL and 65 s on
final gates for the corrupted request. It allowed 120 s for valid requests
on either model. The experiment uses digital UART pins and no SDF.

To check the client test on the submitted 50 MHz chip, run the
[quick-review verifier](current-release.md#check-the-application-recordings).
It decodes `client/pins.csv` and compares the result with the client log in
`client/session/`. The two retimed programs use 85 and 134 words.
