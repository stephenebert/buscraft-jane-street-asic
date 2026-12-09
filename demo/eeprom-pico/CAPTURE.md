# Finite EEPROM bus capture

This preparation code has not sampled hardware. It shares one input-only
PIO/DMA implementation between the model host and independent recorder.
Configure the RP2040 system clock to 120 MHz before initialization. Host SDA/SCL
are GP26/27 and its trigger is GP21; recorder SDA/SCL are GP0/1 and trigger GP2.
Sample bit 0 is SDA and bit 1 is SCL. GP3/the diagnostic probe is not recorded.

The PIO loop consists of `IN pins,2` and `JMP X--`. Integer divider 3 produces
a configured 40 MHz instruction clock, hence 20 million samples/s without a
fractional-divider modulation pattern. The counter stops after 320,000 samples
at `IRQ WAIT`, independently of CPU interrupt latency. A 20,000-word static
buffer occupies 80,000 bytes and represents 16 ms. DMA has no ring or wrap.
The terminal relative IRQ belongs to the claimed state machine; clearing it
while enabled would restart the program and is forbidden. The driver disables
the SM before clearing it on rearm. It owns one PIO0 SM, its IRQ flag, four PIO
instructions and one DMA channel; callers must not reuse those resources.

The driver initializes only the two bus pins as inputs with pulls disabled.
The PIO has no GPIO output instruction or side-set. The trigger pin's function
and direction remain under caller control, so the host can observe its own
SIO output. A low trigger is required at arm; raise it only after both capture
devices are armed while the bus is idle, and delay controller activity long
enough to establish idle samples. This is a level trigger, not an edge counter.
The recorder rejects an already-low bus at arm; the host must also check idle.

## Timing interpretation

Input synchronizers remain enabled for the bus and trigger. They add two
system-clock stages; asynchronous phase and metastability are not eliminated.
The trigger `WAIT` is evaluated on a 25 ns PIO instruction grid. The first `IN`
follows one instruction later. For preparation, use a **100 ns uncertainty
allowance** from trigger to sample zero, and for a decoded bus edge relative
to its physical edge. This covers the two synchronizer stages, one additional
system-clock phase allowance, PIO wait/instruction phase and sample quantization
in the ideal digital model, with margin for the pad input delay. It is a
conservative modeling allowance, not a measured bound or an analog
metastability guarantee; hardware acquisition must validate it before use.
Separate Picos have separate oscillators and sample phases. Do not assume their
sample-zero times align or that nominal 20 MHz proves actual frequency.

STOP/START timestamps must come from decoded sample indices, not the later CPU
observation of DMA progress. A packed word is produced every 0.8 us.
This bounds packing quantization only: the joined RX FIFO and DMA pipeline
can delay its arrival in RAM without immediately setting RXSTALL. Include that
service latency in the host freshness guard and measure it on hardware.
The host should skip unchanged words and process transition masks instead of
polling every sample. Configured capture frequency does not certify I2C analog
rise times, narrow setup/hold margins or host service time.

## Shared API and acceptance

`cap_init` reserves resources once; the buffer must remain aligned, static SRAM
for the capture lifetime. `cap_arm` starts DMA before enabling the waiting SM.
The caller owns trigger/prearm timeouts: at most 30 seconds before trigger and
a finite capture deadline after it. The recorder uses 16 ms plus 1 ms of CPU
poll/drain allowance from its first completed word; this does not add samples.
The host knows when it asserts its own trigger and can use that earlier origin.

`cap_available_words` reads DMA remaining-count and write-address, takes the
smaller completed prefix, then applies CPU/compiler memory barriers. Both DMA
registers advance only after writes complete; an intervening DMA write can make
this conservative but cannot expose a partial word. RP2040 has no data cache.
The buffer is volatile. Read only indices less than a previously obtained
available-word count times 16. The capture has a single owner/core; do not race
arm/stop against another core or interrupt. Past complete words are immutable.

`cap_loss` accumulates RX FIFO stall, DMA bus error, invalid/nonmonotonic progress
and configured-clock change. A stall stretches the sampling timeline and
invalidates the capture even if all data eventually arrives. `IRQ WAIT` is not
an RX FIFO operation and does not itself set RXSTALL. `cap_done` requires both
the finite PIO terminal flag and full successful DMA completion. `cap_stop`
disables PIO and aborts DMA, preserving only the already committed prefix; an
intentional early stop is reported as incomplete, not as a fictional full
capture. Do not accept a complete record without `cap_done` and zero loss.
No DMA IRQ is enabled; the abort path therefore does not service an E13 spurious
completion IRQ. Abort waits on BUSY with a 100 us limit; failure sets DMA loss,
and the buffer must remain allocated. The finite PIO counter prevents a
post-completion FIFO overflow.

## Recorder transport

The recorder accepts USB character `a`, verifies idle bus/low trigger, arms and
prints `ARMED eeprom-capture-v1`. Only then may the external host assert trigger.
No formatted output or data serialization runs during the capture loop. USB
background interrupts remain enabled; DMA service contention is not assumed
away and RXSTALL is checked. This firmware must be built with USB stdio enabled
and UART stdio disabled; it never drives bus, trigger or probe GPIOs.

After stopping, one JSON line describes status, completeness, word/sample/byte
counts, IEEE CRC-32, loss flags, configured clock and packing. Exactly `bytes`
raw bytes follow: little-endian 32-bit words, earliest two-bit sample in bits
1:0. CRC-32 is reflected polynomial `0xedb88320`, initial/final XOR `0xffffffff`,
over those raw bytes. A newline and `END eeprom-capture-v1` follow the payload.
Require the declared byte count, CRC, full count 20,000, `status=complete`,
`complete=true`, and zero loss/overflow before accepting a full record. A USB
disconnect/truncated transfer cannot be rescued by a plausible header.
Timeout/loss captures are diagnostic prefixes and must be rejected as evidence.

## Primary implementation references

The [RP2040 datasheet](https://datasheets.raspberrypi.com/rp2040/rp2040-datasheet.pdf)
describes the PIO input synchronizers, instruction timing, autopush and DMA.
The source checked here is Pico SDK commit
`079c6f39023649b154152db30f1d781e884879bc`, as pinned by `demo/setup_tools.py`:

- [DMA register definitions](https://github.com/raspberrypi/pico-sdk/blob/079c6f39023649b154152db30f1d781e884879bc/src/rp2040/hardware_regs/include/hardware/regs/dma.h): write-address and remaining-count completion semantics.
- [DMA API](https://github.com/raspberrypi/pico-sdk/blob/079c6f39023649b154152db30f1d781e884879bc/src/rp2_common/hardware_dma/include/hardware/dma.h): DREQ configuration, completion and abort erratum.
- [PIO API](https://github.com/raspberrypi/pico-sdk/blob/079c6f39023649b154152db30f1d781e884879bc/src/rp2_common/hardware_pio/include/hardware/pio.h): input configuration, clock division and IRQ flags.

The sampler and transport are project code, not a copied logic-analyser example.
SDK linkage and notices remain the enclosing build's responsibility. Local
compilation, instruction inspection and trace-format checks precede physical
use; compilation alone cannot validate acquisition or its clock assumptions.
