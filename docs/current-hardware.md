# The four-engine Buscraft layout

The selected top is [tt_um_stephen_ebert_flex6](../src/flex_top_6.v). It runs at 50 MHz. Four independent programs each have 512 × 16 bits of instruction SRAM, a 16-bit W register alongside a byte-wide accumulator, transmit and receive registers, a program counter and a watchdog. Each engine maps four logical pins to any of eight protocol pins. Several readers may watch a wire. Only its owner can drive it.

![Actual placement of four instruction SRAMs and the shared data SRAM inside the Tiny Tapeout block](../experiments/build7/physical/placement.svg)

I used [IHP’s 130 nm SG13CMOS5L process](https://www.ihp-microelectronics.com/services/research-and-prototyping-service/open-source-design-enablement). The block measures 1.72416 × 0.71064 mm in Tiny Tapeout’s 8×4 allocation. The colored blocks show SRAMs at their placed coordinates. Logic and memories occupy 55.91% of the core area excluding filler. The [placement and timing record](current-release.md#physical-implementation) identifies the final geometry.

## Follow one sensor bit

The scale reader drives UIO0. Engine 0 has already seen the clock low and has the next bit ready in its transmit register. Here is the [path through the routed registers](../experiments/build7/timing_audit/#follow-one-bit) when the clock rises.

~~~text
                  k                k + 1             k + 2
UIO0 ──────► capture input ──► synchronize ──► latch TX bit 0 ──────► UIO1
clock                                             EDGE_SHIFT          data
~~~

At 50 MHz those two clock intervals take 40 ns. The reader also waits for the first capture and for the signal to travel in and out. The [86.237 ns bound](current-release.md#physical-implementation) assumes the expected capture cycle. A second engine can watch both wires without driving them. The [pin ownership proof](../test/build7_properties/) checks that two outputs cannot reserve the same pad.

## Sharing a word

Engines 0–3 have one slot each in a four-clock schedule. An unused slot stays empty. A store takes 1–4 clocks. A load takes 2–5 clocks and returns the high byte in ACC and the low byte in RX. Software manages the mailbox. There is no host FIFO, DMA engine or atomic read-modify-write. Reset or disable starts a 512-clock data clear on reactivation. Reset also invalidates instruction stores.

## Loading a program

The dedicated inputs and outputs carry loader and status traffic. Select a pair of engines with transport 3 and nibble E or F. UI3 selects one member of that pair. Keep a single request toggle across the bank changes. Check ABI 0101, ISA 0007, features 03FF, capacity 0200 and profile 0701 in hexadecimal. Read back each upload and assign routes before arming the engines.

- [Instruction set and loader](isa.md)
- [Memory and host tests](../experiments/build7/README.md)
- [Shared controller](../src/shared_sram.v)
- [Example pin map](../examples/build7/bridge/README.md)
- [Timing limits](serial-timing.md)
