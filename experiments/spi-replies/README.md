# Which reply bit was late?

**Original recordings, cell delays only.** I found a [wire delay problem](../wire-delay/) in my simulator. In the [repeat at 2.632 MHz](../pin-deadlines/) the original program passed 46 of 48 and the revised one passed all 48. Minimum setup was 45.056 and 51.306 ns respectively. I kept the earlier results and commands below for comparison.

At 2.632 MHz the SPI target returned the right CRC byte in all 48 simulations.
Six replies still failed. The host needed each bit to settle 50 ns before
it sampled the wire. **The first bit always made it. A later bit missed
by as much as 4.609 ns.**

For example, in the slow model at offset zero the host sent `FF` and
received `F3`. Read `11110011` from left to right. The first one had
65.461 ns of setup. The transition to the first zero, bit five, had
45.391 ns. Both `FF` and `A5` missed at this offset in all three models.

The [86-word program](../../examples/build6/serial/spi.py#L61) computes
the CRC as the request arrives. When the reply starts, the arithmetic
is finished. The engine still has to watch chip select so it can release
the bus if the host stops early. It alternates that check with a clock
check. A falling clock just after its turn can cost another 20 ns.

## Check the recorded replies

From the repository root, run the following with Python 3.9 or later.
It uses only the standard library and this checkout.

~~~sh
python3 -B experiments/spi-replies/check.py
~~~

[The checker](check.py) assembles the program, matches all 86 words to
the [timed image](../../results/build7/certificates/spi-target.hex) and
reads the [pin recordings](../../results/build7/certificates/prior-captures.zip).
It samples both bytes on rising clock edges, calculates the CRC independently
and measures time to the previous and next change on the reply wire.
In copies of the recordings it inverts the reply and delays one transition
by 20 ns. The second change leaves the byte correct but breaks setup.

Each row covers requests `00`, `7F`, `FF` and `A5` at four launch offsets
in the fast, typical and slow delay models of the 50 MHz chip. The wire
model adds 10 ns each way. A pass requires the correct byte and enough
setup and hold on **every** bit.

| Half period | SPI rate | Original 50 ns | Same recordings at 5 ns | Least setup on first bit | Least setup on bits 2–8 |
|---:|---:|---:|---:|---:|---:|
| 195 ns | 2.564 MHz | 48/48 | 48/48 | 51.711 ns | 51.711 ns |
| 190 ns | 2.632 MHz | 42/48 | 48/48 | 51.711 ns | 45.391 ns |
| 185 ns | 2.703 MHz | 20/48 | 48/48 | 51.711 ns | 41.641 ns |
| 180 ns | 2.778 MHz | 21/48 | 48/48 | 51.711 ns | 37.891 ns |
| 175 ns | 2.857 MHz | 12/48 | 48/48 | 33.441 ns | 31.641 ns |
| 170 ns | 2.941 MHz | 21/48 | 48/48 | 25.461 ns | 25.391 ns |
| 165 ns | 3.030 MHz | 12/48 | 48/48 | 24.211 ns | 21.641 ns |

The shortest hold was 249.469 ns. The 5 ns column asks what a host with
the [prepared byte and increment tests’ timing requirements](../../docs/serial-timing.md#spi)
would accept. It uses the same traces. Every original 50 ns grade stands.
The [conditional bound](../build7/certificates/) of about 2.39 MHz for the
original program also stands. These measurements cover sampled phases
in simulation. They do not establish a maximum speed on silicon.

## Could another schedule help?

I tried [nine more chip-select checks](pilot/). At 2.632 MHz the new
program met the original 50 ns requirement on all 48 inputs, including
the six that missed above. The smallest margin was 1.641 ns.
