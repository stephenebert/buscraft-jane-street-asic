# Did Linux ask the thermometer again?

I let Linux read 17 °C from Buscraft and waited 2.1 seconds. The driver only keeps a reading for two seconds. Then I had Buscraft send a reply the driver couldn't use. I got an I/O error.

About three milliseconds later I checked the temperature again. **17 °C.** I repeated the experiment starting at 31 °C. Same reply, same error, then **31 °C**.

Engine 0 was answering as a DHT11. Engine 1 was watching the same data wire. In both runs the second engine was ready and the wire stayed high. Linux never asked for another reading.

## What changed the answer?

A DHT11 sends each bit as a short or long pulse. I programmed [engine 0](chip/firmware.py) to send five bytes, in decimal.

| Humidity | Humidity fraction | Temperature | Temperature fraction | Checksum |
|---:|---:|---:|---:|---:|
| 50 | 0 | 24 | 5 | 79 |

The first four bytes add up to 79. The Linux 7.3.8 driver checks the sum and records the time. Only then does it check the format. The DHT11 path expects zero in the fourth byte. I put a 5 there on purpose. I later found the same two temperature bytes in [a log from a real DHT11](https://lore-kernel.gnuweeb.org/linux-iio/CAJHAb7rOaxNo+r=GQ=P=-7jqM8jNuVJXbSki59PP6LUQ1pQNLw@mail.gmail.com/). The humidity was different. [Another line in that log](../dht11-alignment/) led me to a second problem.

The driver returned an error without changing the stored temperature. Now the old reading had a new timestamp. On a fresh boot there was no previous reading, so I got the initial value, zero.

I [moved the timestamp update](linux/comparison.diff) past the format check in a local copy of the driver. I still got the error. On the next read, engine 1 saw a second request and engine 0 sent 25 °C. Flipping one bit in the checksum got the original driver to ask again too.

## Check the recordings

From the repository root, with Python 3.9 or later, run

```sh
python3 -B experiments/dht11-live/verify.py
python3 -B experiments/dht11-live/negative.py
```

The first command checks the [recordings](recordings.zip) against the [results](results.csv). The second changes a temperature and removes a signal in separate copies. Both changes should be caught. The [replay notes](REPLAY.md) show where to find each read and the matching pin transitions.

I ran ARM64 Linux in QEMU. Each time Linux pulled the wire low and released it, QEMU paused while the Buscraft simulation generated the reply. The three milliseconds came from the guest clock.

Both RTL simulators agreed on all nine cases. I also ran the fresh-boot case on the routed functional gates. All 84 response edges matched the RTL runs. The 17 °C and 31 °C tests and the driver change ran on RTL only.
