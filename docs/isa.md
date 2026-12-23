# Programming Buscraft

Use this reference for the four-engine, 50 MHz submission. The [independent execution model](../test/build7_reference/README.md) and [two control proofs](../test/build7_properties/README.md) show how I checked it. The [board interface](info.md), [Python assembler](../tools/protocol_program.py), [host driver](../demo/asic-bringup/diagnostic_host.py) and [hardware sources](repository-guide.md) describe the same circuit. Select profile `flex-quad-wide-v1` and instruction set `word16-v1` explicitly. Several Python helpers default to an older machine.

## First program

This example drives logical pin 0 low for four clocks, then high for one clock and releases it. Start with the reset routing on engine 0 and an otherwise undriven UIO0. The initial OUT sets data while the driver is off.

```python
from tools import protocol_program as p

image = [p.out(0), p.direction(1), p.wait(2), p.set_pin(0, 1), p.halt()]
p.validate_words(image, profile="flex-quad-wide-v1", instruction_set="word16-v1")
assert image == [0x1000, 0xB001, 0x2002, 0xF004, 0x0000]
```

Run from the repository root. To see a complete loader, a live CRC and a retry, follow the [one-engine Modbus example](../examples/build7/README.md). For the actual upload sequence see [Loading a program](#loading-a-program).

## Machine state and timing

Each engine executes from its own synchronous 512 × 16 instruction SRAM. A validity bit per address distinguishes an unwritten word from HALT. On START the first fetch is address 0. The next rising edge executes that word and fetches its successor. Branches cost one clock, including a taken branch. One clock is 20 ns. Unless listed otherwise, each instruction takes one clock. Counts below describe architectural events, before wire delays.

| Private state | Width | Meaning at START |
|---|---:|---|
| PC | 9 address bits plus overflow | 0. Falling past 511 faults on the next fetch that reaches execution. |
| TX, RX, ACC | 8 each | Zero. Transmit shift register, receive shift register and byte accumulator. |
| W | 16 | Zero. Arithmetic and reflected CRC register. ACC is the high byte of a pair, RX the low byte. |
| Count, wait, watchdog | 8, 12, 20 | Zero. One loop counter, an extra-cycle delay and a disabled execution deadline. |
| Output data, direction | 4 each | Data `0001`, direction `0000`. The initial high on logical 0 preserves the original first driven level for programs that enable it before writing data. Set data before direction for a defined first driven level. |
| Inputs | 4 | Two rising-edge sampling stages reset high and keep sampling across START. The decoder reads the previous second stage. A value captured at edge k can affect execution at k + 2. |

The [core](../src/flex_core.v) advances the PC unless an instruction redirects it or stalls. The edge detector starts unarmed. PAUSE holds the next PC and leaves the drivers as they were. A watchdog continues through waits, SRAM stalls and pauses. With one tick left, expiry takes priority over instruction execution, including a store, a reload or HALT.

## Counting clocks

I can fold a byte into a Modbus CRC in one clock. Fetching it from SRAM can take five. At 50 MHz each clock takes 20 ns. The memory counts below apply once initialization finishes.

| Assembler operations | What one instruction does | Clocks |
|---|---|---|
| `out`, `direction`, `set_pin` | Set output levels or enables, singly or four at a time. | 1 |
| `in_bit`, `shift` | Shift one bit into RX or out of TX. | 1 |
| `jump`, `jump_pin`, `skip_ne` | Jump, test a pin or skip on a byte mismatch. | 1 |
| `count`, `loop` | Set the counter or count down and branch. | 1 |
| `wait(n)`, `wait_pin` | Delay a fixed time or wait for a pin level. | n + 1, at least 1 |
| `edge_shift` | Arm on one level and send a bit on the other. | At least 2 |
| `acc_add_rx`, `crc_msb` | Add RX to the accumulator or take one CRC-8 step. | 1 |
| `word_add`, `word_crc16` | Add a word or fold one byte into a Modbus CRC. | 1 |
| `data_store`, `data_load` | Write or read one shared word. | 1–4, 2–5 |

## Instruction words

Instruction encodings, command bytes, selectors and identity words are hexadecimal. Counts, bit positions and address ranges in prose are decimal. The left column gives the whole word or the base plus the specified fields. Combine fields by bitwise OR. A pin index p is 0–3 in bits 1–0 unless a row specifies otherwise. A level v occupies one bit. Addresses a are 0–511. Registers wrap at their stated widths.

| Word or base | Assembler | Operation |
|---|---|---|
| 0000 | `halt()` | Set done, stop, disable all drivers and cancel the watchdog. `trap()` emits illegal 0001 for a deliberate fault. |
| 1000 + mask | `out(mask)` | Replace the four data latches, leaving direction unchanged. |
| 2000 + n | `wait(n)` | Consume 1 + n clocks for n = 0–4095. |
| 3000 + a | `jump(a, profile)` | Set PC to a. |
| 4000–4FFF | See next table | Byte, word and shared-memory instructions. |
| 5000 + fields | `shift(p, enable, invert)` | Write TX bit 0 XOR bit 3 to pin p. Bit 2 selects direction instead of data. Shift TX right, filling with zero. |
| 6000 + n | `count(n)` | Set the counter to 1–255. Zero faults. |
| 7000 + a | `loop(a, profile)` | Zero faults. Otherwise decrement, jumping to a if the result is nonzero. |
| 8000 + (v << 2) + p | `wait_pin(p, v)` | Repeat until the synchronized level matches. A match on entry takes one clock. |
| 8100 + (d << 3) + (v << 2) + p | `edge_shift(p, v, d)` | First see the opposite level on p, then v. On that second observation write TX bit 0 to logical data latch d, shift TX right with zero fill and disarm. At least two clocks. |
| 9000 + (r << 2) + p | `in_bit(p, right)` | For r = 0 shift RX left, inserting the sample at bit 0. For r = 1 shift right and insert at bit 7. |
| A000 + byte | `skip_ne(byte)` | Skip exactly the next word if RX differs from the immediate. |
| B000 + mask | `direction(mask)` | Replace the four direction bits. A 1 drives only if the route also owns that pad. |
| C000 + fields | `jump_pin(p, v, a, profile)` | Jump if the synchronized input equals v. Bits 11–9 hold a[8:6], bit 8 holds v, bits 7–6 hold p and bits 5–0 hold a[5:0]. |
| D000 | `pause()` | Enter running, paused state. Resume via loader command 05. |
| E000 + n | `limit(n)` | Set remaining time to 256 × n clocks, n = 0–4095. Zero disables the watchdog. |
| F000 + (e << 3) + (v << 2) + p | `set_pin(p, v, enable)` | Set data for e = 0 or direction for e = 1 on one logical pin. |

For a conditional jump on pin 0 low, targets 0, 128 and 256 encode as `C000`, `C400` and `C800`. Bit 10 contributes 128 to the target address. Bit 11 selects the upper half of the 512-word store.

### Byte, word and memory operations

| Encoding | Assembler | Effect |
|---|---|---|
| 40xx | `load(xx)` | TX ← immediate byte. |
| 4100, 4300 | `copy_rx(reverse)` | TX ← RX, reversing the eight bits for 4300. |
| 44xx | `acc_load(xx)` | ACC ← immediate byte. |
| 4500, 4600 | `acc_xor_rx()`, `acc_add_rx()` | ACC ← ACC XOR RX, or ACC ← ACC + RX modulo 256. |
| 47xx, 48xx | `crc_msb(xx)`, `crc_lsb(xx)` | Shift ACC one bit left or right with zero fill. XOR the result with xx only if the outgoing bit was 1. |
| 4900, 4A00 | `tx_from_acc()`, `rx_from_acc()` | Copy ACC to TX or RX. |
| 4B00, 4B01 | `word_clear()`, `word_ones()` | W ← 0000 or FFFF. |
| 4B02, 4B03 | `word_load()`, `word_read()` | Copy ACC:RX into W, or W back into ACC:RX. |
| 4B04 | `word_add()` | W ← W + ACC:RX modulo 65,536. |
| 4B05 | `word_crc16()` | XOR RX into W's low byte, then perform eight reflected right shifts with polynomial A001, all in one clock. Firmware supplies the initial value and byte order. |
| 4C00 + a | `data_load(a)` | Read shared word a into ACC:RX. After initialization this takes 2–5 clocks, including the synchronous return. |
| 4E00 + a | `data_store(a)` | Write ACC:RX to shared word a on the granted edge. After initialization this takes 1–4 clocks. |

Unlisted encodings and nonzero reserved bits fault. Other causes include an unwritten word, PC overflow, a zero count or exhausted loop, and watchdog expiry. A fault stops the engine, clears pause and done, asserts fault and releases directions without changing output data. STOP also releases drivers while preserving the data level. Check the status before clearing it. Execution faults and loader errors have distinct status bits.

## Pins and ownership

Each engine sees four logical inputs. The [router](../src/flex_top_6.v) maps each through a four-bit descriptor, logical 0 in the least significant nibble. Bits 2–0 select UIO0–7 and bit 3 reserves drive permission. The input path always reads the pad. Reset routes are BA98, FEDC, 3210 and 7654 for engines 0–3. Thus engines 0 and 1 own the lower and upper groups, while 2 and 3 can watch them.

Edit a stopped engine's shadow nibbles, then commit the whole route. Two output reservations on one pad are rejected, even inside one descriptor, or when a peer is stopped or has released its direction. Commit a release by the old owner before making a new claim. For open-drain signaling keep data low and change direction. External wiring must supply the pull-up and return the pad level.

## Loading a program

Keep the clock running, UI0 low during reset and the tile enabled. After reset release allow two clock edges for synchronization and 512 active clocks for the data clear. The [loader](../src/flex_loader.v) accepts one request at a time. Set UI[7:4] to a nibble, UI3 to the engine within the bank and UI[2:1] to the transport. Hold these stable for at least a full clock before toggling UI0, then through UO0 matching the new toggle. Allow selector changes to register. Never issue a second transfer until the first has been acknowledged. ACK also acknowledges rejected requests.

| UI[2:1] | Meaning of the nibble |
|---|---|
| 00 | Low four bits of a new byte. Replaces any unfinished frame. |
| 01 | High four bits after a low nibble. |
| 10 | Execute the completed byte once. Nibble 0 sets a stopped engine's address to 0–255 and discards staged data. 1 stages a low byte while stopped or paused. 2 commits a high byte with the staged low byte while stopped and increments the address. 3 interprets the byte as a command below. |
| 11 | Select a readback or switch bank, using the table below. No framed byte required. |

For example, select bank E and UI3 = 0. Issue STOP then CLEAR. Send the low byte of each instruction with execute nibble 1 and its high byte with execute nibble 2, starting at address zero. The address automatically crosses 255. It does not wrap after 511. Set the address again, request diagnostic 26 and check validity and data for each word before START. Reading does not increment the address.

### Command bytes (execute nibble 3)

| Byte | Effect |
|---|---|
| 00 | STOP. Clear the loader error and RX snapshot. Copy the active route into the shadow register, discarding uncommitted route edits. Keep the active route and program image. Restage arguments after recovery. |
| 01 | START a stopped engine with no loader error at address 0. |
| 02 | CLEAR while stopped. Invalidate the image, reset the load address and execution state, clear staging and error, and discard uncommitted routing. |
| 03, 04 | Snapshot RX and select the low half, then select the high half of that snapshot. Only while stopped or paused. |
| 05 | Resume a paused engine. |
| 06, 07, 08, 28 | While paused consume a staged byte to replace TX, PC in 0–255, nonzero loop count, or PC in 256–511 respectively. |
| 10–13 | While stopped consume a staged byte 00–0F to edit one shadow route nibble, in logical pin order. |
| 14 | Commit the checked route atomically while stopped. |
| 20–25 | Snapshot identity. Expect BCF1, 0101, 0007, 03FF, 0200, 0701 in order for signature, interface, ISA, features, words per engine and profile. The host must supply and check the clock separately. |
| 26 | Snapshot stopped instruction SRAM at the load address. Capture is deferred one clock to avoid a stale speculative fetch. Read through acknowledged selectors 6–A. |
| 27 | While stopped consume a staged byte to set address 256 + byte. |

Read UO[4:1] after ACK. UO5 indicates running, UO6 done or paused, and UO7 loader error or execution fault. For a diagnostic, check selector A before trusting the word. A new frame or an engine-state change can invalidate the snapshot. A sticky loader error blocks START, resume, paused writes, route commit and program diagnostics. Recover with STOP and verify the image and route before restarting.

| Selector | UO[4:1] or bank action |
|---|---|
| 0 | Selected RX snapshot half, or zero if absent. |
| 1 | From bit 3 to 0, loader error, execution fault, paused, done. |
| 2–5 | Active route nibbles, low first. |
| 6–9 | Diagnostic nibbles, low first. |
| A | Bit 1 means current snapshot, bit 0 means current and valid word. A hole reads zero with validity clear. |
| B–D | Reserved. Sets loader error. |
| E, F | Select engines 0–1 or 2–3. UI3 chooses the member. This preserves each loader's state. |

## Passing data and budgeting time

The [shared SRAM](../src/shared_sram.v) clears one word per active clock at startup. Thereafter the grant rotates 0, 1, 2, 3 even when idle. Each engine can issue one transfer every 80 ns. One 16-bit store is indivisible. A sequence of loads and stores has no lock. Give a mailbox a single producer and consumer. Publish the payload before setting a ready flag. Wait for the consumer to take the payload and clear the flag before reusing it. A consumer that polls only once can miss a later publication. The [SPI bridge test](../examples/build7/mailbox/README.md) uses an extra engine to expose the flag. Wait for BUSY to rise and fall before the next request. A low level alone could precede publication. The [revised bridge](../examples/build7/bridge/README.md#when-the-next-request-starts-early) copies the payload into W before clearing the flag. The producer checks for space once per selection and skips a full frame if the mailbox is occupied.

There is one loop counter, no subroutine stack, no indirect memory address and no direct host port into data SRAM. Branches can test pins, count or RX. To compare ACC, first copy it into RX. A preloaded TX can issue eight consecutive one-clock shifts. Sustained data rate also pays for refill, sampling, loop control and any wait for a bus edge. For example, eight unrolled shifts and one immediate reload cost nine clocks per byte before framing. Long variable packets consume code space because each distinct SRAM address needs its own instruction. Host intervention through PAUSE adds handshake time and cannot provide a fixed streaming rate.

On a board, read back each instruction store, then run a program that writes and checks patterns in the shared store and reports failures through RX or a pin. A private memory failure can disable its engine. A shared-memory failure can affect every participant. BIST inputs are tied off. These are proposed first-silicon checks. Simulation and logic equivalence do not establish physical memory yield.
