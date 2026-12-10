# Three active buses on one layout

Four [firmware images](../examples/build7/buses/README.md) run on the final 50 MHz netlist. CAN and LIN waits were retimed for the faster clock. SMBus was unchanged. Engines 0 and 1 handle CAN on pin 0 with four external loopback signals on pins 1–4. Engine 2 handles LIN on pin 5. Engine 3 uses pins 6 and 7 for SMBus. Pin assignments change through the loader. The programs stay armed between rounds.

## Varying start times

Six schedules at each of three extracted delay corners gave **18 timed simulations**. All 54 rounds had three overlapping transactions. The shortest overlap was 41.4875 µs. The target outputs drove low together in 24 of 36 successful rounds. The other 12 had staggered replies. Each row follows one bus through the three rounds. Values are hexadecimal.

| Bus | First valid request | Challenge | New valid request |
|---|---|---|---|
| CAN, 125 kbit/s | ID 123, data AD received ACK | Bad CRC elicited no ACK | ID 73F, data FF received ACK |
| LIN, 19,200 bit/s | 92 returned 3C A7 89 | Bad parity D2 elicited silence | 61 returned C0 5D 80 |
| SMBus, 100 kHz | 90 returned 01 3F | Unsupported 91 received NACK | 7E returned 14 4D |

All 162 bus outcomes matched. The independent checker rejected 219 altered timed recordings. Six RTL schedules and six unannotated schedules were additional controls.

## One fault at a time

In a separate test with one bad request at a time, all nine faults were rejected. The other two buses matched their clean controls in all 18 comparisons. Each affected bus recovered on the next valid request.


I ran four more simulations per corner, for **12 timed runs**. One kept all three requests valid. Each of the others introduced a fault on just one bus. These runs are separate from the 18 above.

| One change in the challenge round | CAN | LIN | SMBus |
|---|---|---|---|
| Clean control | ACK | 3C A7 89 | 01 3F |
| CAN CRC bit flipped | No ACK | 3C A7 89 | 01 3F |
| LIN parity bit flipped | ACK | Silent | 01 3F |
| Unsupported SMBus command | ACK | 3C A7 89 | NACK |

The decoder checked 108 outcomes across 36 overlapping rounds. All 18 healthy waveforms matched edge for edge at 1 ps simulator resolution, including 2,160 transitions during the challenges. It rejected all 102 altered timed recordings. Four RTL and four unannotated gate controls passed separately.

I repeated the first valid request in the middle round on both healthy buses and changed just the third request. Within each delay view I compared the entire healthy pin history with an all-good recording using identical start times. The following round changed all three valid requests without a reload, reset or restart. The [50 MHz results](../results/build7/concurrent.json) record the comparisons. The original [isolation plan](../experiments/build6/isolation/PLAN.md) records the stimulus and checks for the 40 MHz four-engine design.

## Limits

The tested CAN exchanges have one data byte and a standard identifier. Arbitration, error flags and automatic retransmission are outside the fixture. LIN supports two identifiers. The SMBus target implements a Process Call without PEC. This setup tests the digital interface and uses no shared RAM. The [second example](../examples/build7/bridge/README.md) tests the SRAM handoff.

Icarus uses the maximum tuple for routed propagation. It skips 3,044 standard-cell timing-check sections and the adapter omits the five memories’ conditional checks. Setup and hold come from separate static analysis. The tests cover the listed starts, rates and errors. They do not establish arbitrary phase or electrical fault tolerance.

- [Verify both sets of recordings](current-release.md)
- [Run the six schedules](../examples/build7/buses/README.md)
- [Results by origin](results.md)
