# How did I get 160% humidity?

I programmed one Buscraft engine to send 24.1 °C and 64% relative humidity. Unmodified Linux gave me **12 °C and 160%**. Both reads succeeded. I rebooted and asked for the humidity first. Same answers. The second engine saw just one request each time.

I was looking into [an error followed by a stale reading](../dht11-live/) when I found [Chris Reichelt's log from a real DHT11](https://lore-kernel.gnuweeb.org/linux-iio/CAJHAb7rOaxNo+r=GQ=P=-7jqM8jNuVJXbSki59PP6LUQ1pQNLw@mail.gmail.com/). One line ended in `64 0 24 1`. I took the last byte to mean one tenth of a degree. The log doesn't give the checksum, the pulse timings or the readings his machine returned. I added the four bytes to get 89 and had Buscraft generate the pulses.

## Two ways to read the same reply

Before the data, the sensor holds the wire low, then lets it go high for 80 microseconds. The next 40 high pulses carry the five bytes. The [driver](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/drivers/iio/humidity/dht11.c#L119-L163) counts a high pulse longer than 49 microseconds as a one.

| Where Linux starts | Humidity | Temperature | Checksum |
|---|---|---|---|
| First data bit | `64 0` | `24 1` | 64 + 24 + 1 = 89 |
| One bit early | `160 0` | `12 0` | 160 + 12 = 172 |

The first sum passed, but the driver expected zero in the tenths place. Linux can miss the start of a reply, so the driver [tries earlier starting points](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/drivers/iio/humidity/dht11.c#L239-L256) in the same recording. I wrote out the bits to see what happened when the driver counted the opening pulse as a one.

```text
Buscraft sent   01000000 00000000 00011000 00000001 01011001
One bit early   10100000 00000000 00001100 00000000 10101100
```

The last bit fell off the end. The second sum passed too. Now both fractions were zero.

## What if Linux missed the first edge?

I kept the same sensor program and changed which transitions the simulated GPIO adapter reported to Linux. The wire still had all 84 transitions. These runs started with an empty cache.

| First transitions missed | Stock Linux | Timestamp change only | Both changes |
|---|---|---|---|
| None | 12 °C and 160% | 12 °C and 160% | Error, then a new request |
| One | Error, then cached zeros | Error, then a new request | Error, then a new request |
| Two | Error, then cached zeros | Error, then a new request | Error, then a new request |

When Linux missed the first falling edge, the driver couldn't start a bit early. The first read failed. On stock Linux the next two reads gave me 0% humidity and 0 °C without a second request. With a whole-number reply, 24 °C and 64%, all three drivers got both values right even with two missing edges.

I [moved the timestamp update](../mainline-sensors/#did-linux-ask-again) past the format check. That fixed the stale reading. I also [rejected DHT11 humidity above 100%](replay/guard.diff) before storing either value. With both changes I got an error on the first read. On my next read the second engine saw Linux ask again. The fresh reply gave me 25 °C and 50% humidity. The driver still can't read DHT11 tenths.

## What still got through?

I sent 24 °C and 64% with one checksum bit flipped. I shortened the opening high pulse from 80 to 48.98 microseconds. Now the extra bit was a zero, so even with both changes Linux accepted 12 °C and 32%. At 49.02 microseconds Linux rejected the bad reply. With a correct checksum it got the original reading on both sides of the threshold.

I deliberately changed both the timing and the checksum for that test. I haven't measured a board. The check applies only to the DHT11 branch. The DHT22 branch still accepts a synthetic 100.1% humidity reading.

## Check the recordings

Run this from the repository root with Python 3.9 or later. It uses the standard library.

```sh
python3 -B experiments/dht11-alignment/verify.py
```

To compare the two changes, find these five cases in [results.csv](results.csv). In the [recordings](recordings.zip), look under `edge/boot/full-rtl-` followed by the case name. Search `linux.log` for `RETURN READ` and compare `chip/pins.csv` and `link.jsonl`.

| Case | Temperature, humidity, temperature | Cumulative requests |
|---|---|---|
| `stock-align0-tht` | 12 °C, 160%, 12 °C | 1, 1, 1 |
| `stock-align1-tht` | Error, 0%, 0 °C | 1, 1, 1 |
| `comparison-align0-tht` | 12 °C, 160%, 12 °C | 1, 1, 1 |
| `guarded-align0-tht` | Error, 50%, 25 °C | 1, 2, 2 |
| `guarded-align1-tht` | Error, 50%, 25 °C | 1, 2, 2 |

The digit after `align` tells you how many transitions Linux missed at the start of each reply. I moved the timestamp update in `comparison` and added the humidity check in `guarded`.

I ran [Linux 7.4.0](https://github.com/torvalds/linux/commit/a79543c10b2022bbe6bc557a4c2f945f3b959e9e) in ARM64 QEMU against the Build 7 RTL in Verilator. I made both driver changes locally. The 147 boots include 47 per driver version and six more with cache logging. In those six I checked the timestamp and both cached values before and after each read. They stayed put across the rejected reply.

The [verifier](verify.py) checks 458 reads, 215 wire transactions and 17,622 pulse intervals. The largest difference between a guest interval and the corresponding RTL interval was 112 ns. The driver logs failed attempts. I inferred the successful starting point from the intervals and the returned values. The archive replaces host directories in the mount arguments with `${ROOT}`. It includes hashes of the original files and omits the binaries.

[Rebuild the inputs or boot Linux again](replay/).
