# Three buses, four unchanged firmware images

> Historical 40 MHz fixture. Use the [three-bus replay](../../build7/buses/README.md) for the 50 MHz chip.

This test runs the Build 5 CAN sampler and CRC checker on engines 0 and 1,
LIN on engine 2, and SMBus Process Call on engine 3. Before upload, each
assembled image must match its published Build 5 word count and SHA-256.
The only reassignment is through the public pin router. The four programs
run simultaneously, with no loader activity or restart between requests.
They do not use shared data SRAM. The [mailbox example](../README.md)
exercises that path separately.

| Bus | UIO pins | Test profile |
| --- | --- | --- |
| CAN | 0 bus, 1–4 public loopback signals | 125 kbit/s, standard ID, one data byte |
| LIN | 5 bus | 19,200 bit/s, two protected IDs, enhanced checksum |
| SMBus | 6 SCL, 7 SDA | 100 kHz Process Call at 0x2A, no PEC |

## Acceptance criteria set before testing

1. Send a valid request on all three buses. Require a dominant CAN ACK
   confined to its slot, a two-byte LIN reply and correct enhanced checksum,
   and the expected two-byte SMBus result after a repeated START.
2. Corrupt the CAN CRC, flip a LIN parity bit and send an unsupported SMBus
   command. Require no CAN ACK, no LIN reply and a command NACK.
3. Without reloading, use a new CAN ID and data, the other LIN ID and a
   different supported SMBus command. Require all three valid replies.
4. Confirm actual overlap of device-driven CAN, LIN and SDA low in both
   successful rounds. Decode the wire recording independently and reject
   illegal output enables and driven-high open-drain levels.

These are fixed-rate digital transactions. The CAN fixture does not model
arbitration, error flags or automatic retries. The test makes no claim
about bus transceivers, physical measurements or delay-annotated timing.

The [separate timing study](timing/README.md) replays these same images
with routed propagation delays and six different start schedules.

## Reproduce

Run these commands from the source root with Python 3.9+ and Icarus Verilog
on PATH. The decoder and its negative controls use only the standard library
and the pin helpers in [decode.py](../decode.py).

```sh
python3 -B -m examples.build6.advanced.run --out ../advanced-check/rtl
python3 -B -m examples.build6.advanced.decode ../advanced-check/rtl/pins.csv
python3 -B -m examples.build6.advanced.controls ../advanced-check/rtl/pins.csv
```

To repeat on gates, set `NETLIST` to the Build 6 Verilog netlist and `CELLS`
to the directory holding `sg13cmos5l_udp.v` and `sg13cmos5l_stdcell.v`. This
command requires byte-identical stimulus, firmware and recordings.

```sh
python3 -B -m examples.build6.advanced.run --out ../advanced-check/gates \
  --netlist "$NETLIST" --cells "$CELLS" --compare ../advanced-check/rtl
```

The pin recorder samples every 25 ns and stores changes in the host, resolved
pins and output-enable bytes. It also writes an end marker at cycle 452,000.
The checker destuffs CAN and recalculates CRC-15, verifies LIN parity and
enhanced checksum, and checks SMBus address, ownership, ACKs, and data.
The negative controls edit temporary copies of a passing recording. They
flip each bus's positive and negative result, then move a valid CAN frame
in time to ensure three separate successes cannot pass as concurrency.

## Fixed test cases

All numbers in this table are hexadecimal. Two supported SMBus commands
are tested here. Each adds its offset modulo 256 to the low byte and leaves
the high byte unchanged.

| Round | CAN ID / byte | LIN PID → bytes with checksum | SMBus command and input → reply |
| --- | --- | --- | --- |
| Valid | 123 / AD → ACK | 92 → 3C A7 89 | 90 AE 3F → 01 3F |
| Malformed | 123 / AD, flipped CRC bit → no ACK | D2 → silent | 91 → command NACK |
| Recovery | 73F / FF → ACK | 61 → C0 5D 80 | 7E 16 4D → 14 4D |

The simultaneous drive interval is deliberately scheduled within the first
LIN data byte and the first SMBus reply bit. The malformed round has no
valid replies to overlap. This test does not establish maximum throughput or
tolerance of arbitrary phase offsets. Because the three errors occur in the
same round, it does not isolate each error's effect on a healthy peer.

## Firmware identities

The [Build 5 image manifest](../../sram512/assemble.py) pins the full SHA-256
of each loader file, including its trailing newline. Assembly stops on any
mismatch. The run writes full hashes to `summary.json` alongside the exact
testbench, simulator source and capture digests.

| Engine | Image | Words | SHA-256 prefix | Route |
| --- | --- | ---: | --- | --- |
| 0 | can-sampler.hex | 284 | 00547e6f7e4a | 3A98 |
| 1 | can-crc.hex | 140 | 3094e64d165a | BC21 |
| 2 | lin.hex | 132 | 0bf666e06629 | 000D |
| 3 | smbus.hex | 132 | 1138a350b46b | 00F6 |
