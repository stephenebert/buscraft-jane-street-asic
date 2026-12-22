# Two live-byte timing targets

These examples use the positive exchanges from the `jtag` and `microwire`
rows of `experiments/build7/receive_eight/tasks.tsv` at
`0bb9f210380c25227e7efaac57ef1e2ea5d638b9`. The timing test covers those
transactions only. It does not grade the original negative cases or establish
conformance to a complete TAP or EEPROM specification.

To rebuild the images with the Buscraft checkout on the Python import path,
run the following from the timing checker's root.

```sh
PYTHONPATH="$BUSCRAFT" python3 -B fresh/targets/firmware.py
```

Each hex file contains one 16-bit instruction per line, starting at PC 0.
Listings use decimal addresses and hexadecimal words. Load one program
into an engine once and issue START with the logical inputs low. Keep it
running across frames. No register patch or loader transaction conveys
the request byte.

## Timing and coverage

* **JTAG, 500 kHz.** Six reset clocks with TMS high precede IR selection
  (four bits, instruction 2), an eight-bit USER write, and an eight-bit USER
  read. Each scan proceeds directly from Capture to Shift. TDI and TMS are
  stable through the high phase. The program commits the received byte to W
  at Update-DR and copies it back into TX at the next Capture-DR. TDO is
  LSB first. Falling TCK triggers `edge_shift` at PC 75. PC 76 enables
  the output one engine clock later on the first bit. It stays enabled for
  the remaining seven. The host samples on rising TCK, 1 µs after each
  launch. The read scan shifts in zeros. Reset also clears the USER byte.
* **Microwire, 1 MHz.** The write-enabled x8 cell at address 0x12 accepts
  start, opcode 01, seven address bits and eight data bits. A complete
  write updates ACC. After 1.5 µs with CS low the host sends start, opcode
  10 and the same address. This model has no programming delay or busy
  poll. The final address rise starts the dummy zero, sampled on the
  following fall. Each subsequent SK rise satisfies `wait_pin` at PC 42.
  PC 43 shifts out a data bit one engine clock later. The host samples
  MSB first on SK falls, 500 ns after each launch. CS drops after all
  eight bits. The test supplies full frames and holds DI stable throughout
  each high phase.

## Host schedules

`exchanges.jtag(x)` and `exchanges.microwire(x)` each describe one
exchange in integer picoseconds from an arbitrary origin. Move the whole
schedule to vary the start phase. Use the default periods for these tests.

| Key | Meaning |
|---|---|
| `events` | Pairs of time and host vector. Logical pins 0, 2, 3 are clock, host data and TMS/CS. Bit 1 is a placeholder for the target output. |
| `checks` | Triples of time, expected output enable on logical pin 1 and expected bit (`None` for released). Includes the data bits, dummy or other scans, and release samples. |
| `bits` | Eight triples of launch time, sample time and expected data in wire order. A launch may request the existing bit value. |
| `pcs` | Decimal PC of each qualifying clock instruction, in the same order as `bits`. |
| `duration_ps` | Frame duration including initial and final idle intervals. |

A host sample checks a driven level at an instant. It does not measure output
transition latency when successive bits agree. First-bit observations may
depend on output enable as well as data.
