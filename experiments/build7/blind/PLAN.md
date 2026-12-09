# Three firmware challenges after the Build 7 freeze

This is a private, prospective experiment. The designers chose six bounded roles before drawing three. The random choice is blind within each pair. The implementers know the list and write the programs after the draw. This is neither an independent implementation nor a compliance test.

## What stays fixed

Use 6490a503e2e56546756467e46a895d5eb5a058b4 and the exact routed design from Tiny Tapeout run 47674780883. [Frozen inputs](freeze.json) identify the 50 MHz RTL, the final logical netlist, cell and memory models, public loader and production assembler. Verify all 18 registered input digests. No hardware, assembler, clock, instruction set, layout or routing edits. Testbench code may provide the peer, wiring and a passive monitor. No hierarchical access, hidden initialization, forced state or host-computed reply on behalf of the chip.

I found no earlier implementation of these six roles in tracked text reachable in the local Buscraft engineering, prototype and submission histories. The search included protocol names, chip part numbers, Microwire, J2716, Clause 22 and I²S spelling variants. Earlier work includes SPI, other EEPROMs, I²C, UART, Manchester, 1-Wire and sensor models. This trial tests new roles on familiar digital building blocks. It does not establish historical absence in private notes, deleted branches or binaries.

## Selection

Use drand [quicknet](https://docs.drand.love/developer/http-api/), chain 52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971. [The registered round](round.json) is fixed before requesting its signature. Require matching round and signature from api.drand.sh and api2.drand.sh. Hash the raw signature with SHA-256. Read the low three bits of the first digest byte, least significant bit first. Within each row choose the first name for 0 or the second for 1. No redraw, replacements or dropped results. If the beacon is unavailable, wait for that same round. Retain the responses and the registration commit.

| Bit | First | Second | Question |
|---|---|---|---|
| 0 | ds1302 | mdio | Can a write affect a later read? |
| 1 | microwire | tm1637 | Can firmware decide when to drive a bus? |
| 2 | i2s | sent | Can it handle a timed stream of changing data? |

## Minimum cases per selected role

Each role runs in a separate session. Within each session use one firmware image, one engine and one start, without a loader transaction, rearm or reset between cases. No more than 512 words. Use at least two distinct payloads, including values derived from beacon digest bytes 1 and 2 (adjust a duplicate by XOR with 1). Include at least one negative case followed by a valid case. Record the actual stimuli, word count, decoded payloads, output enables and timing. For input-only devices a diagnostic output may report accepted data. Where a bad frame has no specified error response, mark the rejection as fixture policy. No full device emulation claims.

* **ds1302** — [Analog Devices DS1302](https://www.analog.com/media/en/technical-documentation/data-sheets/DS1302.pdf), serial data and RAM commands. At 250 kHz write and read RAM byte 0 (C0/C1), LSB first. Return each live byte starting on the falling edge after command bit 7. Reject an invalid command with bit 7 clear, remain high impedance during it and recover on a read. Check drive within each read bit and release between transactions. No clock/calendar, burst or write protection.
* **mdio** — [TI DP83848 MII management](https://www.ti.com/lit/ds/symlink/dp83848m.pdf). At 1 MHz MDC use Clause 22 frames with 32 preamble ones. Write and read a simulated 16-bit scratch register 16 at PHY 1. Read turnaround must be Z then 0, followed by MSB-first live data. Ignore a read to PHY 2 and answer the next PHY 1 read. No PHY link semantics or preamble suppression.
* **microwire** — [Microchip 93LC46B](https://ww1.microchip.com/downloads/en/DeviceDoc/21712C.pdf), x16 READ. At 500 kHz accept start, opcode 10 and six address bits. Return a dummy zero then 16 MSB-first data bits for two different addresses with distinct seeded contents. Repeat a read in a different order. Remain high impedance for an unsupported command and after deselection, then recover. No programming, sequential reads or persistence.
* **tm1637** — [Titan Micro TM1637](https://www.komputer.de/wordpress/wp-content/uploads/2020/05/TM1637-TitanMicro.pdf), serial interface and display RAM. At 100 kHz observe START, eight LSB-first bits, ACK and STOP. Accept a display data command and two different writes to the first digit via C0. A diagnostic must expose the received segment byte. ACK by pulling DIO low on the ninth clock only. Withhold ACK on an unsupported first command (fixture policy), then recover. No key scan or LED drive.
* **i2s** — [NXP UM11732](https://www.nxp.com/docs/en/user-manual/UM11732.pdf), sections 3 and 4. At 1 MHz SCK receive 16-bit left/right samples, MSB first, with WS changing one bit before the next MSB. Report distinct received data for each channel on a diagnostic output, at least two stereo pairs. Detect a misplaced WS transition (fixture policy) and resynchronize on a later correct pair. No audio conversion or analog timing claim.
* **sent** — [Microchip SENT reference](https://ww1.microchip.com/downloads/aemDocuments/documents/OTH/ProductDocuments/ReferenceManuals/70005145b.pdf), fast channel. At 3 µs/tick transmit a 56-tick sync, status, six data nibbles and a CRC-4 with seed 5, polynomial 0xD and trailing zero augmentation. Use five low ticks and falling-edge intervals of 12 + nibble ticks. Select at least two different messages by live input. Include one deliberately corrupted CRC transmission between valid ones and require the independent decoder to reject only that message. No slow channel. Each interval must be within one 20 ns clock of target.

## What counts

Use the production Python assembler and public nibble loader. Run the same stimuli on RTL and the exact final functional gate netlist with foundry SRAM models. Compare settled public pin events including output enables at the same simulated timestamps. Check the results independently from the recorded wires without calling the firmware generator. Check one additional intentionally altered capture per role and require the checker to flag it. Reject contention, extra replies, wrong payloads, failure to resume, loader errors or a stopped engine. For clocked roles, check data at the peer sampling edge or midpoint of its valid bit interval and report observed response timing. These are functional simulations without delay annotation, pad models or bench measurements.

A role passes only if both models meet every applicable check. Report a missing run as untested, a failure as a failure and an unsupported operation as such. Firmware and testbench debugging are allowed. Retain a log of failed attempts, corrections and remaining limitations. No change of role, test rate or acceptance criteria after selection. Keep all results on the private trial branch, with the submission release untouched.

### Search record

The pre-draw scan covered 9,507 text blobs across non-shallow local histories at engineering b0595fc3a87ee78b7d08b5e09d0d9287e472bb37, legacy 57e7800fa83984e30e338a04f7ab76926b85974c and the reviewer base above. The audit enumerated objects from all local refs, considered names and blobs up to 50 MB and excluded content with a NUL in the first 8,000 bytes.
